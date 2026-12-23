from collections import defaultdict, deque
from math import ceil
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException, Request
from redis import Redis

from app.core.config import settings


class InMemoryRateLimiter:
    def __init__(self):
        self._requests: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> int | None:
        now = monotonic()
        cutoff = now - window_seconds
        with self._lock:
            timestamps = self._requests[key]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= limit:
                return max(1, ceil(timestamps[0] + window_seconds - now))
            timestamps.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._requests.clear()


class RedisRateLimiter:
    _script = """
    local key = KEYS[1]
    local limit = tonumber(ARGV[1])
    local window = tonumber(ARGV[2])
    local now = tonumber(ARGV[3])
    local member = ARGV[4]
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
    local count = redis.call('ZCARD', key)
    if count >= limit then
        local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
        return {0, math.ceil(tonumber(oldest[2]) + window - now)}
    end
    redis.call('ZADD', key, now, member)
    redis.call('PEXPIRE', key, window * 1000)
    return {1, 0}
    """

    def __init__(self, redis_url: str):
        self._redis = Redis.from_url(redis_url, decode_responses=True)

    def check(self, key: str, limit: int, window_seconds: int) -> int | None:
        allowed, retry_after = self._redis.eval(
            self._script,
            1,
            f"auth-rate-limit:{key}",
            limit,
            window_seconds,
            monotonic(),
            str(uuid4()),
        )
        return None if allowed else max(1, int(retry_after))

    def reset(self) -> None:
        for key in self._redis.scan_iter(match="auth-rate-limit:*"):
            self._redis.delete(key)


auth_rate_limiter = (
    RedisRateLimiter(settings.redis_url)
    if settings.redis_url
    else InMemoryRateLimiter()
)


def auth_rate_limit(
    endpoint: str,
    *,
    limit: int | None = None,
    window_seconds: int | None = None,
):
    def dependency(request: Request) -> None:
        client_host = request.client.host if request.client else "unknown"
        effective_limit = limit or settings.auth_rate_limit_requests
        effective_window = window_seconds or settings.auth_rate_limit_window_seconds
        retry_after = auth_rate_limiter.check(
            f"{endpoint}:{client_host}",
            effective_limit,
            effective_window,
        )
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail="Too many requests.",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency
