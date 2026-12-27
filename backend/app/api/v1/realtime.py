"""WebSocket endpoint: handshake, session lifetime and topic authorization."""

import asyncio
import json
import time
from contextlib import suppress
from datetime import datetime

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core import realtime
from app.core.exceptions import ApplicationError
from app.core.realtime import MODERATION_TOPIC, Connection, envelope, hub
from app.core.security import decode_token
from app.db.session import SessionLocal
from app.modules.auth.models import AuthSession
from app.modules.auth.service import is_profile_completed
from app.modules.posts.domain import is_admin, require_post, require_visible
from app.modules.posts.models import Post
from app.modules.users.models import User

AUTH_TIMEOUT_SECONDS = 5
EXPIRY_WARNING_SECONDS = 60
SEND_TIMEOUT_SECONDS = 10
MAX_MESSAGE_BYTES = 8192
MAX_MESSAGES, MESSAGE_WINDOW_SECONDS = 30, 10
ID_BATCH = 500  # SQL Server allows at most 2100 parameters per statement.
MAX_SQL_INT = 2**31 - 1

router = APIRouter()


class ProtocolError(Exception):
    def __init__(self, code: int):
        self.code = code


def post_id_of(topic: str) -> int | None:
    kind, _, value = topic.partition(':')
    if kind != 'post' or not value.isascii() or not value.isdigit() or len(value) > 10:
        return None
    post_id = int(value)
    return post_id if topic == realtime.post_topic(post_id) and 0 < post_id <= MAX_SQL_INT else None


def _load(db, model, ids):
    ids = list(ids)
    rows = []
    for start in range(0, len(ids), ID_BATCH):
        rows += db.query(model).filter(model.id.in_(ids[start:start + ID_BATCH])).all()
    return rows


def _topic_error(topic, user, posts) -> str | None:
    """The same visibility policy as REST, expressed as a subscription error code."""
    if topic == MODERATION_TOPIC:
        return None if is_admin(user) else 'FORBIDDEN'
    try:
        require_visible(require_post(posts.get(post_id_of(topic))), user)
    except ApplicationError as error:
        return 'NOT_FOUND' if error.status_code == 404 else 'FORBIDDEN'
    return None


def check_access(wanted: list[tuple[str, str, frozenset[str]]]) -> list[dict[str, str | None] | int]:
    """Current permissions of (user, session, topics), with the same account rules as REST.

    A number is the close code of a connection that may not stay open.
    """
    with SessionLocal() as db:
        users = {user.id.lower(): user for user in _load(db, User, {user_id for user_id, _, _ in wanted})}
        # SQL Server may return IDs in upper case.
        sessions = {session.id.lower(): session
                    for session in _load(db, AuthSession, {session_id for _, session_id, _ in wanted})}
        post_ids = {post_id_of(topic) for _, _, topics in wanted for topic in topics} - {None}
        posts = {post.id: post for post in _load(db, Post, post_ids)}
        result = []
        for user_id, session_id, topics in wanted:
            user, session = users.get(user_id), sessions.get(session_id)
            if (user is None or user.status.lower() != 'active' or not user.is_verified
                    or not is_profile_completed(user)):
                result.append(realtime.CLOSE_FORBIDDEN)
            elif session is None or session.user_id.lower() != user_id or session.expires_at < datetime.utcnow():
                # The client tries one refresh, which fails when the session has really ended.
                result.append(realtime.CLOSE_UNAUTHENTICATED)
            else:
                result.append({topic: _topic_error(topic, user, posts) for topic in topics})
        return result


async def authorize(connections: list[Connection]) -> dict:
    wanted = [(connection.user_id, connection.session_id, frozenset(connection.topics)) for connection in connections]
    # A dedicated small limit keeps reconnect storms away from REST's threads and DB pool.
    decisions = await anyio.to_thread.run_sync(check_access, wanted, limiter=_limiter())
    return dict(zip(connections, decisions))


_limiters: dict = {}


def _limiter() -> anyio.CapacityLimiter:
    loop = asyncio.get_running_loop()
    if loop not in _limiters:
        _limiters.clear()
        _limiters[loop] = anyio.CapacityLimiter(3)
    return _limiters[loop]


def read_token(token) -> tuple[str, float, str]:
    """User ID, expiry time and session ID of an access token."""
    if not isinstance(token, str):
        raise ProtocolError(realtime.CLOSE_PROTOCOL)
    try:
        claims = decode_token(token)
    except ValueError:
        raise ProtocolError(realtime.CLOSE_UNAUTHENTICATED) from None
    if claims.get('type') != 'access' or not all(claims.get(name) for name in ('sub', 'exp', 'sid')):
        raise ProtocolError(realtime.CLOSE_UNAUTHENTICATED)
    return str(claims['sub']).lower(), float(claims['exp']), str(claims['sid']).lower()


async def receive(websocket: WebSocket) -> dict:
    message = await websocket.receive()
    if message['type'] == 'websocket.disconnect':
        raise WebSocketDisconnect(message.get('code', 1005))
    text = message.get('text')
    if text is None or len(text.encode()) > MAX_MESSAGE_BYTES:
        raise ProtocolError(realtime.CLOSE_PROTOCOL)
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError):
        raise ProtocolError(realtime.CLOSE_PROTOCOL) from None
    if not isinstance(payload, dict):
        raise ProtocolError(realtime.CLOSE_PROTOCOL)
    return payload


async def handshake(websocket: WebSocket) -> Connection:
    try:
        payload = await asyncio.wait_for(receive(websocket), AUTH_TIMEOUT_SECONDS)
    except TimeoutError:
        raise ProtocolError(realtime.CLOSE_AUTH_TIMEOUT) from None
    if payload.get('type') != 'auth':
        raise ProtocolError(realtime.CLOSE_UNAUTHENTICATED)
    connection = Connection(*read_token(payload.get('token')))
    # Register before checking: a ban committed in between then reaches this connection.
    if not hub.add(connection):
        raise ProtocolError(realtime.CLOSE_LIMIT)
    try:
        decision = (await authorize([connection]))[connection]
        if isinstance(decision, int):
            raise ProtocolError(decision)
    except BaseException:
        hub.remove(connection)
        raise
    return connection


async def subscribe(connection: Connection, topic) -> None:
    def reject(code):
        connection.send(envelope('subscription.error', {'code': code}, topic if isinstance(topic, str) else None))

    if not isinstance(topic, str) or (topic != MODERATION_TOPIC and post_id_of(topic) is None):
        return reject('INVALID_TOPIC')
    if topic not in connection.topics:
        if len(connection.topics) >= realtime.MAX_TOPICS:
            return reject('LIMIT')
        # Registered but muted until allowed, so no status change is missed and nothing leaks.
        connection.pending.add(topic)
        hub.subscribe(connection, topic)
        decision = (await authorize([connection]))[connection]
        if isinstance(decision, int):
            return connection.close(decision)
        if decision[topic]:
            hub.unsubscribe(connection, topic)
            return reject(decision[topic])
        connection.pending.discard(topic)
        # A change committed during the check was skipped while pending; look once more.
        hub.dirty.add(connection)
        hub.wake.set()
    connection.send(envelope('subscribed', topic=topic))


async def read_messages(websocket: WebSocket, connection: Connection) -> None:
    window, count = time.monotonic(), 0
    while True:
        payload = await receive(websocket)
        now = time.monotonic()
        if now - window >= MESSAGE_WINDOW_SECONDS:
            window, count = now, 0
        count += 1
        if count > MAX_MESSAGES:
            raise ProtocolError(realtime.CLOSE_LIMIT)
        kind = payload.get('type')
        if kind == 'auth':
            user_id, expires_at, session_id = read_token(payload.get('token'))
            if user_id != connection.user_id:
                raise ProtocolError(realtime.CLOSE_UNAUTHENTICATED)
            connection.expires_at = expires_at
            connection.reauthenticated.set()
            if session_id != connection.session_id:  # The user signed in again in this tab.
                connection.session_id = session_id
                hub.dirty.add(connection)
                hub.wake.set()
        elif kind == 'subscribe':
            await subscribe(connection, payload.get('topic'))
        elif kind == 'unsubscribe':
            if isinstance(payload.get('topic'), str):
                hub.unsubscribe(connection, payload['topic'])
        else:
            raise ProtocolError(realtime.CLOSE_PROTOCOL)


async def write_messages(websocket: WebSocket, connection: Connection) -> None:
    while True:
        try:
            message = await asyncio.wait_for(connection.outbox.get(), realtime.HEARTBEAT_SECONDS)
        except TimeoutError:
            message = envelope('heartbeat')
        try:
            await asyncio.wait_for(websocket.send_text(message), SEND_TIMEOUT_SECONDS)
        except TimeoutError:
            raise ProtocolError(realtime.CLOSE_OVERLOADED) from None


async def watch_expiry(connection: Connection) -> None:
    """Enforce `exp` on a timer, independent of anything the client sends."""
    warned = None
    while (remaining := connection.expires_at - time.time()) > 0:
        if remaining <= EXPIRY_WARNING_SECONDS and warned != connection.expires_at:
            warned = connection.expires_at
            connection.send(envelope('auth.expiring', {'expires_at': int(connection.expires_at)}))
        wait = remaining if warned == connection.expires_at else remaining - EXPIRY_WARNING_SECONDS
        with suppress(TimeoutError):
            await asyncio.wait_for(connection.reauthenticated.wait(), wait)
        connection.reauthenticated.clear()
    raise ProtocolError(realtime.CLOSE_UNAUTHENTICATED)


async def serve(websocket: WebSocket, connection: Connection) -> int:
    connection.send(envelope('ready', {'heartbeat_seconds': realtime.HEARTBEAT_SECONDS}))
    tasks = [asyncio.create_task(job) for job in (
        read_messages(websocket, connection), write_messages(websocket, connection),
        watch_expiry(connection), connection.closed.wait())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        # Unlike gather(), wait() keeps the original cancellation when it is cancelled itself.
        await asyncio.wait(tasks)
        for task in tasks:
            if not task.cancelled():
                task.exception()
    if connection.closed.is_set():
        return connection.close_code
    for task in done:
        task.result()
    return realtime.CLOSE_GOING_AWAY


@router.websocket('/ws')
async def realtime_socket(websocket: WebSocket):
    # Browsers do not apply CORS to WebSockets, so the origin is checked here.
    if websocket.headers.get('origin') not in websocket.app.state.settings.cors_allowed_origins:
        await websocket.close()
        return
    await websocket.accept()
    connection, code = None, realtime.CLOSE_DISABLED
    try:
        if hub.running:
            connection = await handshake(websocket)
            code = await serve(websocket, connection)
    except WebSocketDisconnect:
        return
    except ProtocolError as error:
        code = error.code
    except Exception as error:
        # Never log messages or tokens. The client retries with backoff.
        realtime.logger.warning('Realtime connection failed: %s', type(error).__name__)
        code = realtime.CLOSE_OVERLOADED
    finally:
        if connection is not None:
            hub.remove(connection)
    with suppress(Exception):
        await asyncio.wait_for(websocket.close(code), SEND_TIMEOUT_SECONDS)
