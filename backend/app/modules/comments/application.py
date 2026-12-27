from sqlalchemy.orm.attributes import set_committed_value
from app.modules.comments.domain import require_found, require_unreported
from app.core.realtime import MODERATION_TOPIC, post_topic, signal
from app.db.uow import UnitOfWork
from app.db.outbox import enqueue_domain_event
from app.modules.comments.repository import CommentRepository
from app.modules.comments.models import Comment
from app.modules.comments.schemas import CommentResponse
from app.core.exceptions import ApplicationError
from app.modules.moderation.models import Report
from app.modules.notifications.service import create_notification, notify_admins
from app.modules.posts.service import signal_engagement
from app.modules.moderation.service import normalize_report_reason
from app.modules.posts.domain import require_visible


def build_comment_tree(rows, *, root_id=None) -> list[CommentResponse]:
    # Build response objects without changing the persisted content or ORM relationships.
    by_parent = {}
    for comment, total, liked in rows:
        parent = None if comment.id == root_id else comment.parent_id
        if parent is None and root_id is not None and comment.id != root_id:
            continue
        by_parent.setdefault(parent, []).append((comment, total, liked))

    def children(parent):
        result = []
        for comment, total, liked in by_parent.get(parent, []):
            replies = children(comment.id)
            if comment.status == 'deleted' and not replies:
                continue
            result.append(CommentResponse(
                id=comment.id, post_id=comment.post_id, user_id=comment.user_id,
                parent_id=comment.parent_id, status=comment.status,
                content='[deleted]' if comment.status == 'deleted' else comment.content,
                created_at=comment.created_at, author=comment.author, replies=replies,
                likes_count=total or 0, is_liked=bool(liked),
            ))
        return result

    return children(None)


def create_comment(post_id, payload, db, current_user):
    repo = CommentRepository(db)
    with UnitOfWork(db) as uow:
        uow.lock(f'post:{post_id}')
        post = require_found(repo.post(post_id), 'Post')
        require_visible(post, current_user)
        parent_comment = None
        if payload.parent_id is not None:
            parent_comment = require_found(repo.comment(post_id, payload.parent_id), 'Parent comment')
            if parent_comment.status != 'active':
                require_found(None, 'Parent comment')
        comment = Comment(post_id=post_id, user_id=current_user.id, content=payload.content.strip(), parent_id=payload.parent_id)
        repo.add(comment)
        repo.flush()
        replied_to = parent_comment.user_id if parent_comment else None
        # One notification per recipient and comment; a reply is the more specific one.
        if post.user_id not in (current_user.id, replied_to):
            create_notification(db, user_id=post.user_id, actor_id=current_user.id, notification_type='comment', title='New comment on your post', message=f'{current_user.username} commented on your post.', post_id=post_id, comment_id=comment.id)
        if parent_comment and parent_comment.user_id != current_user.id:
            create_notification(db, user_id=parent_comment.user_id, actor_id=current_user.id, notification_type='reply', title='New reply to your comment', message=f'{current_user.username} replied to your comment.', post_id=post_id, comment_id=comment.id)
        signal(db, 'comment.created', {'post_id': post.id, 'comment_id': comment.id}, topic=post_topic(post.id))
        signal_engagement(db, post.id)
        repo.flush()
        repo.refresh(comment)
        comment = repo.comment(post_id, comment.id)
        set_committed_value(comment, 'replies', [])
        enqueue_domain_event(db, 'domain.comment.created', {
            'comment_id': comment.id, 'post_id': post_id, 'user_id': current_user.id,
            'parent_id': comment.parent_id,
        })
        return comment


def get_comments(post_id, db, current_user):
    repo = CommentRepository(db)
    post = require_found(repo.post(post_id), 'Post')
    require_visible(post, current_user)
    return build_comment_tree(repo.thread(post_id, current_user.id))


def _comment_for_owner(post_id, comment_id, db, current_user):
    repo = CommentRepository(db)
    post = require_found(repo.post(post_id), 'Post')
    require_visible(post, current_user)
    comment = require_found(repo.comment(post_id, comment_id), 'Comment')
    if comment.status != 'active':
        require_found(None, 'Comment')
    return repo, post, comment


def update_comment(post_id, comment_id, payload, db, current_user):
    with UnitOfWork(db) as uow:
        uow.lock(f'post:{post_id}')
        repo, _, comment = _comment_for_owner(post_id, comment_id, db, current_user)
        if comment.user_id != current_user.id:
            raise ApplicationError(403, 'Not allowed to edit this comment.')
        comment.content = payload.content.strip()
        signal(db, 'comment.updated', {'post_id': post_id, 'comment_id': comment.id}, topic=post_topic(post_id))
        enqueue_domain_event(db, 'domain.comment.updated', {'comment_id': comment.id, 'post_id': post_id, 'user_id': current_user.id})
        repo.flush()
        updated, = build_comment_tree(repo.thread(post_id, current_user.id), root_id=comment.id)
        return updated


def delete_comment(post_id, comment_id, db, current_user):
    with UnitOfWork(db) as uow:
        uow.lock(f'post:{post_id}')
        repo, _, comment = _comment_for_owner(post_id, comment_id, db, current_user)
        if comment.user_id != current_user.id and current_user.role.lower() != 'admin':
            raise ApplicationError(403, 'Not allowed to delete this comment.')
        # Keep replies and the discussion tree intact. Hidden comments are omitted from reads.
        comment.status = 'deleted'
        signal(db, 'comment.removed', {'post_id': post_id, 'comment_id': comment.id}, topic=post_topic(post_id))
        signal_engagement(db, post_id)
        enqueue_domain_event(db, 'domain.comment.deleted', {'comment_id': comment.id, 'post_id': post_id, 'user_id': current_user.id})
        repo.flush()


def toggle_like(post_id, comment_id, liked, db, current_user):
    with UnitOfWork(db) as uow:
        uow.lock(f'post:{post_id}')
        repo, _, comment = _comment_for_owner(post_id, comment_id, db, current_user)
        existing = repo.like(comment.id, current_user.id)
        if liked and existing is None:
            from app.modules.comments.models import CommentLike
            repo.add(CommentLike(comment_id=comment.id, user_id=current_user.id))
        elif not liked and existing is not None:
            db.delete(existing)
        repo.flush()
        comment.likes_count = repo.likes_count(comment.id)
        comment.is_liked = liked
        set_committed_value(comment, 'replies', [])
        return comment


def report_comment(post_id, comment_id, payload, db, current_user):
    repo = CommentRepository(db)
    with UnitOfWork(db) as uow:
        uow.lock(f'post:{post_id}')
        post = require_found(repo.post(post_id), 'Post')
        require_visible(post, current_user)
        comment = require_found(repo.comment(post_id, comment_id), 'Comment')
        if comment.status != 'active':
            require_found(None, 'Comment')
        require_unreported(repo.reported(current_user.id, comment_id))
        report = Report(reporter_id=current_user.id, post_id=post_id, comment_id=comment_id, reason=normalize_report_reason(payload.reason), details=payload.details.strip() if payload.details else None)
        repo.add(report)
        repo.flush()
        enqueue_domain_event(db, 'domain.report.created', {
            'report_id': report.id, 'post_id': post_id, 'comment_id': comment.id,
            'reporter_id': current_user.id,
        })
        notify_admins(db, actor_id=current_user.id, notification_type='comment_report', title='New comment report', message=f'{current_user.username} reported comment #{comment.id}.', post_id=post_id, comment_id=comment.id, report_id=report.id)
        if comment.user_id != current_user.id:
            create_notification(db, user_id=comment.user_id, actor_id=None, notification_type='comment_reported', title='Your comment was reported', message='Your comment has been reported and is awaiting review.', post_id=post_id, comment_id=comment.id, report_id=report.id)
        signal(db, 'moderation.queue_changed', {'kind': 'report', 'id': report.id}, topic=MODERATION_TOPIC)
        repo.flush()
        repo.refresh(report)
        return report
