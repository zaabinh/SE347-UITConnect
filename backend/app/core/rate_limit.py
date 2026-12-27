"""Limit repeated requests to the public auth endpoints, per account and per client address.

Counts live in the shared Redis (see app/core/redis.py), so all API instances share them. Without
Redis, or while it is down, each process counts in its own memory: sign-in keeps working and stays
limited, although every instance then allows the full limit.

The address limit is deliberately looser. Behind a hosting proxy or on campus Wi-Fi many people
share one address, and X-Forwarded-For is not trusted because a client can write it.
"""

from math import ceil
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request
from redis.exceptions import RedisError, ResponseError

from app.core.config import settings
from app.core.redis import redis_key
from app.core.security import hash_token

# Requests that send an email to the given address: enough to retry, too few to flood an inbox.
EMAIL_REQUESTS = 3
EMAIL_WINDOW_SECONDS = 15 * 60
# Bounds the memory that requests with ever-changing account names can use.
MAX_KEYS = 10_000


class InMemoryRateLimiter:
    """Count requests per key in fixed time windows. Safe to call from request threads."""

    def __init__(self):
        """Map each key to its count and the time when its window ends, oldest window first."""
        self._windows: dict[str, tuple[int, float]] = {}
        self._lock = Lock()

    def hit(self, key: str, window_seconds: int) -> tuple[int, float]:
        """Count one request; return the count so far and the seconds until it starts again."""
        now = monotonic()
        with self._lock:
            count, ends_at = self._windows.get(key, (0, 0.0))
            if ends_at <= now:
                # Removing the key first moves it to the end, which keeps the dict in age order.
                self._windows.pop(key, None)
                count, ends_at = 0, now + window_seconds
                if len(self._windows) >= MAX_KEYS:
                    self._make_room(now)
            self._windows[key] = (count + 1, ends_at)
            return count + 1, ends_at - now

    def _make_room(self, now: float) -> None:
        """Drop finished windows, or the oldest one when all are still running."""
        self._windows = {key: value for key, value in self._windows.items() if value[1] > now}
        if len(self._windows) >= MAX_KEYS:
            del self._windows[next(iter(self._windows))]

    def reset(self) -> None:
        """Forget every count. Used by tests."""
        with self._lock:
            self._windows.clear()


memory_limiter = InMemoryRateLimiter()

# One atomic step, so two requests cannot both see the last free place. Only Redis measures the
# time (through the key's expiry), so the clocks of the API servers do not matter.
COUNT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('PEXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('PTTL', KEYS[1])}
"""


def _hit(state, key: str, window_seconds: int) -> tuple[int, float]:
    """Count in Redis when it answers, otherwise in this process."""
    # Apps built without lifespan, as in tests, have no Redis client.
    client = getattr(state, "redis", None)
    if client is not None and state.redis_health.available():
        try:
            count, remaining_ms = client.eval(COUNT_SCRIPT, 1, key, window_seconds * 1000)
            state.redis_health.success()
            return count, remaining_ms / 1000
        except ResponseError:
            # Redis answered but refused, for example because its memory is full. Not an outage.
            state.redis_health.success()
        except RedisError as error:
            state.redis_health.failure(error)
    return memory_limiter.hit(key, window_seconds)


def _enforce(request: Request, action: str, scope: str, value: str, limit: int, window_seconds: int) -> None:
    """Reject the request with 429 and Retry-After once `value` has used up its limit."""
    # Only a digest reaches Redis: `value` is an email address, a username or an IP address.
    key = redis_key(settings, "auth-rate-limit", action, scope, hash_token(value))
    count, remaining = _hit(request.app.state, key, window_seconds)
    if count > limit:
        raise HTTPException(status_code=429, detail="Too many requests.",
                            headers={"Retry-After": str(max(1, ceil(remaining)))})


def auth_rate_limit(action: str):
    """Dependency that limits `action` per client address."""
    def dependency(request: Request) -> None:
        address = request.client.host if request.client else "unknown"
        _enforce(request, action, "ip", address,
                 settings.auth_rate_limit_ip_requests, settings.auth_rate_limit_window_seconds)

    return dependency


def limit_account(request: Request, action: str, account: str) -> None:
    """Limit password attempts for one account, whether or not that account exists."""
    _enforce(request, action, "account", account.strip().lower(),
             settings.auth_rate_limit_requests, settings.auth_rate_limit_window_seconds)


def limit_email(request: Request, action: str, email: str) -> None:
    """Limit how often anyone can make us send an email to one address."""
    _enforce(request, action, "account", email.strip().lower(), EMAIL_REQUESTS, EMAIL_WINDOW_SECONDS)
