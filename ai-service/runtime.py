"""Shared service authentication and per-capability limits on one event loop."""
import asyncio
import hmac
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from time import monotonic
from typing import AsyncIterator, Callable, TypeVar

from fastapi import HTTPException, Request

T = TypeVar("T")


def setting(name: str, default: int, upper: int, lower: int = 1) -> int:
    # PR #29 variables remain aliases for embeddings only.
    value = os.getenv(name)
    if value is None and name.startswith("AI_EMBEDDING_"):
        value = os.getenv(name.replace("AI_EMBEDDING_", "AI_", 1))
    number = int(value) if value is not None else default
    if not lower <= number <= upper:
        raise ValueError(f"Invalid {name}")
    return number


def enabled(name: str, default: bool) -> bool:
    value = os.getenv(name, str(default)).lower()
    if value not in {"true", "false"}:
        raise ValueError(f"Invalid {name}")
    return value == "true"


def service_auth() -> bytes:
    token = os.getenv("AI_SERVICE_TOKEN", "")
    if not token.isascii() or len(token.strip()) < 32 or any(c.isspace() for c in token):
        raise RuntimeError("AI_SERVICE_TOKEN must be configured")
    return b"Bearer " + token.encode()


def authenticate(request: Request) -> None:
    supplied = request.headers.get("authorization", "").encode()
    if not hmac.compare_digest(supplied, request.app.state.runtime.auth):
        raise HTTPException(401, "unauthorized")


async def read_json(request: Request, max_bytes: int) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "json_required")
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > max_bytes:
            raise HTTPException(413, "payload_too_large")
        data.extend(part)
    return bytes(data)


class Slot:
    """Hold capacity for native work even when its HTTP caller has left."""

    def __init__(self):
        self.future: asyncio.Future | None = None

    async def run_native(self, pool: ThreadPoolExecutor, work: Callable[..., T], *args) -> T:
        if self.future is not None:
            raise RuntimeError("Only one native job per slot")
        self.future = asyncio.get_running_loop().run_in_executor(pool, work, *args)
        return await asyncio.shield(self.future)


class Capability:
    def __init__(self, prefix: str, *, active: bool, timeout_ms: int, limit: int, rpm: int):
        self.enabled = enabled(f"{prefix}_ENABLED", active)
        self.ready = False
        self.limit = setting(f"{prefix}_CONCURRENCY", limit, 4)
        self.timeout = setting(f"{prefix}_TIMEOUT_MS", timeout_ms, 120000) / 1000
        self.rpm = setting(f"{prefix}_REQUESTS_PER_MINUTE", rpm, 10000)
        self.requests: deque[float] = deque()
        self.busy = 0

    @property
    def available(self) -> bool:
        return self.enabled and self.ready

    def _reserve(self) -> None:
        if not self.available:
            raise HTTPException(503, "not_ready")
        now = monotonic()
        while self.requests and self.requests[0] <= now - 60:
            self.requests.popleft()
        if self.busy >= self.limit or len(self.requests) >= self.rpm:
            raise HTTPException(429, "busy")
        self.requests.append(now)
        self.busy += 1

    def _release(self, future: asyncio.Future | None) -> None:
        self.busy -= 1
        if future is not None and not future.cancelled():
            future.exception()  # Consume errors after a timeout or disconnect.

    @asynccontextmanager
    async def admit(self, request: Request) -> AsyncIterator[Slot]:
        authenticate(request)
        self._reserve()
        slot = Slot()
        try:
            async with asyncio.timeout(self.timeout):
                yield slot
        except TimeoutError:
            raise HTTPException(504, "deadline_exceeded") from None
        finally:
            # A done callback alone may run after the next request on Python 3.13.
            if slot.future is None or slot.future.done():
                self._release(slot.future)
            else:
                slot.future.add_done_callback(self._release)
