"""Private, lifecycle-scoped HTTP client. Never log payloads or provider errors."""
import asyncio
import json
import logging
import math
from contextlib import contextmanager
from time import monotonic
from typing import Literal, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
DIMENSION = 384
MAX_RESPONSE_BYTES = 128 * 1024
GENERATION_CONCURRENCY = 8
GENERATION_FAILURE_LIMIT = 5
logger = logging.getLogger(__name__)


class AIUnavailable(Exception):
    """Safe signal to fall back or defer a background job."""


class PassageTooLong(AIUnavailable):
    pass


class AINotProcessed(AIUnavailable):
    """The AI Service was unreachable or refused before generating, so no tokens were spent."""


class AIContentBlocked(Exception):
    """The provider refused this input; the service itself is healthy."""


class GenerationUsage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class GenerationResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    prompt_version: str = Field(pattern=r"^[\w.-]{1,50}$")
    model: str = Field(pattern=r"^[\w.-]{1,100}$")
    usage: GenerationUsage


class DraftResult(GenerationResult):
    title: str = Field(min_length=5, max_length=255)
    content: str = Field(min_length=1, max_length=3000)
    tags: list[str] = Field(max_length=5)


class ModerationFlag(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    category: Literal["spam", "harassment", "hate_speech", "violence", "misinformation", "other"]
    quote: str = Field(max_length=500)
    explanation: str = Field(min_length=1, max_length=500)


class ModerationResult(GenerationResult):
    summary: str = Field(min_length=1, max_length=1000)
    flags: list[ModerationFlag] = Field(max_length=10)


Result = TypeVar("Result", bound=GenerationResult)


class GenerationGate:
    """Slots and cooldown for generation only, so provider faults never pause embeddings."""

    def __init__(self, cooldown: float):
        self.cooldown = cooldown
        self.active = 0
        self.failures = 0
        self.retry_at = 0.0

    @contextmanager
    def admit(self):
        # After a cooldown a single call probes the service before full traffic returns.
        slots = 1 if self.failures >= GENERATION_FAILURE_LIMIT else GENERATION_CONCURRENCY
        if self.active >= slots or monotonic() < self.retry_at:
            raise AIUnavailable
        self.active += 1
        try:
            yield
        finally:
            self.active -= 1

    def succeeded(self):
        self.failures = 0
        self.retry_at = 0.0

    def failed(self):
        self.failures += 1
        if self.failures >= GENERATION_FAILURE_LIMIT:
            self.retry_at = monotonic() + self.cooldown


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
        self.generation = GenerationGate(settings.ai_cooldown_seconds)
        self.generation_timeout = settings.ai_generation_timeout_ms / 1000
        # A separate pool: slow drafts must not hold the connections embeddings need.
        self.generation_http = httpx.AsyncClient(
            base_url=url, headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(self.generation_timeout, connect=settings.ai_connect_timeout_ms / 1000),
            limits=httpx.Limits(max_connections=GENERATION_CONCURRENCY, max_keepalive_connections=2),
            trust_env=False, follow_redirects=False, transport=transport,
        )

    async def close(self):
        await self.http.aclose()
        await self.generation_http.aclose()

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

    async def _request_generation(self, path: str, payload: dict, result_type: type[Result]) -> Result:
        async with self.generation_http.stream("POST", path, json=payload) as response:
            status = response.status_code
            if status == 503 or (400 <= status < 500 and status != 422):
                raise AINotProcessed(f"HTTP {status}")
            if status not in (200, 422):
                raise AIUnavailable(f"HTTP {status}")
            body = bytearray()
            async for block in response.aiter_bytes():
                if len(body) + len(block) > MAX_RESPONSE_BYTES:
                    raise AIUnavailable("response too large")
                body.extend(block)
        if status == 422:
            data = json.loads(body)
            if isinstance(data, dict) and data.get("detail") == "content_blocked":
                raise AIContentBlocked
            raise AINotProcessed("HTTP 422")
        return result_type.model_validate_json(bytes(body))

    async def draft(self, payload: dict) -> DraftResult:
        return await self._generate("Draft", "/internal/v1/draft", payload, DraftResult)

    async def moderate(self, payload: dict) -> ModerationResult:
        return await self._generate("Moderation", "/internal/v1/moderation", payload, ModerationResult)

    async def _generate(self, name: str, path: str, payload: dict, result_type: type[Result]) -> Result:
        """Call once, without retries, while holding a slot from `generation.admit()`.

        AINotProcessed means the request cost nothing. Any other failure may have spent tokens.
        """
        try:
            async with asyncio.timeout(self.generation_timeout):
                result = await self._request_generation(path, payload, result_type)
        except AIContentBlocked:
            self.generation.succeeded()
            raise
        except (AIUnavailable, httpx.HTTPError, TimeoutError, ValueError, RecursionError) as error:
            self.generation.failed()
            # Validation errors can quote the generated text, so only their type is logged.
            reason = str(error) if isinstance(error, AIUnavailable) else type(error).__name__
            logger.warning("%s generation unavailable: %s", name, reason)
            if isinstance(error, (AINotProcessed, httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
                raise AINotProcessed from None
            raise AIUnavailable from None
        self.generation.succeeded()
        return result


def create_client(settings: Settings) -> AIServiceClient | None:
    if not settings.ai_service_enabled:
        return None
    try:
        return AIServiceClient(settings)
    except (ValueError, httpx.InvalidURL):
        logger.warning("AI service disabled due to invalid configuration")
        return None
