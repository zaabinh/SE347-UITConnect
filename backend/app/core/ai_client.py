"""Private, lifecycle-scoped HTTP client. Never log payloads or provider errors."""
import asyncio
import json
import logging
import math
from time import monotonic

import httpx

from app.core.config import Settings

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
DIMENSION = 384
logger = logging.getLogger(__name__)


class AIUnavailable(Exception):
    """Safe signal to fall back or defer a background job."""


class PassageTooLong(AIUnavailable):
    pass


def validate_vector(vector) -> None:
    if len(vector) != DIMENSION or any(type(n) not in (int, float) for n in vector):
        raise ValueError("invalid vector shape")
    if not math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-4):
        raise ValueError("invalid vector norm")


def decode(data: dict, count: int) -> list[list[float]]:
    if (data["model"] != MODEL or data["revision"] != REVISION
            or data["dimension"] != DIMENSION or len(data["items"]) != count):
        raise ValueError("incompatible model")
    vectors = []
    for index, item in enumerate(data["items"]):
        if item["id"] != str(index) or not isinstance(item["vector"], list):
            raise ValueError("invalid embedding response")
        validate_vector(item["vector"])
        vectors.append(item["vector"])
    return vectors


class AIServiceClient:
    def __init__(self, settings: Settings, *, transport=None):
        url = httpx.URL(settings.ai_service_url)
        token = settings.ai_service_token.get_secret_value()
        local = settings.app_env in {"development", "test"} and url.host in {
            "ai-service", "localhost", "127.0.0.1", "::1"
        }
        if not url.host or url.userinfo or url.query or url.fragment or url.path != "/":
            raise ValueError("Invalid AI service origin")
        if url.scheme != "https" and not (local and url.scheme == "http"):
            raise ValueError("AI service requires HTTPS")
        if not token.isascii() or len(token) < 32 or any(c.isspace() for c in token):
            raise ValueError("Invalid service token")
        self.timeout = settings.ai_timeout_ms / 1000
        self.cooldown = settings.ai_cooldown_seconds
        self.failure_limit = settings.ai_failure_limit
        self.failures = 0
        self.retry_at = 0.0
        self.probing = False
        self.http = httpx.AsyncClient(
            base_url=url, headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(self.timeout, connect=settings.ai_connect_timeout_ms / 1000),
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=2),
            trust_env=False, follow_redirects=False, transport=transport,
        )

    async def close(self):
        await self.http.aclose()

    async def _request(self, texts: list[str]):
        items = [{"id": str(i), "text": text} for i, text in enumerate(texts)]
        async with self.http.stream("POST", "/internal/v1/embeddings", json={"items": items}) as response:
            if response.status_code not in (200, 422):
                raise AIUnavailable
            payload = bytearray()
            async for block in response.aiter_bytes():
                if len(payload) + len(block) > 128 * 1024:
                    raise AIUnavailable
                payload.extend(block)
            data = json.loads(payload)
            if response.status_code == 422:
                if data["detail"] == "passage_too_long":
                    raise PassageTooLong
                raise AIUnavailable
            return decode(data, len(texts))

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not 1 <= len(texts) <= 8 or any(not s.strip() or len(s) > 1024 for s in texts):
            raise PassageTooLong
        if self.probing or monotonic() < self.retry_at:
            raise AIUnavailable
        self.probing = bool(self.retry_at)
        try:
            async with asyncio.timeout(self.timeout):
                vectors = await self._request(texts)
        except PassageTooLong:
            raise
        except (AIUnavailable, httpx.HTTPError, TimeoutError, ValueError, TypeError,
                KeyError, OverflowError, RecursionError):
            self.failures += 1
            if self.failures >= self.failure_limit:
                self.retry_at = monotonic() + self.cooldown
            logger.warning("Embedding unavailable, falling back or deferring")
            raise AIUnavailable from None
        finally:
            self.probing = False
        self.failures = 0
        self.retry_at = 0.0
        return vectors


def create_client(settings: Settings) -> AIServiceClient | None:
    if not settings.ai_service_enabled:
        return None
    try:
        return AIServiceClient(settings)
    except (ValueError, httpx.InvalidURL):
        logger.warning("AI service disabled due to invalid configuration")
        return None
