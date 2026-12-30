import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

log = logging.getLogger("uvicorn.error")

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/"
MODEL_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{0,99}")
ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
BLOCKED_REASONS = frozenset({"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "ESCALATION"})


class ProviderError(Exception):
    pass


class ProviderBusy(ProviderError):
    pass


class ContentBlocked(ProviderError):
    pass


class InvalidOutput(ProviderError):
    pass


@dataclass(frozen=True)
class ModelRequest:
    system: str
    data: str
    schema: dict
    max_output_tokens: int


@dataclass(frozen=True)
class ModelResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int


class ModelProvider(Protocol):
    async def generate(self, request: ModelRequest) -> ModelResult: ...

    async def close(self) -> None: ...


class FakeProvider:
    def __init__(self, *, text: str | None = None, error: Exception | None = None, delay: float = 0):
        self.text = text
        self.error = error
        self.delay = delay

    async def generate(self, request: ModelRequest) -> ModelResult:
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        text = self.text if self.text is not None else self._sample(json.loads(request.data))
        return ModelResult(
            text=text,
            model="fake",
            input_tokens=len((request.system + request.data).split()),
            output_tokens=len(text.split()),
        )

    async def close(self) -> None:
        await asyncio.sleep(0)

    @classmethod
    def _sample(cls, data: dict) -> str:
        return cls._draft(data) if "topic" in data else cls._moderation(data)

    @staticmethod
    def _moderation(data: dict) -> str:
        """Flag links so that both the clean and the flagged case can be tried offline."""
        english = data["language"] == "en"
        links = [word for word in data["content"].split() if word.startswith(("http://", "https://"))]
        return json.dumps({
            "summary": f"{'Sample review of' if english else 'Nhận xét mẫu về bài'}: {data['title']}",
            "flags": [{
                "category": "spam",
                "quote": link[:200],
                "explanation": "Sample: check this link." if english else "Mẫu: hãy kiểm tra đường dẫn này.",
            } for link in links[:1]],
        }, ensure_ascii=False)

    @staticmethod
    def _draft(data: dict) -> str:
        intro = "Sample draft about" if data["language"] == "en" else "Bản nháp mẫu về"
        paragraphs = [f"{intro}: {data['topic']}", *data["key_points"]]
        return json.dumps({
            "title": data["topic"],
            "content": "\n\n".join(paragraphs),
            "tags": data["allowed_tags"][:2],
        }, ensure_ascii=False)


def error_code(value) -> str:
    return value if isinstance(value, str) and ERROR_CODE.fullmatch(value) else "UNKNOWN"


def error_reason(response: httpx.Response) -> str:
    try:
        error = response.json()["error"]
        reasons = [detail["reason"] for detail in error.get("details", []) if "reason" in detail]
        return error_code(reasons[0] if reasons else error.get("status"))
    except (AttributeError, KeyError, TypeError, ValueError):
        return "UNKNOWN"


def read_result(data: dict, model: str) -> ModelResult:
    if data.get("promptFeedback", {}).get("blockReason"):
        raise ContentBlocked
    candidate = data["candidates"][0]
    finish = candidate.get("finishReason")
    if finish in BLOCKED_REASONS:
        raise ContentBlocked
    if finish != "STOP":
        log.warning("Gemini output rejected finish_reason=%s", error_code(finish))
        raise InvalidOutput
    usage = data.get("usageMetadata", {})
    return ModelResult(
        text="".join(part.get("text", "") for part in candidate["content"]["parts"] if not part.get("thought")),
        model=model,
        input_tokens=int(usage.get("promptTokenCount", 0)),
        output_tokens=int(usage.get("candidatesTokenCount", 0)) + int(usage.get("thoughtsTokenCount", 0)),
    )


class GeminiProvider:
    def __init__(self, key: str, model: str, *, transport: httpx.AsyncBaseTransport | None = None):
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError("Invalid GEMINI_API_KEY")
        if not MODEL_NAME.fullmatch(model):
            raise ValueError("Invalid GEMINI_MODEL")
        self.model = model
        self.client = httpx.AsyncClient(
            headers={"x-goog-api-key": key},
            timeout=httpx.Timeout(120, connect=5),
            transport=transport,
        )

    async def generate(self, request: ModelRequest) -> ModelResult:
        try:
            response = await self.client.post(f"{GEMINI_URL}{self.model}:generateContent", json={
                "systemInstruction": {"parts": [{"text": request.system}]},
                "contents": [{"role": "user", "parts": [{"text": request.data}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": request.schema,
                    "maxOutputTokens": request.max_output_tokens,
                },
                "store": False,
            })
        except httpx.TimeoutException:
            raise TimeoutError from None
        except httpx.HTTPError as error:
            log.warning("Gemini connection failed type=%s", type(error).__name__)
            raise ProviderError from None
        if response.status_code != 200:
            log.warning("Gemini request failed status=%d reason=%s", response.status_code, error_reason(response))
            raise ProviderBusy if response.status_code == 429 else ProviderError
        try:
            return read_result(response.json(), self.model)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            log.warning("Gemini response has an unexpected structure")
            raise ProviderError from None

    async def close(self) -> None:
        await self.client.aclose()


def create_provider() -> ModelProvider:
    name = os.getenv("AI_GENERATION_PROVIDER", "").strip().lower()
    if name == "fake":
        return FakeProvider()
    if name == "gemini":
        return GeminiProvider(os.getenv("GEMINI_API_KEY", "").strip(), os.getenv("GEMINI_MODEL", "").strip())
    raise ValueError("Unsupported AI_GENERATION_PROVIDER")
