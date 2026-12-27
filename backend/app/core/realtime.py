"""Best-effort realtime signals. SQL Server and REST remain the source of truth.

Use cases register signals inside their Unit of Work. After the commit the hub, which
lives on the event loop, fans them out to local connections and, when Redis is
configured, to the other CoreAPI instances. Payloads hold only IDs, states and counters.
"""

import asyncio
import json
import logging
from contextlib import suppress
from datetime import UTC, datetime
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

logger = logging.getLogger('uvicorn.error')

MODERATION_TOPIC = 'admin:moderation'
HEARTBEAT_SECONDS = 25
RECHECK_SECONDS = 60
QUEUE_SIZE = 64
RELAY_QUEUE_SIZE = 1000
MAX_CONNECTIONS_PER_USER = 10
MAX_TOPICS = 10

CLOSE_GOING_AWAY, CLOSE_OVERLOADED = 1001, 1013
CLOSE_PROTOCOL, CLOSE_UNAUTHENTICATED, CLOSE_FORBIDDEN = 4400, 4401, 4403
CLOSE_DISABLED, CLOSE_AUTH_TIMEOUT, CLOSE_LIMIT = 4404, 4408, 4429


def post_topic(post_id: int) -> str:
    return f'post:{post_id}'


def envelope(event_type: str, data: dict | None = None, topic: str | None = None, *,
             event_id: str | None = None, sent_at: str | None = None) -> str:
    return json.dumps({
        'v': 1, 'id': event_id or str(uuid4()), 'type': event_type, 'topic': topic,
        'sent_at': sent_at or datetime.now(UTC).isoformat().replace('+00:00', 'Z'), 'data': data or {},
    })


class Connection:
    """One authenticated socket. Only the event loop may touch it."""

    def __init__(self, user_id: str, expires_at: float, session_id: str = ''):
        self.user_id = user_id.lower()
        self.expires_at = expires_at
        self.session_id = session_id  # The sign-in that its token belongs to.
        self.reauthenticated = asyncio.Event()
        self.topics: set[str] = set()
        self.pending: set[str] = set()
        self.outbox: asyncio.Queue[str] = asyncio.Queue(QUEUE_SIZE)
        self.closed = asyncio.Event()
        self.close_code = CLOSE_GOING_AWAY

    def send(self, message: str) -> None:
        if self.closed.is_set():
            return
        try:
            self.outbox.put_nowait(message)
        except asyncio.QueueFull:
            # Dropping one message silently would leave this client stale; reconnecting resyncs it.
            self.close(CLOSE_OVERLOADED)

    def close(self, code: int) -> None:
        if not self.closed.is_set():
            self.close_code = code
            self.closed.set()


class RealtimeHub:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self._reset()

    def _reset(self):
        self.users: dict[str, set[Connection]] = {}
        self.topics: dict[str, set[Connection]] = {}
        self.dirty: set[Connection] = set()
        self.wake = asyncio.Event()
        self.relay: RedisRelay | None = None
        self.tasks: list[asyncio.Task] = []

    @property
    def running(self) -> bool:
        return self.loop is not None

    async def start(self, authorize, redis_url: str = '', channel: str = '') -> None:
        """`authorize(connections)` returns {connection: close code or {topic: error code or None}}."""
        self._reset()
        self.authorize = authorize
        self.loop = asyncio.get_running_loop()
        self.tasks.append(asyncio.create_task(self._recheck_loop()))
        if redis_url:
            self.relay = RedisRelay(redis_url, channel, self._deliver)
            publisher = asyncio.create_task(self.relay.publish_loop())
            subscriber = asyncio.create_task(self.relay.subscribe_loop())
            self.tasks += [publisher, subscriber]

    async def stop(self) -> None:
        self.loop = None
        for connection in self.connections():
            connection.close(CLOSE_GOING_AWAY)
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.relay is not None:
            await self.relay.close()
        self._reset()

    # Called from request threads.

    def publish(self, scope: str, key: str, event_type: str, data: dict) -> None:
        loop = self.loop
        if loop is None:
            return
        message = {'id': str(uuid4()), 'scope': scope, 'key': str(key).lower(), 'type': event_type, 'data': data,
                   'sent_at': datetime.now(UTC).isoformat().replace('+00:00', 'Z')}
        with suppress(RuntimeError):  # The loop can close between the check and this call.
            loop.call_soon_threadsafe(self._accept, message)

    # Everything below runs on the event loop.

    def connections(self) -> list[Connection]:
        return [connection for group in self.users.values() for connection in group]

    def add(self, connection: Connection) -> bool:
        group = self.users.setdefault(connection.user_id, set())
        if len(group) >= MAX_CONNECTIONS_PER_USER:
            return False
        group.add(connection)
        return True

    def remove(self, connection: Connection) -> None:
        for topic in list(connection.topics):
            self.unsubscribe(connection, topic)
        self.dirty.discard(connection)
        group = self.users.get(connection.user_id, set())
        group.discard(connection)
        if not group:
            self.users.pop(connection.user_id, None)

    def subscribe(self, connection: Connection, topic: str) -> None:
        connection.topics.add(topic)
        self.topics.setdefault(topic, set()).add(connection)

    def unsubscribe(self, connection: Connection, topic: str) -> None:
        connection.topics.discard(topic)
        connection.pending.discard(topic)
        group = self.topics.get(topic, set())
        group.discard(connection)
        if not group:
            self.topics.pop(topic, None)

    def _accept(self, message: dict) -> None:
        self._deliver(message)
        if self.relay is not None:
            self.relay.enqueue(message)

    def _deliver(self, message: dict) -> None:
        scope, key = message['scope'], message['key']
        if scope == 'access':
            kind, _, identifier = key.partition(':')
            group = self.users.get(identifier) if kind == 'user' else self.topics.get(key)
            if group:
                self.dirty |= group
                self.wake.set()
            return
        text = envelope(message['type'], message['data'], key if scope == 'topic' else None,
                        event_id=message['id'], sent_at=message['sent_at'])
        if scope == 'user':
            targets = self.users.get(key, ())
        elif scope == 'topic':
            targets = [item for item in self.topics.get(key, ()) if key not in item.pending]
        else:
            targets = self.connections()
        for connection in list(targets):
            connection.send(text)

    async def _recheck_loop(self) -> None:
        """One batched check at a time, so permission checks cannot exhaust the DB pool."""
        loop = asyncio.get_running_loop()
        next_full = loop.time() + RECHECK_SECONDS
        while True:
            with suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), max(next_full - loop.time(), 0))
            self.wake.clear()
            changed, self.dirty = self.dirty, set()
            full = loop.time() >= next_full
            if full:
                next_full = loop.time() + RECHECK_SECONDS
            targets = self.connections() if full else list(changed)
            if not targets:
                continue
            try:
                self._apply(await self.authorize(targets))
            except Exception as error:
                logger.warning('Realtime permission check failed: %s', type(error).__name__)
                # A known change must not be ignored; the client re-authenticates on reconnect.
                for connection in changed:
                    connection.close(CLOSE_OVERLOADED)

    def _apply(self, decisions: dict) -> None:
        for connection, topics in decisions.items():
            if isinstance(topics, int):
                connection.close(topics)
                continue
            for topic, error in topics.items():
                if error and topic in connection.topics and topic not in connection.pending:
                    self.unsubscribe(connection, topic)
                    connection.send(envelope('subscription.revoked', topic=topic))


class RedisRelay:
    """Fan-out between instances. Loss is reported to clients as `resync`, never to requests."""

    def __init__(self, url: str, channel: str, deliver, client=None):
        self.channel = channel
        self.deliver = deliver
        self.origin = str(uuid4())
        self.queue: asyncio.Queue[dict] = asyncio.Queue(RELAY_QUEUE_SIZE)
        self.lost = False
        # Connections are lazy: an unavailable Redis cannot block startup.
        self.client = client or Redis.from_url(
            url, socket_connect_timeout=2, socket_timeout=5, health_check_interval=15, max_connections=4)

    async def close(self) -> None:
        with suppress(Exception):
            await self.client.aclose()

    @staticmethod
    def resync() -> dict:
        return {'id': str(uuid4()), 'scope': 'all', 'key': '', 'type': 'resync', 'data': {},
                'sent_at': datetime.now(UTC).isoformat().replace('+00:00', 'Z')}

    def enqueue(self, message: dict) -> None:
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            self.lost = True

    async def _publish(self, payload: str) -> None:
        async with asyncio.timeout(3):
            try:
                await self.client.publish(self.channel, payload)
            except RedisConnectionError:
                # An idle pooled connection died with a Redis restart. Signals are safe to repeat.
                await self.client.publish(self.channel, payload)

    async def publish_loop(self) -> None:
        delay = 1
        while True:
            message = self.resync() if self.lost else await self.queue.get()
            try:
                await self._publish(json.dumps({**message, 'origin': self.origin}))
                if message['type'] == 'resync':
                    self.lost = False
                delay = 1
            except Exception as error:
                if not self.lost:
                    logger.warning('Realtime relay publish failed: %s', type(error).__name__)
                # Peers missed signals: drop the backlog and tell them to resync once Redis is back.
                self.lost = True
                while not self.queue.empty():
                    self.queue.get_nowait()
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    async def subscribe_loop(self) -> None:
        delay, interrupted = 1, False
        while True:
            try:
                async with self.client.pubsub() as pubsub:
                    await pubsub.subscribe(self.channel)
                    while True:
                        item = await pubsub.get_message(timeout=1)
                        if item is None:
                            continue
                        if item['type'] == 'subscribe':
                            delay = 1
                            if interrupted:
                                interrupted = False
                                self.deliver(self.resync())
                        elif item['type'] == 'message':
                            self._receive(item['data'])
            except Exception as error:
                if not interrupted:
                    logger.warning('Realtime relay subscription failed: %s', type(error).__name__)
                interrupted = True
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    def _receive(self, payload) -> None:
        try:
            message = json.loads(payload)
            if message['origin'] != self.origin:
                self.deliver(message)
        except (ValueError, KeyError, TypeError):
            logger.warning('Ignored a malformed realtime relay message')


hub = RealtimeHub()


def realtime_active() -> bool:
    return hub.running


def _after_commit(db, scope, key, event_type, data) -> None:
    unit_of_work = db.info.get('unit_of_work')
    if unit_of_work is None or not hub.running:
        return
    unit_of_work.after_commit(lambda: hub.publish(scope, key, event_type, data() if callable(data) else data))


def signal(db, event_type: str, data, *, user_id: str | None = None, topic: str | None = None) -> None:
    """Announce a change once the current Unit of Work commits."""
    _after_commit(db, 'user' if user_id else 'topic', user_id or topic, event_type, data)


def access_changed(db, kind: str, identifier) -> None:
    """Re-check permissions of the affected connections once the current Unit of Work commits."""
    _after_commit(db, 'access', f'{kind}:{identifier}', '', {})
