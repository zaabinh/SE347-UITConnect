"""Shared Redis foundation: two clients, key names and an outage pause.

Redis is optional. Without REDIS_URL, or while Redis is down, the API must keep working, so
every feature that uses Redis needs its own answer for "Redis did not respond". Pattern:

    client, health = request.app.state.redis, request.app.state.redis_health
    if client is not None and health.available():
        try:
            value = client.get(redis_key(settings, 'area', 'name'))
            health.success()
        except RedisError as error:
            health.failure(error)

Lifespan (app/core/lifespan.py) creates and closes the clients. Do not create one per request.
"""

import logging
from collections.abc import Callable
from threading import Lock
from time import monotonic

from redis import BlockingConnectionPool, Redis
from redis.asyncio import BlockingConnectionPool as AsyncBlockingConnectionPool
from redis.asyncio import Redis as AsyncRedis
from redis.asyncio.retry import Retry as AsyncRetry
from redis.backoff import NoBackoff
from redis.retry import Retry

from app.core.config import Settings

# The server shows INFO messages of this logger; app.* loggers show only warnings.
logger = logging.getLogger("uvicorn.error")

CONNECT_TIMEOUT = 0.2
SOCKET_TIMEOUT = 0.3
# How long a call waits when every pooled connection is busy.
POOL_TIMEOUT = 0.3
PAUSE_SECONDS = 5


def create_redis(settings: Settings) -> Redis | None:
    """Client for synchronous routes and services, which run in threads. None means off."""
    url = settings.redis_url.get_secret_value()
    if not url:
        return None
    # The default pool raises at once when it is full, which would look like a Redis outage.
    # from_pool() makes close() also close the pool's connections. Nothing connects yet.
    return Redis.from_pool(BlockingConnectionPool.from_url(
        url, max_connections=20, timeout=POOL_TIMEOUT, decode_responses=True,
        socket_connect_timeout=CONNECT_TIMEOUT, socket_timeout=SOCKET_TIMEOUT,
        retry=Retry(NoBackoff(), 0)))


def create_async_redis(settings: Settings, *, socket_timeout: float = SOCKET_TIMEOUT) -> AsyncRedis | None:
    """Client for `async def` code. None means off.

    `socket_timeout` limits the wait for one reply. A Pub/Sub listener, which is normally idle,
    can create its own client with a longer value; it must then close that client itself.
    """
    url = settings.redis_url.get_secret_value()
    if not url:
        return None
    return AsyncRedis.from_pool(AsyncBlockingConnectionPool.from_url(
        url, max_connections=10, timeout=POOL_TIMEOUT, decode_responses=True,
        socket_connect_timeout=CONNECT_TIMEOUT, socket_timeout=socket_timeout,
        retry=AsyncRetry(NoBackoff(), 0)))


def redis_key(settings: Settings, area: str, *parts) -> str:
    """Build every key here, so environments and features sharing one Redis never collide.

    Raise v1 when a stored format changes. Hash user-typed text before passing it as a part.
    """
    return ":".join(["uitconnect", settings.app_env, area, "v1", *map(str, parts)])


class RedisHealth:
    """Remember an outage, so requests skip a dead Redis instead of each waiting for a timeout.

    One instance is shared by request threads and the event loop, so state changes hold a lock.
    """

    def __init__(self, clock: Callable[[], float] = monotonic):
        """Start as healthy. Tests pass a fake clock."""
        self._clock = clock
        self._lock = Lock()
        self._down = False
        self._retry_at = 0.0

    def available(self) -> bool:
        """Say whether to try Redis now. Ask once per attempt, then report the outcome."""
        with self._lock:
            if not self._down:
                return True
            if self._clock() < self._retry_at:
                return False
            # The pause is over: this caller probes Redis while the others keep skipping it.
            # Starting a new pause here also covers a probe that never reports back.
            self._retry_at = self._clock() + PAUSE_SECONDS
            return True

    def success(self) -> None:
        """Report that Redis answered."""
        with self._lock:
            recovered, self._down = self._down, False
        if recovered:
            logger.info("Redis available again")

    def failure(self, error: BaseException) -> None:
        """Report a failed call and pause. Log only the type: messages can contain the address."""
        with self._lock:
            first, self._down = not self._down, True
            self._retry_at = self._clock() + PAUSE_SECONDS
        if first:
            logger.warning("Redis unavailable: %s", type(error).__name__)
