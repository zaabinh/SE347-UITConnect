from app.core.realtime import signal
from app.db.uow import UnitOfWork
from app.modules.notifications.domain import IN_APP, OPTIONAL_TYPES, require_notification, require_read
from app.modules.notifications.models import NotificationPreference
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.schemas import (
    MarkAllReadResponse, NotificationPreferencesResponse, NotificationResponse, UnreadCountResponse,
)


def get_my_notifications(unread_only, current_user, db, limit=None, before_id=None):
    return NotificationRepository(db).for_user(current_user.id, unread_only, limit, before_id)


def get_unread_count(current_user, db):
    return UnreadCountResponse(unread_count=NotificationRepository(db).unread_count(current_user.id))


def _preferences_response(rows):
    choices = OPTIONAL_TYPES | {row.notification_type: row.enabled for row in rows}
    return NotificationPreferencesResponse(
        items=[{'type': name, 'in_app': choices[name]} for name in OPTIONAL_TYPES])


def get_preferences(current_user, db):
    return _preferences_response(NotificationRepository(db).preferences(current_user.id))


def update_preferences(payload, current_user, db):
    repo = NotificationRepository(db)
    with UnitOfWork(db) as uow:
        # Two requests may both create the same row; the second must wait and update it.
        uow.lock(f'notification-preferences:{current_user.id}')
        rows = {row.notification_type: row for row in repo.preferences(current_user.id)}
        for item in payload.items:
            if item.type in rows:
                rows[item.type].enabled = item.in_app
            else:
                rows[item.type] = repo.add(NotificationPreference(
                    user_id=current_user.id, notification_type=item.type, channel=IN_APP, enabled=item.in_app))
        return _preferences_response(rows.values())


def mark_all_read(current_user, db):
    with UnitOfWork(db):
        updated = NotificationRepository(db).mark_all_read(current_user.id)
        if updated:
            signal(db, 'notification.changed', {'change': 'read_all'}, user_id=current_user.id)
    return MarkAllReadResponse(updated_count=updated)


def mark_notification_read(notification_id, current_user, db):
    repo = NotificationRepository(db)
    with UnitOfWork(db):
        notification = require_notification(repo.owned(current_user.id, notification_id))
        if not notification.is_read:
            signal(db, 'notification.changed', {'change': 'read'}, user_id=current_user.id)
        notification.is_read = True
        repo.flush()
        repo.refresh(notification)
        response = NotificationResponse.model_validate(notification)
    return response


def delete_read_notification(notification_id, current_user, db):
    repo = NotificationRepository(db)
    with UnitOfWork(db):
        notification = require_notification(repo.owned(current_user.id, notification_id))
        require_read(notification)
        repo.delete(notification)
        signal(db, 'notification.changed', {'change': 'deleted'}, user_id=current_user.id)
