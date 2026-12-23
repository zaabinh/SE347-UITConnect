from app.db.repository import Repository
from app.modules.notifications.models import Notification
from app.modules.users.models import Follow, User
from sqlalchemy import func


class NotificationRepository(Repository):
    def for_user(self, user_id, unread_only=False, after_id=None, limit=None):
        query = self.query(Notification).filter(Notification.user_id == user_id)
        if unread_only:
            query = query.filter(Notification.is_read.is_(False))
        if after_id is not None:
            query = query.filter(Notification.id > after_id)
        query = query.order_by(Notification.id.asc() if after_id is not None else Notification.created_at.desc(),
                               Notification.id.asc() if after_id is not None else Notification.id.desc())
        if limit is not None:
            query = query.limit(limit)
        return query.all()

    def unread_count(self, user_id):
        return self.query(func.count(Notification.id)).filter(
            Notification.user_id == user_id, Notification.is_read.is_(False)
        ).scalar() or 0

    def mark_all_read(self, user_id):
        return self.query(Notification).filter(
            Notification.user_id == user_id, Notification.is_read.is_(False)
        ).all()

    def owned(self, user_id, notification_id):
        return self.query(Notification).filter(Notification.id == notification_id,
                                                Notification.user_id == user_id).first()

    def admins(self):
        return self.query(User).filter(User.role.ilike('admin'), User.status == 'active').all()

    def followers(self, author_id):
        return self.query(Follow).filter(Follow.following_id == author_id).all()
