from app.db.uow import UnitOfWork
from app.modules.auth.schemas import MessageResponse
from app.modules.notifications.domain import require_notification, require_read
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.events import user_state_event
from app.modules.notifications.realtime import publish_user_event


def get_my_notifications(unread_only, current_user, db, after_id=None, limit=None):
    return NotificationRepository(db).for_user(current_user.id, unread_only, after_id, limit)


def get_unread_count(current_user, db):
    return {"unread_count": NotificationRepository(db).unread_count(current_user.id)}


def mark_notification_read(notification_id, current_user, db):
    repo = NotificationRepository(db)
    with UnitOfWork(db):
        notification = require_notification(repo.owned(current_user.id, notification_id))
        notification.is_read = True
        repo.flush()
        repo.refresh(notification)
        db.info['unit_of_work'].after_commit(lambda: publish_user_event(
            current_user.id, user_state_event("notification.read", current_user.id,
                                              {"notification_id": notification_id, "is_read": True})
        ))
    return notification


def mark_all_notifications_read(current_user, db):
    repo = NotificationRepository(db)
    with UnitOfWork(db):
        items = repo.mark_all_read(current_user.id)
        for notification in items:
            notification.is_read = True
        db.info['unit_of_work'].after_commit(lambda: publish_user_event(
            current_user.id, user_state_event("notification.read_all", current_user.id,
                                              {"unread_count": 0})
        ))
    return {"updated": len(items), "unread_count": 0}


def delete_read_notification(notification_id, current_user, db):
    repo = NotificationRepository(db)
    with UnitOfWork(db):
        notification = require_notification(repo.owned(current_user.id, notification_id))
        require_read(notification)
        repo.delete(notification)
        db.info['unit_of_work'].after_commit(lambda: publish_user_event(
            current_user.id, user_state_event("notification.deleted", current_user.id,
                                              {"notification_id": notification_id})
        ))
    return MessageResponse(message='Notification deleted successfully.')
