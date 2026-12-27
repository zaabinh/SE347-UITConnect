"""Outbox and UnitOfWork behaviour on SQLite. No test here contacts the email provider."""

from datetime import timedelta
import json

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.db.outbox import MAX_ATTEMPTS, OutboxEvent, OutboxRepository, dispatch_one, enqueue_email, utcnow
from app.db.uow import UnitOfWork


@pytest.fixture
def sessions():
    """Session factory on a private in-memory database holding only the outbox table."""
    engine = create_engine('sqlite://')
    OutboxEvent.__table__.create(engine)
    factory = sessionmaker(engine)
    yield factory
    engine.dispose()


def enqueue(sessions):
    """Commit one pending email event and return its ID."""
    with sessions() as db:
        with UnitOfWork(db):
            message = enqueue_email(db, 'student@example.test', 'Reset', 'private-reset-link')
            db.flush()
            event_id = message.id
    return event_id


def test_outbox_requires_uow_and_rolls_back_with_use_case(sessions):
    """If the business change fails, its email must not exist."""
    with sessions() as db:
        with pytest.raises(RuntimeError, match='unit of work'):
            enqueue_email(db, 'a@example.test', 'subject', 'body')
        with pytest.raises(ValueError):
            with UnitOfWork(db):
                enqueue_email(db, 'a@example.test', 'subject', 'body')
                db.flush()
                raise ValueError('failed after flush')
        assert db.scalars(select(OutboxEvent)).all() == []


def test_commit_failure_rolls_back_and_clears_owner(sessions):
    """The commit itself can fail; the session must stay usable afterwards."""
    with sessions() as db:
        def fail_commit(session):
            raise RuntimeError('commit failed')
        event.listen(db, 'before_commit', fail_commit)
        with pytest.raises(RuntimeError, match='commit failed'):
            with UnitOfWork(db):
                enqueue_email(db, 'a@example.test', 'subject', 'body')
                db.flush()
        event.remove(db, 'before_commit', fail_commit)
        assert 'unit_of_work' not in db.info
        assert db.scalars(select(OutboxEvent)).all() == []


def test_auth_autobegin_supported_and_nested_uow_rejected(sessions):
    """An earlier read may have opened the transaction, but two owners are never allowed."""
    with sessions() as db:
        db.execute(select(OutboxEvent))
        assert db.in_transaction()
        with UnitOfWork(db):
            with pytest.raises(RuntimeError, match='Nested'):
                with UnitOfWork(db):
                    pytest.fail('nested transaction entered')
            enqueue_email(db, 'a@example.test', 'subject', 'body')
        assert len(db.scalars(select(OutboxEvent)).all()) == 1


def test_worker_skips_domain_events_before_limiting_email_batch(sessions):
    from app.db.outbox import enqueue_domain_event

    with sessions() as db, UnitOfWork(db):
        for i in range(21):
            record = enqueue_domain_event(db, 'domain.post.created', {'post_id': i})
            if i < 20:
                record.status = 'pending'  # Previously queued records.
            record.available_at = utcnow() - timedelta(minutes=1)
    email_id = enqueue(sessions)
    sent = []
    assert dispatch_one(sessions, lambda **kwargs: sent.append(kwargs['idempotency_key']))
    assert sent == [email_id]
    assert not dispatch_one(sessions, lambda **kwargs: pytest.fail('unexpected delivery'))
    with sessions() as db:
        events = db.query(OutboxEvent).filter_by(event_type='domain.post.created').all()
        assert {json.loads(item.payload)['post_id'] for item in events} == set(range(21))
        assert sorted(item.status for item in events) == ['deferred'] + ['pending'] * 20
        assert all(item.attempts == 0 and item.processed_at is None for item in events)


def test_dispatch_observes_committed_event_and_acknowledges_once(sessions):
    """The claim is committed before sending, and the private payload is erased after it."""
    event_id = enqueue(sessions)
    sent = []
    def send(**payload):
        with sessions() as db:
            assert db.get(OutboxEvent, event_id).status == 'processing'
        sent.append(payload)
    assert dispatch_one(sessions, send)
    assert not dispatch_one(sessions, send)
    assert sent[0]['idempotency_key'] == event_id
    assert sent[0]['body'] == 'private-reset-link'
    with sessions() as db:
        message = db.get(OutboxEvent, event_id)
        assert message.status == 'processed'
        assert message.processed_at is not None
        assert message.payload == '{}'


def test_failed_delivery_retries_same_event_without_leaking_error(sessions):
    """A retry reuses the same idempotency key; only the error class is stored."""
    event_id = enqueue(sessions)
    def fail(**kwargs):
        raise ValueError('private-reset-link and credentials')
    assert dispatch_one(sessions, fail)
    with sessions() as db:
        message = db.get(OutboxEvent, event_id)
        assert message.status == 'pending'
        assert message.attempts == 1
        assert message.last_error == 'ValueError'
        assert message.available_at > utcnow()
        with UnitOfWork(db):
            message.available_at = utcnow() - timedelta(seconds=1)
    sent = []
    assert dispatch_one(sessions, lambda **kwargs: sent.append(kwargs))
    assert sent[0]['idempotency_key'] == event_id


def test_worker_crash_recovery_reclaims_expired_lease_and_rejects_stale_ack(sessions):
    """Others wait for the lease to expire; then the old worker can no longer finish it."""
    event_id = enqueue(sessions)
    with sessions() as db:
        with UnitOfWork(db):
            claimed = OutboxRepository(db).claim(utcnow())
    assert not dispatch_one(sessions, lambda **kwargs: pytest.fail('active lease delivered twice'))
    with sessions() as db:
        with UnitOfWork(db):
            db.get(OutboxEvent, event_id).locked_at = utcnow() - timedelta(minutes=6)
    with sessions() as db:
        with UnitOfWork(db):
            second = OutboxRepository(db).claim(utcnow())
    with sessions() as db:
        with UnitOfWork(db):
            OutboxRepository(db).finish(event_id, claimed[1], claimed[4])
        assert db.get(OutboxEvent, event_id).lock_token == second[1]


def test_repeated_failure_is_retained_for_operator_review(sessions):
    """The last allowed attempt ends in `failed`, which is never picked up automatically."""
    event_id = enqueue(sessions)
    with sessions() as db:
        with UnitOfWork(db):
            db.get(OutboxEvent, event_id).attempts = 7
    def fail(**kwargs):
        raise RuntimeError('provider down')
    assert dispatch_one(sessions, fail)
    with sessions() as db:
        assert db.get(OutboxEvent, event_id).status == 'failed'
    assert not dispatch_one(sessions, fail)


def test_email_adapter_uses_provider_idempotency_without_network(monkeypatch):
    """Checks the HTTP request built for Resend by replacing the network call."""
    from app.modules.auth import email_service
    monkeypatch.setattr(email_service, 'settings', email_service.settings.model_copy(update={'resend_api_key': SecretStr('test-key')}))
    from io import BytesIO
    captured = []
    def fake_open(request, timeout):
        captured.append((request, timeout))
        return BytesIO(b'{"id":"provider-id"}')
    monkeypatch.setattr(email_service, 'urlopen', fake_open)
    email_service.send_email_message('a@example.test', 'subject', 'body', idempotency_key='stable-event-id')
    request, timeout = captured[0]
    assert request.get_header('Idempotency-key') == 'stable-event-id'
    assert request.get_header('Authorization') == 'Bearer test-key'
    assert json.loads(request.data)['text'] == 'body'
    assert timeout == 20


def expire_lease(sessions, event_id, **values):
    """Simulate a worker that died mid-delivery: its lease is still set but too old."""
    with sessions() as db:
        with UnitOfWork(db):
            message = db.get(OutboxEvent, event_id)
            message.status = 'processing'
            message.lock_token = 'dead-worker'
            message.locked_at = utcnow() - timedelta(minutes=6)
            for key, value in values.items():
                setattr(message, key, value)


def test_event_that_keeps_crashing_workers_stops_at_the_attempt_limit(sessions, caplog):
    """A crash never reaches finish(), so the limit must also be enforced before claiming."""
    event_id = enqueue(sessions)
    expire_lease(sessions, event_id, attempts=MAX_ATTEMPTS)
    with sessions() as db:
        with UnitOfWork(db):
            assert OutboxRepository(db).claim(utcnow()) is None
    assert not dispatch_one(sessions, lambda **kwargs: pytest.fail('delivered past the attempt limit'))
    with sessions() as db:
        message = db.get(OutboxEvent, event_id)
        assert (message.status, message.last_error) == ('failed', 'LeaseExpired')
        assert message.lock_token is None and message.locked_at is None
        assert message.attempts == MAX_ATTEMPTS
        assert message.payload != '{}'  # Kept so an operator can still requeue it.
    assert event_id in caplog.text


def test_crashed_event_below_the_limit_is_still_retried(sessions):
    event_id = enqueue(sessions)
    expire_lease(sessions, event_id, attempts=MAX_ATTEMPTS - 1)
    sent = []
    assert dispatch_one(sessions, lambda **kwargs: sent.append(kwargs))
    assert sent[0]['idempotency_key'] == event_id


def test_active_final_attempt_is_not_failed_by_another_worker(sessions):
    """The last allowed attempt may still be running; only an expired lease means a crash."""
    event_id = enqueue(sessions)
    expire_lease(sessions, event_id, attempts=MAX_ATTEMPTS, locked_at=utcnow())
    assert not dispatch_one(sessions, lambda **kwargs: pytest.fail('active lease delivered twice'))
    with sessions() as db:
        assert db.get(OutboxEvent, event_id).status == 'processing'


@pytest.mark.parametrize(('attempts', 'error', 'level', 'outcome'), [
    (0, None, 'INFO', 'delivered'),
    (0, ValueError, 'WARNING', 'will retry'),
    (MAX_ATTEMPTS - 1, ValueError, 'ERROR', 'failed permanently'),
])
def test_each_outcome_is_logged_without_private_data(sessions, caplog, attempts, error, level, outcome):
    event_id = enqueue(sessions)
    with sessions() as db:
        with UnitOfWork(db):
            db.get(OutboxEvent, event_id).attempts = attempts

    def send(**kwargs):
        if error:
            raise error('private-reset-link and credentials')
    caplog.set_level('INFO', logger='app.db.outbox')
    dispatch_one(sessions, send)
    record, = caplog.records
    assert record.levelname == level
    assert outcome in record.getMessage() and event_id in record.getMessage()
    assert f'attempt={attempts + 1}' in record.getMessage()
    if error:
        assert 'ValueError' in record.getMessage()
    for private in ('private-reset-link', 'credentials', 'student@example.test'):
        assert private not in caplog.text


def test_worker_that_lost_its_lease_does_not_report_delivery(sessions, caplog):
    event_id = enqueue(sessions)
    caplog.set_level('INFO', logger='app.db.outbox')
    # While this worker is sending, another one takes over the event.
    dispatch_one(sessions, lambda **kwargs: expire_lease(sessions, event_id, lock_token='new-owner'))
    assert 'lease lost' in caplog.text and 'delivered' not in caplog.text


def test_health_counts_backlog_and_flags_only_real_problems(sessions):
    def health():
        with sessions() as db:
            return OutboxRepository(db).health(utcnow())
    assert health() == {'pending': 0, 'processing': 0, 'failed': 0, 'overdue': 0, 'healthy': True}
    event_id = enqueue(sessions)
    assert health() == {'pending': 1, 'processing': 0, 'failed': 0, 'overdue': 0, 'healthy': True}
    for values, expected in [
        ({'status': 'pending', 'available_at': utcnow() - timedelta(minutes=11)}, {'pending': 1, 'overdue': 1}),
        ({'status': 'processing', 'locked_at': utcnow() - timedelta(minutes=11)}, {'processing': 1, 'overdue': 1}),
        ({'status': 'failed'}, {'failed': 1, 'overdue': 0}),
    ]:
        expire_lease(sessions, event_id, **values)
        assert health() == {'pending': 0, 'processing': 0, 'failed': 0, **expected, 'healthy': False}


def test_status_command_prints_counts_only_and_signals_problems(sessions, monkeypatch, capsys):
    from scripts import outbox_worker
    monkeypatch.setattr(outbox_worker, 'SessionLocal', sessions)
    monkeypatch.setattr('sys.argv', ['outbox_worker', '--status'])
    event_id = enqueue(sessions)
    outbox_worker.main()  # Healthy: returns normally, so the process exits 0.
    assert json.loads(capsys.readouterr().out)['healthy'] is True
    expire_lease(sessions, event_id, status='failed')
    with pytest.raises(SystemExit) as stopped:
        outbox_worker.main()
    assert stopped.value.code == 1
    output = capsys.readouterr().out
    assert json.loads(output)['failed'] == 1
    assert 'private-reset-link' not in output and 'student@example.test' not in output


def test_two_workers_racing_for_one_event_get_one_claim(tmp_path):
    """Same check that CI runs on SQL Server; a file database lets two connections compete."""
    from scripts.verify_migrations import verify_outbox_workers
    engine = create_engine(f'sqlite:///{tmp_path / "outbox.db"}')
    try:
        OutboxEvent.__table__.create(engine)
        verify_outbox_workers(sessionmaker(engine))
    finally:
        engine.dispose()
