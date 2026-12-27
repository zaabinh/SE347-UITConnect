"""Compatibility API for feed queries and post response serialization."""

import json
from app.core.realtime import MODERATION_TOPIC, access_changed, post_topic, realtime_active, signal
from app.modules.posts.models import Post
from app.modules.posts.domain import normalize_tags, slugify
from app.modules.posts.repository import (
    PostRepository, Pagination, build_post_query, paginate_query, split_known_and_new_tags, sync_post_tags,
)


def signal_engagement(db, post_id: int) -> None:
    """Counters only; the caller holds the post lock and owns the transaction."""
    if not realtime_active():
        return
    repo = PostRepository(db)
    repo.flush()
    row = repo.engagement(post_id)
    signal(db, 'post.engagement', {
        'post_id': post_id, 'likes_count': row.likes_count,
        'comments_count': row.comments_count, 'shares_count': row.shares_count,
    }, topic=post_topic(post_id))


def signal_post_status(db, post_id: int) -> None:
    """Re-check every subscriber and refresh moderation queues after a status change."""
    access_changed(db, 'post', post_id)
    signal(db, 'post.updated', {'post_id': post_id}, topic=post_topic(post_id))
    signal(db, 'moderation.queue_changed', {'kind': 'post', 'id': post_id}, topic=MODERATION_TOPIC)


def serialize_post(post: Post, stats_row, current_user_id: str | None) -> dict:
    cover_image = post.display_cover_image
    if isinstance(cover_image, str):
        normalized_cover = cover_image.strip().lower()
        if not normalized_cover or normalized_cover.endswith("/images/uit.png"):
            cover_image = None

    requested_new_tags: list[str] = []
    if post.requested_new_tags:
        try:
            parsed = json.loads(post.requested_new_tags)
            if isinstance(parsed, list):
                requested_new_tags = [str(item) for item in parsed if str(item).strip()]
        except Exception:
            requested_new_tags = []

    return {
        "id": post.id,
        "user_id": post.user_id,
        "title": post.title,
        "content": post.content,
        "cover_image": cover_image,
        "cover_media_id": post.display_cover_id,
        "status": post.status,
        "original_post_id": post.original_post_id,
        "share_caption": post.share_caption,
        "requested_new_tags": requested_new_tags,
        "tags": [association.tag.name for association in post.tags],
        "created_at": post.created_at,
        "author": post.author,
        "likes_count": int(stats_row.likes_count or 0),
        "comments_count": int(stats_row.comments_count or 0),
        "views_count": int(stats_row.views_count or 0),
        "shares_count": int(stats_row.shares_count or 0),
        "trending_score": int(stats_row.trending_score or 0),
        "is_liked": bool(stats_row.is_liked) if current_user_id else False,
        "is_bookmarked": bool(stats_row.is_bookmarked) if current_user_id else False,
    }
