"""Read use cases and response assembly for feed endpoints."""

import logging
from hashlib import sha256
from anyio import from_thread
from datetime import datetime
from types import SimpleNamespace
from sqlalchemy import Select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.datastructures import State
from app.core.ai_client import AIServiceClient, AIUnavailable, REVISION
from app.core.cache import cached_json
from app.core.config import Settings
from app.db.session import release_read_session
from app.modules.feed import domain, repository, search as retrieval
from app.modules.feed.snapshots import FeedOrders, Snapshot
from app.modules.users.models import User
from app.modules.feed.schemas import (
    TrendingPostResponse, SimilarPostResponse, CollaborativePostResponse,
    ProfileBasedPostResponse, UserProfileSummary, ProfileAnalysisResponse,
)
from app.modules.posts.domain import slugify
from app.modules.posts.service import serialize_post, Pagination
from app.modules.feed.repository import (
    get_trending_tags, get_similar_posts,
    get_collaborative_recommendations, get_profile_based_recommendations, get_user_profile_summary,
)


logger = logging.getLogger(__name__)


def _personalized(db: Session, viewer: User, query: Select, ids: list[int], hybrid: bool) -> list[int]:
    posts = repository.load_posts(db, query, ids, hydrate=False)
    interests = domain._parse_interest_tags(viewer.interest_tags)
    baseline = domain.baseline_scores(posts, repository.engagement(db, ids), interests,
                                      repository.followed_authors(db, viewer.id))
    if hybrid:
        history, votes = repository.hybrid_history(db, viewer, ids)
        profile = {"interest_tags": interests,
                   "keywords": domain.profile_keywords(viewer.major, viewer.career_goal, viewer.bio)}
        try:
            scores = domain.hybrid_scores(posts, baseline, history, votes, profile)
            if scores:
                return domain.rank_mmr(posts, scores)
        except (ArithmeticError, ValueError, TypeError, KeyError):
            logger.warning("Hybrid scoring failed, using baseline order")
    return sorted(baseline, key=lambda pid: (baseline[pid], pid), reverse=True)


def _rank(db: Session, viewer: User, query: Select, mode: str, sort: str, hybrid: bool) -> list[int]:
    if sort == "trending":
        ids = repository.ordered_ids(db, query, sort, domain.TRENDING_LIMIT)
        now = repository.database_time(db)
        scores = {pid: stats.trending(created, now)
                  for pid, (created, stats) in repository.ranking_inputs(db, ids).items()}
        return sorted(scores, key=lambda pid: (scores[pid], pid), reverse=True)
    if mode == "for-you" and sort == "latest":
        ids = repository.ordered_ids(db, query, sort, domain.FOR_YOU_LIMIT)
        return _personalized(db, viewer, query, ids, hybrid) if ids else []
    return repository.ordered_ids(db, query, sort, None)


def _page_items(db: Session, viewer: str, query: Select, ids: list[int], sort: str) -> list[dict]:
    if not ids:
        return []
    counts = repository.engagement(db, ids)
    liked, saved = repository.interaction_ids(db, viewer, ids)
    now = repository.database_time(db) if sort == "trending" else None
    items = []
    # Reapply all visibility and membership predicates as the final read.
    for post in repository.load_posts(db, query, ids, hydrate=True):
        stats = counts[post.id]
        score = (stats.trending(post.created_at, now) if now else
                 4 * stats.likes_count + 3 * stats.comments_count + stats.views_count)
        row = SimpleNamespace(**vars(stats), is_liked=post.id in liked,
                              is_bookmarked=post.id in saved, trending_score=score)
        items.append(serialize_post(post, row, viewer))
    return items


def _search_snapshot(db: Session, query: Select, text: str, settings: Settings,
                     client: AIServiceClient | None) -> Snapshot:
    docs = repository.search_pool(db, query, text, settings.semantic_recent_limit,
                                  settings.semantic_lexical_limit)
    lexical = retrieval.lexical_rank(text, docs)
    ranking = lexical
    vectors = {}
    if client and docs and not (db.new or db.dirty or db.deleted or db.info.get("unit_of_work")):
        try:
            vectors = repository.indexed_vectors(db, docs, REVISION)
        except SQLAlchemyError:
            release_read_session(db)
            logger.warning("Search index unavailable, using lexical results")
    if vectors:
        # The auth read and candidate reads share this read-only request session.
        # Retain only immutable document values and packed vectors across remote I/O.
        release_read_session(db)
        try:
            vector, = from_thread.run(client.embed, [text])
            scores = {pid: score for pid, blob in vectors.items()
                      if (score := retrieval.similarity(vector, blob)) is not None}
            scores = retrieval.concept_scores(text, docs, scores)
            ranking = retrieval.fuse(lexical, scores, settings.semantic_threshold, settings.semantic_rrf_k)
        except AIUnavailable:
            logger.info("Semantic search unavailable, using lexical results")
    ids = tuple(ranking[:settings.semantic_result_limit])
    selected = set(ids)
    return Snapshot(ids, {doc.id: doc.digest for doc in docs if doc.id in selected})


def _search_feed(db: Session, viewer: str, text: str, tag: str, page: int, page_size: int,
                 orders: FeedOrders | None, settings: Settings, client: AIServiceClient | None) -> dict:
    query = repository.feed_ids(db, viewer, "", tag, "for-you")
    key = (viewer, sha256(text.encode()).hexdigest(), tag, "semantic", REVISION, bool(client))
    snapshot = orders.lookup(key) if orders and page > 1 else None
    if snapshot is None:
        snapshot = _search_snapshot(db, query, text, settings, client)
        if orders:
            orders.put(key, snapshot.ids, snapshot.versions)
    start = (page - 1) * page_size
    ids = list(snapshot.ids[start:start + page_size])
    rows = _page_items(db, viewer, query, ids, "latest")
    versions = snapshot.versions or {}
    items = [row for row in rows if versions.get(row["id"]) ==
             retrieval.Document(row["id"], row["title"], row["content"]).digest]
    total = len(snapshot.ids)
    return {"items": items, "meta": {"page": page, "page_size": page_size, "total": total,
                                     "total_pages": (total + page_size - 1) // page_size}}


def get_posts_feed(db: Session, current_user: User, page: int = 1, page_size: int = 10,
                   search: str | None = None, tag: str | None = None,
                   mode: str = "for-you", sort: str = "latest", *, hybrid: bool = False,
                   orders: FeedOrders | None = None, settings: Settings | None = None,
                   client: AIServiceClient | None = None, cache: State | None = None) -> dict:
    viewer = current_user.id
    search, tag = (search or "").strip(), (tag or "").strip()
    if (settings and settings.semantic_search_enabled and mode == "for-you"
            and sort == "latest" and search and len(search) <= 1024):
        return _search_feed(db, viewer, search, tag, page, page_size, orders, settings,
                            client if settings.ai_service_enabled else None)
    if mode == "trending":
        sort = "trending"
    query = repository.feed_ids(db, viewer, search, tag, mode)
    key = (viewer, search, tag, mode, sort, hybrid)
    order = orders.get(key) if orders and page > 1 else None
    if order is None:
        def rank():
            return _rank(db, current_user, query, mode, sort, hybrid)

        # Without search text or "following", every viewer gets the same trending order.
        shared = sort == "trending" and not search and mode != "following"
        order = tuple(cached_json(cache, "trending-feed", (slugify(tag) if tag else "",), rank) if shared else rank())
        if orders:
            orders.put(key, order)
    start = (page - 1) * page_size
    items = _page_items(db, viewer, query, list(order[start:start + page_size]), sort)
    return {"items": items, "meta": {
        "page": page, "page_size": page_size, "total": len(order),
        "total_pages": (len(order) + page_size - 1) // page_size,
    }}


def get_trending_posts(db: Session, current_user_id: str | None, page: int = 1, page_size: int = 10,
                       hours: int = 24, tag_filter: str | None = None, user_personalize: bool = True,
                       *, orders: FeedOrders | None = None,
                       cache: State | None = None) -> tuple[list[dict], Pagination]:
    """Preserve the legacy service result and the hours-based suggestions formula."""
    page, page_size = max(1, page), max(1, min(50, page_size))
    viewer, tag = current_user_id or "", tag_filter
    key = (viewer, str(hours), tag or "", "suggestions", "trending", False)
    order = orders.get(key) if orders and page > 1 else None
    now = repository.database_time(db)
    query = repository.trending_ids(now, hours, tag)
    if order is None:
        def rank():
            scores = {pid: domain.calculate_trending_score(**vars(stats), created_at=created, now=now)
                      for pid, (created, stats) in repository.ranking_inputs(db, query).items()}
            return sorted(scores, key=lambda pid: (scores[pid], pid), reverse=True)

        order = tuple(cached_json(cache, "trending-posts", (hours, tag or ""), rank))
        if orders:
            orders.put(key, order)

    start = (page - 1) * page_size
    ids = list(order[start:start + page_size])
    ranks = {pid: start + idx for idx, pid in enumerate(ids, 1)}
    pagination = Pagination(page=page, page_size=page_size, total=len(order))
    if not ids:
        return [], pagination
    counts = repository.engagement(db, ids)
    liked, saved = repository.interaction_ids(db, viewer, ids) if viewer else (set(), set())
    results = []
    for post in repository.load_posts(db, query, ids, hydrate=True):
        stats = counts[post.id]
        results.append({
            "post": post, "rank": ranks[post.id],
            "likes": stats.likes_count, "comments": stats.comments_count,
            "views": stats.views_count, "shares": stats.shares_count,
            "score": domain.calculate_trending_score(**vars(stats), created_at=post.created_at, now=now),
            "reason": domain.get_trending_reason(**vars(stats)),
            "is_liked": post.id in liked, "is_bookmarked": post.id in saved,
        })
    return results, pagination


def get_trending_suggestions(db: Session, current_user: User, page: int = 1, page_size: int = 10,
                             hours: int = 24, tag: str | None = None, *,
                             orders: FeedOrders | None = None, cache: State | None = None) -> dict:
    rows, pagination = get_trending_posts(db, current_user.id, page, page_size, hours, tag,
                                          orders=orders, cache=cache)
    items = []
    for row in rows:
        stats = SimpleNamespace(
            likes_count=row["likes"], comments_count=row["comments"], views_count=row["views"],
            shares_count=row["shares"], trending_score=row["score"], is_liked=row["is_liked"],
            is_bookmarked=row["is_bookmarked"],
        )
        items.append(TrendingPostResponse(
            post=serialize_post(row["post"], stats, current_user.id), trend_rank=row["rank"],
            hot_score=row["score"], trending_reason=row["reason"],
        ))
    return {"items": items, "meta": {**vars(pagination), "total_pages": pagination.total_pages}}


def get_trending_tags_endpoint(db, current_user, limit=10, hours=24, *, cache: State | None = None):
    """
    Lấy danh sách tag đang xu hướng.

    - **limit**: Số tag trả về (mặc định 10, tối đa 50)
    - **hours**: Xem xét bài viết trong bao nhiêu giờ qua (mặc định 24)

    Ví dụ:
    - GET /posts/trending/tags → Top 10 trending tags
    - GET /posts/trending/tags?limit=20&hours=7 → Top 20 tags trong 7 ngày
    """
    _ = current_user  # Đảm bảo user đã xác thực

    def load():
        # Cached together, so updated_at says when the tags were counted.
        return {"items": get_trending_tags(db, limit=limit, hours=hours),
                "updated_at": datetime.utcnow().isoformat()}

    result = cached_json(cache, "trending-tags", (limit, hours), load)
    return {"items": result["items"], "updated_at": datetime.fromisoformat(result["updated_at"])}



def get_similar_posts_endpoint(db, current_user, post_id, limit=5, min_similarity=0.1):
    """
    Lấy danh sách bài viết tương tự dựa trên nội dung (Content-Based Filtering).

    Thuật toán:
    - So sánh tiêu đề, nội dung, và tags
    - Sử dụng TF (Term Frequency) và Cosine Similarity
    - Weighted: title(20%) + content(40%) + tags(40%)

    Parameters:
    - **post_id**: ID bài viết tham chiếu (bắt buộc)
    - **limit**: Số bài tương tự trả về (mặc định 5, tối đa 20)
    - **min_similarity**: Điểm tương đồng tối thiểu (mặc định 0.1, từ 0 tới 1)

    Ví dụ:
    - GET /posts/1/similar → 5 bài tương tự bài #1
    - GET /posts/1/similar?limit=10&min_similarity=0.2 → 10 bài có tương đồng ≥ 0.2
    """
    similar_posts_data = get_similar_posts(
        db=db,
        post_id=post_id,
        current_user_id=current_user.id,
        limit=limit,
        min_similarity=min_similarity
    )

    items = []
    for item in similar_posts_data:
        post = item["post"]
        post_response = serialize_post(post, item["stats"], current_user.id)

        similar_response = SimilarPostResponse(
            post=post_response,
            similarity_score=round(item["similarity"], 3),
            similarity_reason=item["reason"]
        )
        items.append(similar_response)

    return {
        "items": items,
        "meta": {
            "page": 1,
            "page_size": len(items),
            "total": len(items),
            "total_pages": 1 if items else 0,
        },
    }



def get_collaborative_recommendations_endpoint(db, current_user, page=1, page_size=10, min_similarity=0.2, days_back=30):
    """
    Lấy gợi ý bài viết dựa trên Collaborative Filtering (User-Based).

    Thuật toán:
    1. Tìm những user có sở thích giống bạn dựa trên:
       - Interest tags (30%)
       - Bài viết yêu thích (35%)
       - Những user đang theo dõi (25%)
       - Bài viết đã comment (10%)

    2. Lấy những bài mà những user này yêu thích
    3. Gợi ý những bài bạn chưa thích/xem

    Parameters:
    - **page**: Trang hiện tại (mặc định 1)
    - **page_size**: Bài mỗi trang (mặc định 10, tối đa 50)
    - **min_similarity**: Điểm tương đồng tối thiểu (mặc định 0.2, từ 0 tới 1)
    - **days_back**: Xem xét bài viết trong bao nhiêu ngày (mặc định 30, tối đa 365)

    Ví dụ:
    - GET /posts/recommendations/collaborative → Top 10 gợi ý
    - GET /posts/recommendations/collaborative?page_size=20&days_back=7 → 20 bài trong 7 ngày
    - GET /posts/recommendations/collaborative?min_similarity=0.3 → Chỉ những user rất tương tự
    """
    collab_posts, pagination = get_collaborative_recommendations(
        db=db,
        user_id=current_user.id,
        page=page,
        page_size=page_size,
        min_similarity=min_similarity,
        days_back=days_back
    )

    items = []
    for item in collab_posts:
        post = item["post"]
        post_response = serialize_post(post, item["stats"], current_user.id)

        collab_response = CollaborativePostResponse(
            post=post_response,
            cf_score=round(item["cf_score"], 3),
            cf_reason=item["reason"],
            similar_user_count=0  # TODO: Thêm vào service
        )
        items.append(collab_response)

    return {
        "items": items,
        "meta": {
            "page": pagination.page,
            "page_size": pagination.page_size,
            "total": pagination.total,
            "total_pages": pagination.total_pages,
        },
    }



def get_profile_recommendations_endpoint(db, current_user, page=1, page_size=10, min_score=0.1, days_back=30):
    """
    Lấy gợi ý bài viết dựa trên thông tin Profile của user.

    Phân tích dựa trên:
    1. Interest tags (30%)
    2. Keywords từ major, career goal, bio (40%)
    3. Hành vi (like/comment history) (30%)

    Parameters:
    - **page**: Trang hiện tại (mặc định 1)
    - **page_size**: Bài mỗi trang (mặc định 10, tối đa 50)
    - **min_score**: Điểm liên quan tối thiểu (mặc định 0.1, từ 0 tới 1)
    - **days_back**: Bài viết trong bao nhiêu ngày (mặc định 30, tối đa 365)

    Ví dụ:
    - GET /posts/recommendations/profile → Gợi ý mặc định
    - GET /posts/recommendations/profile?page_size=20 → 20 bài
    - GET /posts/recommendations/profile?min_score=0.3&days_back=7 → Chỉ bài liên quan cao trong 7 ngày
    """
    profile_posts, pagination = get_profile_based_recommendations(
        db=db,
        user_id=current_user.id,
        page=page,
        page_size=page_size,
        min_score=min_score,
        days_back=days_back
    )

    items = []
    for item in profile_posts:
        post = item["post"]
        post_response = serialize_post(post, item["stats"], current_user.id)

        profile_response = ProfileBasedPostResponse(
            post=post_response,
            profile_score=round(item["profile_score"], 3),
            recommendation_reason=item["reason"]
        )
        items.append(profile_response)

    return {
        "items": items,
        "meta": {
            "page": pagination.page,
            "page_size": pagination.page_size,
            "total": pagination.total,
            "total_pages": pagination.total_pages,
        },
    }



def get_profile_summary_endpoint(db, current_user):
    """
    Lấy tóm tắt profile của user hiện tại.

    Trả về:
    - Interest tags
    - Major (chuyên ngành)
    - Academic year (năm học)
    - Career goal (mục tiêu sự nghiệp)
    - Profile strength (độ đầy đủ: 0-1)
    - Recommendations count (số bài có thể gợi ý)

    Ví dụ:
    - GET /posts/profile/summary → Tóm tắt profile
    """
    profile_summary = get_user_profile_summary(db, current_user.id)

    if not profile_summary:
        profile_summary = {
            "interest_tags": [],
            "major": "",
            "academic_year": "",
            "career_goal": "",
            "profile_strength": 0.0,
            "recommendations_count": 0,
            "profile_completeness": {}
        }

    return profile_summary



def get_profile_analysis_endpoint(db, current_user):
    """
    Phân tích chi tiết profile của user và đưa ra message gợi ý.

    Phân tích bao gồm:
    - Độ đầy đủ thông tin profile
    - Các lĩnh vực quan tâm
    - Mục tiêu sự nghiệp
    - Khuyến nghị về cải thiện profile

    Ví dụ:
    - GET /posts/profile/analysis → Phân tích profile
    """
    profile_summary = get_user_profile_summary(db, current_user.id)

    if not profile_summary:
        profile_summary = {
            "interest_tags": [],
            "major": "",
            "academic_year": "",
            "career_goal": "",
            "profile_strength": 0.0,
            "recommendations_count": 0,
            "profile_completeness": {}
        }

    # Tạo message khuyến nghị
    completeness = profile_summary.get("profile_completeness", {})
    missing_fields = []

    if not completeness.get("has_interest_tags"):
        missing_fields.append("sở thích")
    if not completeness.get("has_major"):
        missing_fields.append("chuyên ngành")
    if not completeness.get("has_career_goal"):
        missing_fields.append("mục tiêu sự nghiệp")

    if missing_fields:
        recommendation_message = f"Hoàn thành profile bằng cách cập nhật: {', '.join(missing_fields)} để nhận được gợi ý chính xác hơn."
    else:
        recommendation_message = "Profile của bạn đầy đủ! Chúng tôi sẽ gợi ý những bài viết phù hợp nhất."

    return ProfileAnalysisResponse(
        user_id=current_user.id,
        profile_summary=UserProfileSummary(**profile_summary),
        recommendation_message=recommendation_message
    )



