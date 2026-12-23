"""Per-process WebSocket fan-out with an optional Redis Pub/Sub relay."""

import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket

logger = logging.getLogger(__name__)
REDIS_CHANNEL = "uitconnect:realtime:v1"


class RealtimeHub:
    def __init__(self, redis_url: str = ""):
        self.redis_url = redis_url
        self.loop: asyncio.AbstractEventLoop | None = None
        self._users: dict[str, set[WebSocket]] = defaultdict(set)
        self._topics: dict[str, set[WebSocket]] = defaultdict(set)
        self._socket_users: dict[WebSocket, str] = {}
        self._socket_topics: dict[WebSocket, set[str]] = defaultdict(set)
        self._lock = asyncio.Lock()
        self._redis_sync = None
        self._redis_async = None
        self._listener: asyncio.Task | None = None

    async def start(self):
        self.loop = asyncio.get_running_loop()
        if not self.redis_url:
            return
        try:
            from redis import Redis
            from redis.asyncio import Redis as AsyncRedis

            self._redis_sync = Redis.from_url(
                self.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2
            )
            self._redis_sync.ping()
            self._redis_async = AsyncRedis.from_url(self.redis_url, decode_responses=True)
            self._listener = asyncio.create_task(self._listen_redis())
            logger.info("Realtime Redis Pub/Sub enabled")
        except Exception:
            logger.exception("Redis unavailable; realtime is local to this API instance")
            self._redis_sync = None
            self._redis_async = None

    async def stop(self):
        if self._listener:
            self._listener.cancel()
            try:
                await self._listener
            except asyncio.CancelledError:
                pass
        if self._redis_async:
            await self._redis_async.aclose()
        if self._redis_sync:
            self._redis_sync.close()

    async def _listen_redis(self):
        while True:
            pubsub = self._redis_async.pubsub()
            try:
                await pubsub.subscribe(REDIS_CHANNEL)
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    try:
                        envelope = json.loads(message["data"])
                        await self._deliver_local(envelope)
                    except (ValueError, KeyError, TypeError):
                        logger.warning("Dropped malformed realtime Pub/Sub envelope")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Redis Pub/Sub listener interrupted; reconnecting")
                await asyncio.sleep(2)
            finally:
                await pubsub.aclose()

    async def connect(self, websocket: WebSocket, user_id: str):
        await websocket.accept(subprotocol="uitconnect.notifications.v1")
        async with self._lock:
            self._users[user_id].add(websocket)
            self._socket_users[websocket] = user_id

    async def disconnect(self, websocket: WebSocket):
        async with self._lock:
            user_id = self._socket_users.pop(websocket, None)
            if user_id:
                self._users[user_id].discard(websocket)
                if not self._users[user_id]:
                    self._users.pop(user_id, None)
            for topic in self._socket_topics.pop(websocket, set()):
                self._topics[topic].discard(websocket)
                if not self._topics[topic]:
                    self._topics.pop(topic, None)

    async def subscribe(self, websocket: WebSocket, topic: str):
        async with self._lock:
            if websocket in self._socket_users:
                self._topics[topic].add(websocket)
                self._socket_topics[websocket].add(topic)

    async def unsubscribe(self, websocket: WebSocket, topic: str):
        async with self._lock:
            self._topics[topic].discard(websocket)
            self._socket_topics[websocket].discard(topic)
            if not self._topics[topic]:
                self._topics.pop(topic, None)

    async def _deliver_local(self, envelope: dict):
        target_type, target_id = envelope["target_type"], envelope["target_id"]
        async with self._lock:
            sockets = set(self._users.get(target_id, ())) if target_type == "user" else set(self._topics.get(target_id, ()))
        stale = []
        for websocket in sockets:
            try:
                await websocket.send_json(envelope["event"])
            except Exception:
                stale.append(websocket)
        for websocket in stale:
            await self.disconnect(websocket)
        event_payload = envelope["event"]
        if target_type == "topic" and event_payload.get("event") == "moderation.content.updated":
            data = event_payload.get("data", {})
            if not data.get("comment_id") and data.get("status") not in {None, "active"}:
                async with self._lock:
                    for websocket in sockets:
                        self._topics[target_id].discard(websocket)
                        self._socket_topics[websocket].discard(target_id)
                    if not self._topics[target_id]:
                        self._topics.pop(target_id, None)

    def publish(self, *, target_type: str, target_id: str, event: dict):
        if self._redis_sync:
            envelope = json.dumps({"target_type": target_type, "target_id": target_id, "event": event})
            try:
                self._redis_sync.publish(REDIS_CHANNEL, envelope)
                return
            except Exception:
                logger.exception("Realtime Redis publish failed; falling back to this API instance")
        if self.loop and not self.loop.is_closed():
            asyncio.run_coroutine_threadsafe(
                self._deliver_local({"target_type": target_type, "target_id": target_id, "event": event}),
                self.loop,
            )


_hub: RealtimeHub | None = None


def configure_hub(hub: RealtimeHub | None):
    global _hub
    _hub = hub


def publish_user_event(user_id: str, event: dict):
    if _hub:
        _hub.publish(target_type="user", target_id=user_id, event=event)


def publish_topic_event(topic: str, event: dict):
    if _hub:
        _hub.publish(target_type="topic", target_id=topic, event=event)
