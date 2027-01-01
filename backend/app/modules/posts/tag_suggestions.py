"""Read-only suggestions. Each worker owns a bounded, independent embedding client."""
import asyncio
import math
import re
import unicodedata
from collections import deque
from time import monotonic

from anyio import from_thread
from sqlalchemy.orm import Session

from app.core.ai_client import AIServiceClient, AIUnavailable, REVISION
from app.db.session import release_read_session
from app.modules.posts.repository import TagCandidate, suggestion_catalog
from app.modules.posts.tag_schemas import TagSuggestionRequest
from app.modules.users.models import User


# Expand compact catalog labels only for inference. Names and slugs always come from SQL.
_LABELS = {
    "cp": "competitive programming, lập trình thi đấu",
    "algorithm": "algorithms, thuật toán, giải thuật",
    "machinelearning": "machine learning, học máy",
    "doan": "đồ án sinh viên, project",
    "tailieu": "tài liệu học tập, study materials",
    "reviewmonhoc": "đánh giá môn học, course review",
    "intern": "internship, thực tập",
    "frontend": "frontend, giao diện web",
    "backend": "backend, lập trình máy chủ",
    "sqlserver": "Microsoft SQL Server",
    "nextjs": "Next.js",
    "docker": "Docker, container, đóng gói ứng dụng",
    "hackathon": "hackathon, cuộc thi phát triển sản phẩm",
    "yolov8": "YOLOv8 object detection",
}


# Apply the cutoff to .50 * title + .35 * body before interest/popularity bonuses.
MIN_SEMANTIC_SCORE = 0.32


def words(value: str) -> str:
    text = unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " " + " ".join(re.findall(r"[^\W_]+(?:\.[^\W_]+)*[+#]*", text)) + " "


def draft_parts(value: str) -> list[str]:
    # Sample the beginning and end for long bodies. Leave room for three title chunks.
    text = " ".join(value.split())
    chunks = [text[i:i+96].strip() for i in range(0, len(text), 96)]
    return chunks if len(chunks) <= 5 else chunks[:3] + chunks[-2:]


class TagEmbeddings:
    """Never queue behind another draft. Keep at least part of the shared quota free."""

    def __init__(self, client: AIServiceClient):
        self.client = client
        self.cache: dict[tuple[str, int, str, str], list[float]] = {}
        self.calls: deque[float] = deque()
        self.busy = False

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        now = monotonic()
        while self.calls and self.calls[0] <= now - 60:
            self.calls.popleft()
        if len(self.calls) >= 30:
            raise AIUnavailable
        self.calls.append(now)
        return await self.client.embed(texts)

    async def _refresh(self, catalog: list[TagCandidate]) -> None:
        keys = [(REVISION, tag.id, tag.name, tag.slug) for tag in
                sorted(catalog, key=lambda tag: (-tag.popularity, tag.id))[:256] if tag.name.strip()]
        self.cache = {key: self.cache[key] for key in keys if key in self.cache}
        # At most four catalog batches per request. Resume after partial warmup.
        missing = [key for key in keys if key not in self.cache][:32]
        for start in range(0, len(missing), 8):
            batch = missing[start:start+8]
            vectors = await self._embed([_LABELS.get(key[2].casefold(), key[2]) for key in batch])
            self.cache.update(zip(batch, vectors, strict=True))

    async def scores(self, catalog: list[TagCandidate], title: str, content: str) -> dict[int, float] | None:
        """None requests fallback. An empty mapping is a valid result without matches."""
        if self.busy:
            return None
        self.busy = True
        try:
            async with asyncio.timeout(.55):
                await self._refresh(catalog)
                headline = draft_parts(title)
                vectors = await self._embed(headline + draft_parts(content))
                split = len(headline)

                def best(vector, parts):
                    return max((math.sumprod(vector, part) for part in parts), default=0.0)

                return {key[1]: .50 * best(vector, vectors[:split]) + .35 * best(vector, vectors[split:])
                        for key, vector in self.cache.items()}
        except (AIUnavailable, TimeoutError):
            return None
        finally:
            self.busy = False


def rank(catalog: list[TagCandidate], draft: TagSuggestionRequest, interests: str,
         scores: dict[int, float] | None, *, cutoff: float = MIN_SEMANTIC_SCORE) -> list[dict]:
    headline, body = words(draft.title), words(draft.content)
    selected = {value.strip().casefold() for value in draft.selected_tags}
    preferred = {value.strip().casefold() for value in interests.split(",")}
    candidates = []
    for tag in catalog:
        name = tag.name.strip().casefold()
        slug = tag.slug.casefold()
        if not name or selected.intersection((name, slug)):
            continue
        phrase = words(name)
        keyword = (4 * (phrase in headline) + 2 * (phrase in body)) if phrase.strip() else 0
        semantic = scores.get(tag.id, 0.0) if scores is not None else 0.0
        if scores is not None and not keyword and semantic < cutoff:
            continue
        interest = name in preferred
        score = keyword + max(semantic, 0) + .015 * interest + .01 * tag.popularity / (tag.popularity + 1)
        reason = ("keyword_match" if keyword else "semantic_match" if scores is not None
                  else "interest_match" if interest else "popular")
        candidates.append((-score, name, tag.id, tag, reason))
    result = []
    for _, name, _, tag, reason in sorted(candidates):
        if selected.intersection((name, tag.slug.casefold())):
            continue
        selected.update((name, tag.slug.casefold()))
        result.append(dict(id=tag.id, name=tag.name, slug=tag.slug, reason=reason))
        if len(result) == draft.limit:
            break
    return result


def suggest_tags(db: Session, user: User, draft: TagSuggestionRequest,
                 embeddings: TagEmbeddings | None) -> dict:
    if not (draft.title.strip() or draft.content.strip()):
        return {"items": []}
    interests = user.interest_tags or ""
    catalog = suggestion_catalog(db)
    scores = None
    if embeddings and catalog:
        release_read_session(db)
        scores = from_thread.run(embeddings.scores, catalog, draft.title, draft.content)
        # Ignore deleted/renamed tags even if an admin edited the catalog during inference.
        previous = {tag.id: (tag.name, tag.slug) for tag in catalog}
        catalog = suggestion_catalog(db)
        if scores is not None:
            scores = {tag.id: scores[tag.id] for tag in catalog if tag.id in scores
                      and previous.get(tag.id) == (tag.name, tag.slug)}
    return {"items": rank(catalog, draft, interests, scores)}
