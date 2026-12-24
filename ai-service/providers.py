import asyncio
import json
import os
from dataclasses import dataclass
from typing import Protocol


class ProviderError(Exception):
    pass


class ProviderBusy(ProviderError):
    pass


class ContentBlocked(ProviderError):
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
        text = self.text if self.text is not None else self._draft(json.loads(request.data))
        return ModelResult(
            text=text,
            model="fake",
            input_tokens=len((request.system + request.data).split()),
            output_tokens=len(text.split()),
        )

    async def close(self) -> None:
        await asyncio.sleep(0)

    @staticmethod
    def _draft(data: dict) -> str:
        intro = "Sample draft about" if data["language"] == "en" else "Bản nháp mẫu về"
        paragraphs = [f"{intro}: {data['topic']}", *data["key_points"]]
        return json.dumps({
            "title": data["topic"],
            "content": "\n\n".join(paragraphs),
            "tags": data["allowed_tags"][:2],
        }, ensure_ascii=False)


def create_provider() -> ModelProvider:
    name = os.getenv("AI_GENERATION_PROVIDER", "").strip().lower()
    if name == "fake":
        return FakeProvider()
    raise ValueError("Unsupported AI_GENERATION_PROVIDER")
