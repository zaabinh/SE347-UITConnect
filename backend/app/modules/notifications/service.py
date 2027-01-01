from sqlalchemy import inspect
from sqlalchemy.orm import Session
from app.core.realtime import signal
from app.modules.notifications.domain import OPTIONAL_TYPES
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.models import Notification


def create_notification(db: Session, *, user_id: str, notification_type: str, **fields) -> Notification | None:
    """Create the record and its realtime signal, or return None if the recipient turned the type off."""
    if notification_type in OPTIONAL_TYPES:
        preference = NotificationRepository(db).preference(user_id, notification_type)
        if not (preference.enabled if preference else OPTIONAL_TYPES[notification_type]):
            return None
    return _add_notification(db, user_id=user_id, notification_type=notification_type, **fields)


def _add_notification(
    db: Session,
    *,
    user_id: str,
    actor_id: str | None,
    notification_type: str,
    title: str,
    message: str | None = None,
    post_id: int | None = None,
    comment_id: int | None = None,
    report_id: int | None = None,
) -> Notification:
    notification = Notification(
        user_id=user_id,
        actor_id=actor_id,
        type=notification_type,
        title=title,
        message=message,
        post_id=post_id,
        comment_id=comment_id,
        report_id=report_id,
    )
    NotificationRepository(db).add(notification)
    # The identity stays readable after commit without reloading the expired row.
    signal(db, 'notification.created',
           lambda: {'notification_id': inspect(notification).identity[0], 'notification_type': notification_type},
           user_id=user_id)
    return notification


def notify_admins(
    db: Session,
    *,
    actor_id: str | None,
    notification_type: str,
    title: str,
    message: str | None = None,
    post_id: int | None = None,
    comment_id: int | None = None,
    report_id: int | None = None,
) -> list[Notification]:
    admins = NotificationRepository(db).admins()
    notifications: list[Notification] = []
    for admin in admins:
        if actor_id and admin.id == actor_id:
            continue
        notification = create_notification(
            db,
            user_id=admin.id,
            actor_id=actor_id,
            notification_type=notification_type,
            title=title,
            message=message,
            post_id=post_id,
            comment_id=comment_id,
            report_id=report_id,
        )
        if notification:
            notifications.append(notification)
    return notifications


def notify_followers(
    db: Session,
    *,
    author_id: str,
    notification_type: str,
    title: str,
    message: str | None = None,
    post_id: int | None = None,
    exclude_user_id: str | None = None,
) -> list[Notification]:
    # One query leaves out followers who turned this type off, so do not check each one again.
    follows = NotificationRepository(db).followers(author_id, notification_type)
    notifications: list[Notification] = []
    for follow in follows:
        if follow.follower_id in (author_id, exclude_user_id):
            continue
        notifications.append(
            _add_notification(
                db,
                user_id=follow.follower_id,
                actor_id=author_id,
                notification_type=notification_type,
                title=title,
                message=message,
                post_id=post_id,
            )
        )
    return notifications
