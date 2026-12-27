"""[OUTBOX 1/7] Durable side effects written in the same transaction as application changes.

Why it exists: a request cannot atomically "save to SQL Server AND send an email". So the
request only saves an `outbox_events` row together with its business data; a separate worker
(scripts/outbox_worker.py) sends the email after that transaction has committed.

Life of an event:

    enqueue_email()      claim()                     finish()
    ------------> pending -----> processing --ok----> processed  (payload erased)
                     ^               |------error---> pending    (retried later, with backoff)
                     |               |------error---> failed     (MAX_ATTEMPTS used)
                     |               '------crash---> lease expires: claimed again, or failed
                     '-- requeued by an operator, see docs/BACKEND_TRANSACTIONS.md

Guarantee: at least once, not exactly once. If the worker dies after the provider accepted
the email but before finish() commits, the event is sent again with the same idempotency key.
Exception: after the last attempt it becomes `failed`, although the email may have been sent.
"""

import json
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import DateTime, Index, Integer, String, UnicodeText, and_, func, or_, select, update
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.repository import Repository
from app.db.uow import UnitOfWork

logger = logging.getLogger(__name__)

# Deliveries allowed per event, counting attempts that ended in a worker crash.
MAX_ATTEMPTS = 8
# How long a claim is exclusive. It must stay far longer than one delivery (HTTP timeout: 20s
# per network operation), otherwise a slow but healthy worker would lose its event.
LEASE = timedelta(minutes=5)
# Work waiting longer than this means no worker is keeping up. Longer than LEASE, so that a
# single crash that recovers by itself does not raise an alarm.
OVERDUE_AFTER = timedelta(minutes=10)


def utcnow():
    """Current UTC time without tzinfo, because the DateTime columns store naive UTC."""
    return datetime.now(UTC).replace(tzinfo=None)


class OutboxEvent(Base):
    """One side effect to perform. The table is both the queue and its delivery history."""

    __tablename__ = 'outbox_events'
    # The worker polls by status and due time, so this index keeps polling cheap.
    __table_args__ = (Index('ix_outbox_events_dispatch', 'status', 'available_at'),)

    # Also sent to the provider as the idempotency key, so it must never change on retry.
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # JSON arguments of the side effect. PRIVATE: contains recipients and password reset links.
    payload: Mapped[str] = mapped_column(UnicodeText, nullable=False)
    # pending | processing | processed | failed
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='pending', server_default='pending')
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default='0')
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    # Not delivered before this time; a failed delivery moves it into the future (backoff).
    available_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    # The lease: when the event was claimed, and a random token identifying who claimed it.
    locked_at: Mapped[datetime | None] = mapped_column(DateTime)
    lock_token: Mapped[str | None] = mapped_column(String(36))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Error class name only; exception messages can contain private data.
    last_error: Mapped[str | None] = mapped_column(String(100))


def enqueue_email(db, recipient: str, subject: str, body: str) -> OutboxEvent:
    """Schedule an email. This is the only function a business module needs to call.

    It must run inside the caller's `with UnitOfWork(db):` so that the email and the business
    change are committed together or rolled back together. Nothing is sent here.
    """
    if not db.info.get('unit_of_work'):
        raise RuntimeError('Outbox events must be enqueued inside an application unit of work.')
    return Repository(db).add(OutboxEvent(
        event_type='email.send',
        payload=json.dumps({'recipient': recipient, 'subject': subject, 'body': body}, ensure_ascii=False),
    ))


def enqueue_domain_event(db, event_type: str, payload: dict) -> OutboxEvent:
    """Persist a domain event atomically with the application change."""
    if not db.info.get('unit_of_work'):
        raise RuntimeError('Domain events must be enqueued inside an application unit of work.')
    if not event_type.startswith('domain.'):
        raise ValueError('Domain event types must use the domain. namespace.')
    return Repository(db).add(OutboxEvent(
        event_type=event_type,
        # No consumer yet. Keep these records out of the email delivery backlog.
        status='deferred',
        payload=json.dumps(payload, ensure_ascii=False, sort_keys=True),
    ))


class OutboxRepository(Repository):
    """Queue operations. Like every repository, it never commits; dispatch_one() does."""

    def expired(self, now):
        """SQL condition: a worker claimed this event and then died or hung."""
        return and_(OutboxEvent.status == 'processing', OutboxEvent.locked_at < now - LEASE)

    def eligible(self, now):
        """SQL condition: this event may be claimed now (it is due, or its worker crashed)."""
        return or_(
            and_(OutboxEvent.status == 'pending', OutboxEvent.available_at <= now),
            and_(self.expired(now), OutboxEvent.attempts < MAX_ATTEMPTS),
        )

    def fail_exhausted(self, now):
        """Give up on events whose last allowed attempt crashed, and return their IDs.

        A crash skips finish(), so without this an event that kills its worker every time
        would be claimed forever. The email may still have been accepted by the provider.
        """
        exhausted = and_(self.expired(now), OutboxEvent.attempts >= MAX_ATTEMPTS)
        ids = self.execute(select(OutboxEvent.id).where(exhausted)).scalars().all()
        # The condition is repeated in the UPDATE, so if two workers get here together only
        # one changes the row (rowcount 1) and only that one reports it.
        return [event_id for event_id in ids if self.execute(
            update(OutboxEvent).where(OutboxEvent.id == event_id, exhausted)
            .values(status='failed', last_error='LeaseExpired', locked_at=None, lock_token=None)
            .execution_options(synchronize_session=False)).rowcount == 1]

    def claim(self, now):
        """Take exclusive ownership of the oldest due event; return its data, or None."""
        # Several candidates, because other workers may win the first ones.
        ids = self.execute(select(OutboxEvent.id).where(self.eligible(now))
                           # Older producers may already have queued domain events as pending.
                           .where(~OutboxEvent.event_type.like('domain.%'))
                           .order_by(OutboxEvent.available_at, OutboxEvent.id).limit(20)).scalars().all()
        for event_id in ids:
            token = str(uuid4())
            # Compare-and-set: two workers may have read the same ID above, but the database
            # serializes UPDATEs of one row. The second UPDATE re-checks eligible(), sees
            # 'processing' and matches 0 rows, so exactly one worker gets rowcount 1.
            # Counting the attempt here, before delivery, makes crashes count as attempts too.
            claimed = self.execute(update(OutboxEvent).where(
                OutboxEvent.id == event_id, self.eligible(now),
            ).values(status='processing', locked_at=now, lock_token=token,
                     attempts=OutboxEvent.attempts + 1).execution_options(synchronize_session=False))
            if claimed.rowcount == 1:
                event = self.session.get(OutboxEvent, event_id)
                # Plain values, not the ORM object: the session closes before delivery starts.
                return event.id, token, event.event_type, event.payload, event.attempts
        return None

    def finish(self, event_id, token, attempts, error=None):
        """Record the delivery result; return the new status, or None if the lease was lost."""
        now = utcnow()
        values = {'lock_token': None, 'locked_at': None}
        if error is None:
            # Delivery payload contains private reset links; discard it after acknowledgement.
            values.update(status='processed', processed_at=now, last_error=None, payload='{}')
        else:
            # Exponential backoff: 1, 2, 4, 8, 16, 32, then 60 minutes (3600s is the ceiling).
            values.update(status='failed' if attempts >= MAX_ATTEMPTS else 'pending',
                          available_at=now + timedelta(seconds=min(30 * 2 ** min(attempts, 8), 3600)),
                          last_error=type(error).__name__[:100])
        # Matching the token rejects a slow worker whose event was already taken over.
        updated = self.execute(update(OutboxEvent).where(
            OutboxEvent.id == event_id, OutboxEvent.lock_token == token,
            OutboxEvent.status == 'processing',
        ).values(**values))
        return values['status'] if updated.rowcount == 1 else None

    def health(self, now):
        """Counts for monitoring. Never returns payloads, recipients or event IDs."""
        counts = dict(self.execute(
            select(OutboxEvent.status, func.count()).group_by(OutboxEvent.status)).tuples().all())
        cutoff = now - OVERDUE_AFTER
        overdue = self.execute(select(func.count()).select_from(OutboxEvent).where(or_(
            and_(OutboxEvent.status == 'pending', OutboxEvent.available_at < cutoff),
            and_(OutboxEvent.status == 'processing', OutboxEvent.locked_at < cutoff),
        ))).scalar_one()
        result = {status: counts.get(status, 0) for status in ('pending', 'processing', 'failed')}
        return {**result, 'overdue': overdue, 'healthy': not (result['failed'] or overdue)}


def dispatch_one(session_factory, send_email=None) -> bool:
    """Deliver at most one event. Return False when there was nothing to do.

    Three separate steps, so no SQL transaction stays open during the slow network call:
    1. claim and commit, 2. send without a transaction, 3. record the result and commit.
    `send_email` is replaceable so that tests never contact the real provider.
    """
    if send_email is None:
        # Imported here because app.modules.auth imports this module (circular import).
        from app.modules.auth.email_service import send_email_message
        send_email = send_email_message
    with session_factory() as db:
        with UnitOfWork(db):
            repository = OutboxRepository(db)
            now = utcnow()
            exhausted = repository.fail_exhausted(now)
            claimed = repository.claim(now)
    # Logged after the commit, so the log never reports something that was rolled back.
    for exhausted_id in exhausted:
        logger.error('Outbox event %s failed permanently: attempt=%s error=LeaseExpired', exhausted_id, MAX_ATTEMPTS)
    if claimed is None:
        return False
    event_id, token, event_type, payload, attempts = claimed
    error = None
    try:
        if event_type != 'email.send':
            raise ValueError('Unsupported outbox event type.')
        send_email(**json.loads(payload), idempotency_key=event_id)
    except Exception as exc:
        # Any delivery error becomes a retry; it must not stop the worker.
        error = exc
    with session_factory() as db:
        with UnitOfWork(db):
            status = OutboxRepository(db).finish(event_id, token, attempts, error)
    # Log only the ID, attempt and error class: messages and payloads can hold reset links.
    reason = type(error).__name__
    if status is None:
        logger.warning('Outbox event %s lease lost; result ignored: attempt=%s', event_id, attempts)
    elif status == 'processed':
        logger.info('Outbox event %s delivered: attempt=%s', event_id, attempts)
    elif status == 'pending':
        logger.warning('Outbox event %s will retry: attempt=%s error=%s', event_id, attempts, reason)
    else:
        logger.error('Outbox event %s failed permanently: attempt=%s error=%s', event_id, attempts, reason)
    return True
