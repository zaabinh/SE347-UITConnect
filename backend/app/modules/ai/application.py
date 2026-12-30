import logging
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.ai_client import AIContentBlocked, AINotProcessed, AIServiceClient, AIUnavailable, Result
from app.core.config import Settings
from app.core.exceptions import ApplicationError
from app.db.session import release_read_session
from app.modules.ai.limits import LimiterUnavailable, QuotaExceeded, UsageLimiter
from app.modules.ai.schemas import (
    AIDraftRequest, AIDraftResponse, AIModerationFlag, AIModerationSuggestionRequest,
    AIModerationSuggestionResponse, SuggestedTag,
)
from app.modules.posts import application as posts
from app.modules.posts.domain import slugify

logger = logging.getLogger("uvicorn.error")

MAX_TAGS = 100
MAX_TAG_LENGTH = 100
MAX_REVIEW_CHARS = 8000
MAX_REVIEW_TAGS = 20


def unavailable() -> ApplicationError:
    return ApplicationError(503, "AI is temporarily unavailable.", "AI_UNAVAILABLE")


async def generate(
    feature: str, client: AIServiceClient, limiter: UsageLimiter, user_id: str,
    send: Callable[[], Awaitable[Result]],
) -> Result:
    """Charge one use, call the AI Service once and turn its failures into API errors."""
    start = monotonic()
    try:
        # Reserve the slot first: a request that cannot be sent must not cost quota.
        with client.generation.admit():
            charge = await limiter.consume(user_id, feature)
            try:
                result = await send()
            except AINotProcessed:
                await limiter.refund(charge)
                raise
    except QuotaExceeded as error:
        raise ApplicationError(429, "Daily AI quota exceeded.", "AI_QUOTA_EXCEEDED",
                               {"Retry-After": str(error.retry_after)}) from None
    except AIContentBlocked:
        raise ApplicationError(422, "The AI provider declined this content.", "AI_CONTENT_BLOCKED") from None
    except (AIUnavailable, LimiterUnavailable):
        raise unavailable() from None
    logger.info(
        "AI %s completed prompt=%s model=%s input_tokens=%d output_tokens=%d latency_ms=%d",
        feature, result.prompt_version, result.model, result.usage.input_tokens, result.usage.output_tokens,
        1000 * (monotonic() - start),
    )
    return result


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
    payload = {**request.model_dump(), "allowed_tags": list(tags)}
    result = await generate("draft", client, limiter, user_id, lambda: client.draft(payload))
    return AIDraftResponse(
        title=result.title,
        content=result.content,
        suggested_tags=[tags[name] for name in dict.fromkeys(result.tags) if name in tags],
        prompt_version=result.prompt_version,
    )


@dataclass(frozen=True)
class PostText:
    """Everything a review is based on, copied so it can be compared after the AI call."""

    title: str
    content: str
    tags: tuple[str, ...]


def read_pending_post(db: Session, current_user, post_id: int) -> PostText:
    """Copy a pending post, then end the read transaction so no connection waits for the AI call."""
    post = posts.get_post_detail(db, current_user, post_id)
    attributions = posts.get_share_attributions(db, post_id)
    release_read_session(db)
    if post.status != "pending":
        raise ApplicationError(409, "Post has already been moderated.", "POST_ALREADY_MODERATED")
    # Only exact credit lines are dropped, because they name users. A look-alike line was typed by the
    # author, so the AI has to see it.
    content = "\n".join(line for line in post.content.split("\n") if line.strip() not in attributions)
    tags = (tag.strip() for tag in [*post.tags, *post.requested_new_tags])
    return PostText(post.title.strip(), content.strip(), tuple(sorted(tag for tag in tags if tag)))


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


async def suggest_moderation(
    post_id: int, request: AIModerationSuggestionRequest, *, settings: Settings, client: AIServiceClient | None,
    limiter: UsageLimiter | None, db: Session, current_user,
) -> AIModerationSuggestionResponse:
    if not settings.ai_moderation_enabled or client is None or limiter is None:
        raise unavailable()
    user_id = current_user.id
    post = await run_in_threadpool(read_pending_post, db, current_user, post_id)
    content = post.content[:MAX_REVIEW_CHARS]
    tags = [tag[:MAX_TAG_LENGTH] for tag in post.tags[:MAX_REVIEW_TAGS]]
    payload = {"title": post.title, "content": content, "tags": tags, "language": request.language}
    result = await generate("moderation", client, limiter, user_id, lambda: client.moderate(payload))
    # The author may have edited the post, or another admin decided on it, during the call.
    if await run_in_threadpool(read_pending_post, db, current_user, post_id) != post:
        raise ApplicationError(409, "The post changed while the AI was reading it.", "AI_CONTEXT_CHANGED")
    source = normalize("\n".join([post.title, content, *tags]))
    return AIModerationSuggestionResponse(
        summary=result.summary,
        # A quote that is not in the post was invented, so only the explanation is kept.
        flags=[AIModerationFlag(
            category=flag.category,
            quote=flag.quote if flag.quote and normalize(flag.quote) in source else None,
            explanation=flag.explanation,
        ) for flag in result.flags],
        truncated=content != post.content or tags != list(post.tags),
        prompt_version=result.prompt_version,
    )
