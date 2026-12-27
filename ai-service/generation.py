import logging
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
DRAFT_VERSION = "draft.v1"
DRAFT_PROMPT = (Path(__file__).parent / "prompts" / f"{DRAFT_VERSION}.md").read_text(encoding="utf-8")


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


def select_tags(tags: list[str], allowed: list[str]) -> list[str]:
    catalog = {tag.casefold(): tag for tag in allowed}
    chosen = dict.fromkeys(catalog[tag.casefold()] for tag in tags if tag.casefold() in catalog)
    return list(chosen)[:MAX_TAGS]


async def generate_draft(request: Request) -> DraftResponse:
    runtime = request.app.state.runtime
    async with runtime.generation.admit(request):
        body = await read_json(request, BODY_BYTES)
        try:
            payload = DraftRequest.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "invalid_request") from None
        start = monotonic()
        result = await runtime.provider.generate(ModelRequest(
            system=DRAFT_PROMPT,
            data=payload.model_dump_json(),
            schema=DraftOutput.model_json_schema(),
            max_output_tokens=runtime.max_output_tokens,
        ))
        try:
            output = DraftOutput.model_validate_json(result.text)
        except ValidationError:
            raise HTTPException(502, "invalid_output") from None
        log.info(
            "Draft completed prompt=%s model=%s input_tokens=%d output_tokens=%d latency_ms=%d",
            DRAFT_VERSION, result.model, result.input_tokens, result.output_tokens,
            1000 * (monotonic() - start),
        )
        return DraftResponse(
            title=output.title,
            content=output.content,
            tags=select_tags(output.tags, payload.allowed_tags),
            prompt_version=DRAFT_VERSION,
            model=result.model,
            usage=Usage(input_tokens=result.input_tokens, output_tokens=result.output_tokens),
        )


@router.post(
    "/internal/v1/draft",
    responses={
        401: {"description": "Missing or invalid service token"},
        413: {"description": "Request body exceeds 64 KiB"},
        415: {"description": "Expected application/json"},
        422: {"description": "Invalid request or content blocked by the provider"},
        429: {"description": "Concurrency, rate limit or provider quota reached"},
        502: {"description": "Provider failed or returned invalid output"},
        503: {"description": "Generation is disabled or not ready"},
        504: {"description": "Generation deadline exceeded"},
    },
)
async def draft(request: Request) -> DraftResponse:
    try:
        return await generate_draft(request)
    except HTTPException as error:
        if error.status_code >= 500:
            log.warning("Draft failed reason=%s", error.detail)
        raise
    except ContentBlocked:
        log.warning("Draft failed reason=content_blocked")
        raise HTTPException(422, "content_blocked") from None
    except ProviderBusy:
        log.warning("Draft failed reason=provider_busy")
        raise HTTPException(429, "busy") from None
    except InvalidOutput:
        log.warning("Draft failed reason=invalid_output")
        raise HTTPException(502, "invalid_output") from None
    except Exception:
        log.error("Draft failed reason=provider_error")
        raise HTTPException(502, "provider_error") from None
