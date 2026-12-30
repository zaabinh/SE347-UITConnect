"""SQLAlchemy persistence for posts, tags and feed reads."""

import math
from dataclasses import dataclass
from datetime import datetime
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, joinedload
from app.db.repository import Repository
from app.modules.posts.domain import normalize_tags, slugify
from app.modules.posts.models import Bookmark, Post, PostLike, PostShare, PostTag, PostView, Tag
from app.modules.comments.models import Comment
from app.modules.moderation.models import Report
from app.modules.users.models import Follow


def split_known_and_new_tags(db: Session, raw_tags: list[str] | None) -> tuple[list[str], list[str]]:
    desired_names = normalize_tags(raw_tags)
    if not desired_names:
        return [], []
    existing_tags = db.query(Tag).filter(Tag.name.in_(desired_names)).all()
    existing_names = {tag.name for tag in existing_tags}
    known = [name for name in desired_names if name in existing_names]
    new_tags = [name for name in desired_names if name not in existing_names]
    return known, new_tags


def sync_post_tags(db: Session, post: Post, raw_tags: list[str] | None, create_missing: bool = True) -> None:
    desired_names = normalize_tags(raw_tags)
    current_names = {association.tag.name: association for association in post.tags}

    for name, association in list(current_names.items()):
        if name not in desired_names:
            db.delete(association)

    for name in desired_names:
        if name in current_names:
            continue
        slug = slugify(name)
        tag = db.query(Tag).filter(Tag.slug == slug).first()
        if not tag:
            if not create_missing:
                continue
            tag = Tag(name=name, slug=slug)
            db.add(tag)
            db.flush()
        db.add(PostTag(post_id=post.id, tag_id=tag.id))


@dataclass
class Pagination:
    page: int
    page_size: int
    total: int

    @property
    def total_pages(self) -> int:
        return math.ceil(self.total / self.page_size) if self.page_size else 0
    
hours_old = 12
def build_post_query(current_user_id: str | None, search: str | None, tag: str | None, mode: str, sort: str):
    likes_count = func.count(func.distinct(PostLike.user_id)).label("likes_count")
    comments_count = func.count(func.distinct(Comment.id)).label("comments_count")
    views_count = func.count(func.distinct(PostView.id)).label("views_count")
    shares_count = func.count(func.distinct(PostShare.id)).label("shares_count")
    
    time_decay = math.exp(-hours_old / 24)
    trending_score = ((likes_count * 4 + comments_count * 3 + views_count)*time_decay).label("trending_score")
    is_liked = func.max(case((PostLike.user_id == current_user_id, 1), else_=0)).label("is_liked")
    is_bookmarked = func.max(case((Bookmark.user_id == current_user_id, 1), else_=0)).label("is_bookmarked")

    query = (
        select(
            Post,
            likes_count,
            comments_count,
            views_count,
            shares_count,
            trending_score,
            is_liked,
            is_bookmarked,
        )
        .outerjoin(PostLike, PostLike.post_id == Post.id)
        .outerjoin(Comment, (Comment.post_id == Post.id) & (Comment.status == "active"))
        .outerjoin(PostView, PostView.post_id == Post.id)
        .outerjoin(PostShare, PostShare.post_id == Post.id)
        .outerjoin(Bookmark, Bookmark.post_id == Post.id)
        .where(Post.status == "active")
        # SQL Server requires every selected Post column in GROUP BY; derive it from the model.
        .group_by(*Post.__table__.columns)
    )

    if search:
        term = f"%{search.strip()}%"
        query = query.where((Post.title.ilike(term)) | (Post.content.ilike(term)))

    if tag:
        query = query.join(PostTag, PostTag.post_id == Post.id).join(Tag, Tag.id == PostTag.tag_id).where(Tag.slug == slugify(tag))

    if mode == "following" and current_user_id:
        query = query.join(Follow, Follow.following_id == Post.user_id).where(Follow.follower_id == current_user_id)

    if sort == "trending" or mode == "trending":
        query = query.order_by(trending_score.desc(), Post.created_at.desc(), Post.id.desc())
    elif sort == "most-liked":
        query = query.order_by(likes_count.desc(), Post.created_at.desc(), Post.id.desc())
    elif sort == "most-commented":
        query = query.order_by(comments_count.desc(), Post.created_at.desc(), Post.id.desc())
    else:
        query = query.order_by(Post.created_at.desc(), Post.id.desc())

    return query


def paginate_query(db: Session, query, page: int, page_size: int):
    page = max(1, page)
    page_size = min(max(1, page_size), 50)
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = db.execute(query.offset((page - 1) * page_size).limit(page_size)).all()
    return rows, Pagination(page=page, page_size=page_size, total=total)


def build_stats_for_post(db: Session, post_id: int, current_user_id: str):
    # Số lượt like
    likes_count = db.query(func.count(PostLike.user_id)).filter(PostLike.post_id == post_id).scalar() or 0
    # Số lượt comment
    comments_count = db.query(func.count(Comment.id)).filter(Comment.post_id == post_id, Comment.status == "active").scalar() or 0
    # Số lượt view
    views_count = db.query(func.count(PostView.id)).filter(PostView.post_id == post_id).scalar() or 0
    # Số lượt share
    shares_count = db.query(func.count(PostShare.id)).filter(PostShare.post_id == post_id).scalar() or 0
    # Bài viết đã được người dùng hiện tại thích chưa
    is_liked = (
        db.query(PostLike)
        .filter(PostLike.post_id == post_id, PostLike.user_id == current_user_id)
        .first()
        is not None
    )
    # Bài viết đã được người dùng hiện tại lưu chưa
    is_bookmarked = (
        db.query(Bookmark)
        .filter(Bookmark.post_id == post_id, Bookmark.user_id == current_user_id)
        .first()
        is not None
    )
    return type(
        "Stats",
        (),
        {
            "likes_count": likes_count,
            "comments_count": comments_count,
            "views_count": views_count,
            "shares_count": shares_count,
            "trending_score": likes_count * 4 + comments_count * 3 + views_count,
            "is_liked": is_liked,
            "is_bookmarked": is_bookmarked,
        },
    )()


class PostRepository(Repository):
    def get(self, post_id: int):
        return (
            self.query(Post)
            .options(joinedload(Post.author), joinedload(Post.tags).joinedload(PostTag.tag))
            .filter(Post.id == post_id)
            .first()
        )

    def stats(self, post_id: int, current_user_id: str):
        return build_stats_for_post(self, post_id, current_user_id)

    def engagement(self, post_id: int):
        def total(column, *conditions):
            return select(func.count(column)).where(*conditions).scalar_subquery()

        return self.execute(select(
            total(PostLike.user_id, PostLike.post_id == post_id).label("likes_count"),
            total(Comment.id, Comment.post_id == post_id, Comment.status == "active").label("comments_count"),
            total(PostShare.id, PostShare.post_id == post_id).label("shares_count"),
        )).one()

    def active_row(self, post_id: int, current_user_id: str):
        query = build_post_query(current_user_id, None, None, "for-you", "latest").where(Post.id == post_id)
        return self.execute(query).first()

    def tags(self, ordered: bool = False):
        query = self.query(Tag)
        return query.order_by(Tag.name.asc()).all() if ordered else query.all()

    def active_comment_count(self, post_id: int):
        return self.query(Comment).filter(Comment.post_id == post_id, Comment.status == "active").count()

    def like(self, post_id: int, user_id: str):
        return self.query(PostLike).filter(PostLike.post_id == post_id, PostLike.user_id == user_id).first()

    def bookmark(self, post_id: int, user_id: str):
        return self.query(Bookmark).filter(Bookmark.user_id == user_id, Bookmark.post_id == post_id).first()

    def report(self, post_id: int, reporter_id: str):
        return self.query(Report).filter(Report.reporter_id == reporter_id, Report.post_id == post_id, Report.comment_id.is_(None)).first()

    def split_tags(self, raw_tags):
        return split_known_and_new_tags(self, raw_tags)

    def sync_tags(self, post, raw_tags, create_missing=True):
        sync_post_tags(self, post, raw_tags, create_missing)


@dataclass(frozen=True)
class TagCandidate:
    id: int
    name: str
    slug: str
    popularity: int


def suggestion_catalog(db: Session) -> list[TagCandidate]:
    counts = (select(PostTag.tag_id, func.count().label("uses"))
              .join(Post, Post.id == PostTag.post_id)
              .where(Post.status == "active",
                     Post.original_post_id.is_(None) | Post.original_post.has(Post.status == "active"))
              .group_by(PostTag.tag_id).subquery())
    rows = db.execute(select(Tag.id, Tag.name, Tag.slug, func.coalesce(counts.c.uses, 0))
                      .outerjoin(counts, counts.c.tag_id == Tag.id))
    return [TagCandidate(*row) for row in rows]
