"""Daily generation quota. Each charge and refund covers the user and the shared budget together."""

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import ceil
from typing import Protocol

from app.core.config import Settings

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


def create_limiter(settings: Settings) -> UsageLimiter | None:
    """Return None, which keeps generation off, until a shared Redis limiter exists."""
    if settings.app_env in {"development", "test"}:
        return FakeUsageLimiter({
            "draft": settings.ai_draft_daily_limit,
            "moderation": settings.ai_moderation_daily_limit,
        }, settings.ai_global_daily_limit)
    if settings.ai_draft_enabled or settings.ai_moderation_enabled:
        logger.warning("AI generation stays unavailable: no shared usage limiter for this environment")
    return None
