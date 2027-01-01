from app.core.exceptions import ApplicationError

IN_APP = 'in_app'

# Types a user may turn off -> in-app default. Every other type is always delivered.
OPTIONAL_TYPES = {
    'post_like': True,
    'comment': True,
    'reply': True,
    'post_share': True,
    'follow': True,
    'new_post': True,
}


def require_notification(notification):
    if notification is None:
        raise ApplicationError(404, 'Notification not found.')
    return notification


def require_read(notification):
    if not notification.is_read:
        raise ApplicationError(400, 'Only read notifications can be deleted.')
