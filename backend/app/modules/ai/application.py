import logging
from time import monotonic

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.ai_client import AIContentBlocked, AINotProcessed, AIServiceClient, AIUnavailable
from app.core.config import Settings
from app.core.exceptions import ApplicationError
from app.db.session import release_read_session
from app.modules.ai.limits import LimiterUnavailable, QuotaExceeded, UsageLimiter
from app.modules.ai.schemas import AIDraftRequest, AIDraftResponse, SuggestedTag
from app.modules.posts import application as posts
from app.modules.posts.domain import slugify

logger = logging.getLogger("uvicorn.error")

MAX_TAGS = 100
MAX_TAG_LENGTH = 100


def unavailable() -> ApplicationError:
    return ApplicationError(503, "AI is temporarily unavailable.", "AI_UNAVAILABLE")


def read_tags(db: Session, current_user) -> list[SuggestedTag]:
    """Copy the catalog, then end the read transaction so no connection waits for the AI call."""
    tags = [SuggestedTag(id=tag.id, name=tag.name, slug=tag.slug) for tag in posts.get_tags(db, current_user)]
    release_read_session(db)
    return tags


def choose_tags(tags: list[SuggestedTag], request: AIDraftRequest) -> dict[str, SuggestedTag]:
    """Send at most 100 tags; those named in the request come first when the catalog is larger."""
    text = f"-{slugify(' '.join([request.topic, *request.key_points]))}-"
    usable = [tag for tag in tags if 0 < len(tag.name.strip()) <= MAX_TAG_LENGTH]
    usable.sort(key=lambda tag: f"-{tag.slug}-" not in text)
    return {tag.name.strip(): tag for tag in usable[:MAX_TAGS]}


async def generate_draft(
    request: AIDraftRequest, *, settings: Settings, client: AIServiceClient | None,
    limiter: UsageLimiter | None, db: Session, current_user,
) -> AIDraftResponse:
    if not settings.ai_draft_enabled or client is None or limiter is None:
        raise unavailable()
    user_id = current_user.id
    tags = choose_tags(await run_in_threadpool(read_tags, db, current_user), request)
    start = monotonic()
    try:
        # Reserve the slot first: a request that cannot be sent must not cost quota.
        with client.generation.admit():
            charge = await limiter.consume(user_id, "draft")
            try:
                result = await client.draft({**request.model_dump(), "allowed_tags": list(tags)})
            except AINotProcessed:
                await limiter.refund(charge)
                raise
    except QuotaExceeded as error:
        raise ApplicationError(429, "Daily AI draft quota exceeded.", "AI_QUOTA_EXCEEDED",
                               {"Retry-After": str(error.retry_after)}) from None
    except AIContentBlocked:
        raise ApplicationError(422, "The AI provider declined this content.", "AI_CONTENT_BLOCKED") from None
    except (AIUnavailable, LimiterUnavailable):
        raise unavailable() from None
    logger.info(
        "AI draft completed prompt=%s model=%s input_tokens=%d output_tokens=%d latency_ms=%d",
        result.prompt_version, result.model, result.usage.input_tokens, result.usage.output_tokens,
        1000 * (monotonic() - start),
    )
    return AIDraftResponse(
        title=result.title,
        content=result.content,
        suggested_tags=[tags[name] for name in dict.fromkeys(result.tags) if name in tags],
        prompt_version=result.prompt_version,
    )
