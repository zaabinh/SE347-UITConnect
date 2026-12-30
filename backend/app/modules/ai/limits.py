"""Daily generation quota. Each charge and refund covers the user and the shared budget together."""

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import ceil
from typing import Protocol

from redis.exceptions import RedisError, ResponseError
from starlette.datastructures import State

from app.core.config import Settings
from app.core.redis import redis_key

logger = logging.getLogger("uvicorn.error")


class QuotaExceeded(Exception):
    def __init__(self, retry_after: int):
        super().__init__("Daily AI quota exceeded")
        self.retry_after = retry_after


class LimiterUnavailable(Exception):
    """The shared budget is spent or usage cannot be counted, so nothing may be generated."""


@dataclass(frozen=True)
class Charge:
    """One use taken by consume(). It keeps the UTC day so a refund never credits another day."""

    user_id: str
    feature: str
    day: date


class UsageLimiter(Protocol):
    async def consume(self, user_id: str, feature: str) -> Charge:
        """Atomically take one use, or raise QuotaExceeded or LimiterUnavailable and take none."""

    async def refund(self, charge: Charge) -> None:
        """Atomically return a use to the day it was taken from. Call at most once per charge."""


def seconds_until_reset(now: datetime) -> int:
    midnight = datetime.combine(now.date() + timedelta(days=1), time(), UTC)
    return max(1, ceil((midnight - now).total_seconds()))


class FakeUsageLimiter:
    """In-memory counters for one development or test process. A restart clears them."""

    def __init__(self, limits: dict[str, int], global_limit: int,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.limits = limits
        self.global_limit = global_limit
        self.now = now
        self.day: date | None = None
        self.used: Counter[tuple[str, str]] = Counter()

    async def consume(self, user_id: str, feature: str) -> Charge:
        # There is no await below, so concurrent requests on the event loop cannot interleave.
        now = self.now()
        if now.date() != self.day:
            self.day = now.date()
            self.used.clear()
        if self.used[feature, user_id] >= self.limits[feature]:
            raise QuotaExceeded(seconds_until_reset(now))
        if self.used.total() >= self.global_limit:
            raise LimiterUnavailable
        self.used[feature, user_id] += 1
        return Charge(user_id, feature, self.day)

    async def refund(self, charge: Charge) -> None:
        # The shared total is the sum of these counters, so one step returns both.
        if charge.day == self.day:
            self.used[charge.feature, charge.user_id] -= 1


# Keys: the user's counter, then the shared one. Redis runs a script as one step, so requests on
# several API instances cannot both take the last use, and a full Redis refuses before any write.
CONSUME_SCRIPT = """
if tonumber(redis.call('GET', KEYS[1]) or '0') >= tonumber(ARGV[1]) then return 'user' end
if tonumber(redis.call('GET', KEYS[2]) or '0') >= tonumber(ARGV[2]) then return 'global' end
for _, key in ipairs(KEYS) do
  redis.call('INCR', key)
  redis.call('EXPIRE', key, ARGV[3])
end
return 'ok'
"""
# The counters may be gone after a Redis restart; they must not become negative, which is extra quota.
REFUND_SCRIPT = """
for _, key in ipairs(KEYS) do
  if tonumber(redis.call('GET', key) or '0') > 0 then redis.call('DECR', key) end
end
return 'ok'
"""
# Longer than the UTC day that a key belongs to, so a counter never disappears while it is in use.
KEY_SECONDS = 2 * 86400


class RedisUsageLimiter:
    """Counters shared by all API instances. When Redis cannot count, nothing may be generated."""

    def __init__(self, limits: dict[str, int], global_limit: int, settings: Settings, state: State,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        """`state` is app.state: its Redis client is created at startup, after this object."""
        self.limits = limits
        self.global_limit = global_limit
        self.settings = settings
        self.state = state
        self.now = now

    async def _run(self, script: str, charge: Charge, *args: int) -> str:
        """Run a script on the charge's two counters, or raise LimiterUnavailable."""
        client = getattr(self.state, "redis_async", None)
        if client is None or not self.state.redis_health.available():
            raise LimiterUnavailable
        keys = [redis_key(self.settings, "ai-quota", charge.day, *parts)
                for parts in ((charge.feature, charge.user_id), ("total",))]
        try:
            result = await client.eval(script, len(keys), *keys, *args)
        except ResponseError as error:
            # Redis answered but refused, for example because its memory is full. Not an outage.
            self.state.redis_health.success()
            logger.warning("Redis rejected an AI quota command: %s", type(error).__name__)
            raise LimiterUnavailable from None
        except RedisError as error:
            self.state.redis_health.failure(error)
            raise LimiterUnavailable from None
        self.state.redis_health.success()
        return result

    async def consume(self, user_id: str, feature: str) -> Charge:
        """See UsageLimiter. If Redis counts but its reply is lost, the use stays spent."""
        now = self.now()
        charge = Charge(user_id, feature, now.date())
        result = await self._run(CONSUME_SCRIPT, charge, self.limits[feature], self.global_limit, KEY_SECONDS)
        if result == "user":
            raise QuotaExceeded(seconds_until_reset(now))
        if result != "ok":
            raise LimiterUnavailable
        return charge

    async def refund(self, charge: Charge) -> None:
        """See UsageLimiter. Raises LimiterUnavailable if Redis fails; the use then stays spent."""
        await self._run(REFUND_SCRIPT, charge)


def create_limiter(settings: Settings, state: State | None = None) -> UsageLimiter | None:
    """Count in memory locally and in Redis elsewhere. None keeps generation off without REDIS_URL."""
    limits = {"draft": settings.ai_draft_daily_limit, "moderation": settings.ai_moderation_daily_limit}
    if settings.app_env in {"development", "test"}:
        return FakeUsageLimiter(limits, settings.ai_global_daily_limit)
    if state is not None and settings.redis_url.get_secret_value():
        return RedisUsageLimiter(limits, settings.ai_global_daily_limit, settings, state)
    if settings.ai_draft_enabled or settings.ai_moderation_enabled:
        logger.warning("AI generation stays unavailable: no shared usage limiter for this environment")
    return None
