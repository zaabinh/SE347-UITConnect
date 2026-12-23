from sqlalchemy.orm import Session
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.models import Notification
from app.modules.notifications.events import notification_event
from app.modules.notifications.realtime import publish_topic_event, publish_user_event


def create_notification(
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
    unit_of_work = db.info.get('unit_of_work')
    if unit_of_work:
        unit_of_work.after_commit(lambda item=notification: publish_user_event(item.user_id, notification_event(item)))
    return notification


def publish_live_event(db: Session, *, topic: str, event: str, event_id: str, data: dict) -> None:
    from app.modules.notifications.events import RealtimeEvent

    unit_of_work = db.info.get('unit_of_work')
    if unit_of_work:
        payload = RealtimeEvent(event_id=event_id, event=event, data=data).model_dump(mode='json')
        unit_of_work.after_commit(lambda: publish_topic_event(topic, payload))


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
        notifications.append(
            create_notification(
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
        )
    return notifications


def notify_followers(
    db: Session,
    *,
    author_id: str,
    notification_type: str,
    title: str,
    message: str | None = None,
    post_id: int | None = None,
) -> list[Notification]:
    follows = NotificationRepository(db).followers(author_id)
    notifications: list[Notification] = []
    for follow in follows:
        if follow.follower_id == author_id:
            continue
        notifications.append(
            create_notification(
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
