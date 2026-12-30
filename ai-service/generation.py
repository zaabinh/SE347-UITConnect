import logging
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from providers import ContentBlocked, InvalidOutput, ModelRequest, ProviderBusy
from runtime import read_json

log = logging.getLogger("uvicorn.error")
router = APIRouter()

BODY_BYTES = 64 * 1024
MAX_TAGS = 5
MAX_REVIEW_CHARS = 8000


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DraftRequest(StrictModel):
    topic: str = Field(min_length=5, max_length=200)
    key_points: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=8)
    tone: Literal["neutral", "friendly", "academic"] = "neutral"
    language: Literal["vi", "en"] = "vi"
    allowed_tags: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=100)


class DraftOutput(StrictModel):
    title: str = Field(min_length=5, max_length=255)
    content: str = Field(min_length=1, max_length=3000)
    tags: list[str]


class Usage(BaseModel):
    input_tokens: int
    output_tokens: int


class DraftResponse(BaseModel):
    title: str
    content: str
    tags: list[str]
    prompt_version: str
    model: str
    usage: Usage


class ModerationRequest(StrictModel):
    title: str = Field(min_length=1, max_length=255)
    content: str = Field(default="", max_length=MAX_REVIEW_CHARS)
    tags: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=20)
    language: Literal["vi", "en"] = "vi"


# Gemini may ignore length limits, so these leave room above the lengths the prompt asks for.
class Flag(StrictModel):
    category: Literal["spam", "harassment", "hate_speech", "violence", "misinformation", "other"]
    quote: str = Field(max_length=500)
    explanation: str = Field(min_length=1, max_length=500)


class ModerationOutput(StrictModel):
    summary: str = Field(min_length=1, max_length=1000)
    flags: list[Flag] = Field(max_length=10)


class ModerationResponse(ModerationOutput):
    prompt_version: str
    model: str
    usage: Usage


@dataclass(frozen=True)
class UseCase:
    name: str
    version: str
    prompt: str
    payload: type[StrictModel]
    output: type[StrictModel]


def use_case(name: str, version: str, payload: type[StrictModel], output: type[StrictModel]) -> UseCase:
    prompt = (Path(__file__).parent / "prompts" / f"{version}.md").read_text(encoding="utf-8")
    return UseCase(name, version, prompt, payload, output)


DRAFT = use_case("Draft", "draft.v1", DraftRequest, DraftOutput)
MODERATION = use_case("Moderation", "moderation.v1", ModerationRequest, ModerationOutput)


def select_tags(tags: list[str], allowed: list[str]) -> list[str]:
    catalog = {tag.casefold(): tag for tag in allowed}
    chosen = dict.fromkeys(catalog[tag.casefold()] for tag in tags if tag.casefold() in catalog)
    return list(chosen)[:MAX_TAGS]


async def run(request: Request, case: UseCase):
    """Return the validated payload and output, plus the metadata fields every response carries."""
    runtime = request.app.state.runtime
    async with runtime.generation.admit(request):
        body = await read_json(request, BODY_BYTES)
        try:
            payload = case.payload.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "invalid_request") from None
        start = monotonic()
        result = await runtime.provider.generate(ModelRequest(
            system=case.prompt,
            data=payload.model_dump_json(),
            schema=case.output.model_json_schema(),
            max_output_tokens=runtime.max_output_tokens,
        ))
        try:
            output = case.output.model_validate_json(result.text)
        except ValidationError:
            raise HTTPException(502, "invalid_output") from None
        log.info(
            "%s completed prompt=%s model=%s input_tokens=%d output_tokens=%d latency_ms=%d",
            case.name, case.version, result.model, result.input_tokens, result.output_tokens,
            1000 * (monotonic() - start),
        )
        usage = Usage(input_tokens=result.input_tokens, output_tokens=result.output_tokens)
        return payload, output, {"prompt_version": case.version, "model": result.model, "usage": usage}


async def generate(request: Request, case: UseCase):
    try:
        return await run(request, case)
    except HTTPException as error:
        if error.status_code >= 500:
            log.warning("%s failed reason=%s", case.name, error.detail)
        raise
    except ContentBlocked:
        log.warning("%s failed reason=content_blocked", case.name)
        raise HTTPException(422, "content_blocked") from None
    except ProviderBusy:
        log.warning("%s failed reason=provider_busy", case.name)
        raise HTTPException(429, "busy") from None
    except InvalidOutput:
        log.warning("%s failed reason=invalid_output", case.name)
        raise HTTPException(502, "invalid_output") from None
    except Exception:
        log.error("%s failed reason=provider_error", case.name)
        raise HTTPException(502, "provider_error") from None


ERRORS = {
    401: {"description": "Missing or invalid service token"},
    413: {"description": "Request body exceeds 64 KiB"},
    415: {"description": "Expected application/json"},
    422: {"description": "Invalid request or content blocked by the provider"},
    429: {"description": "Concurrency, rate limit or provider quota reached"},
    502: {"description": "Provider failed or returned invalid output"},
    503: {"description": "Generation is disabled or not ready"},
    504: {"description": "Generation deadline exceeded"},
}


@router.post("/internal/v1/draft", responses=ERRORS)
async def draft(request: Request) -> DraftResponse:
    payload, output, metadata = await generate(request, DRAFT)
    return DraftResponse(title=output.title, content=output.content,
                         tags=select_tags(output.tags, payload.allowed_tags), **metadata)


@router.post("/internal/v1/moderation", responses=ERRORS)
async def moderation(request: Request) -> ModerationResponse:
    _, output, metadata = await generate(request, MODERATION)
    return ModerationResponse(summary=output.summary, flags=output.flags, **metadata)
