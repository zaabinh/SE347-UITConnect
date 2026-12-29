from sqlalchemy import exists, false, func

from app.db.repository import Repository
from app.modules.notifications.domain import IN_APP
from app.modules.notifications.models import Notification, NotificationPreference
from app.modules.users.models import Follow, User


class NotificationRepository(Repository):
    def for_user(self, user_id, unread_only=False, limit=None, before_id=None):
        query = self.query(Notification).filter(Notification.user_id == user_id)
        if unread_only:
            query = query.filter(Notification.is_read == false())
        if limit is None and before_id is None:
            return query.order_by(Notification.created_at.desc(), Notification.id.desc()).all()
        if before_id is not None:
            query = query.filter(Notification.id < before_id)
        query = query.order_by(Notification.id.desc())
        return query.limit(limit).all() if limit is not None else query.all()

    def unread_count(self, user_id):
        return self.query(func.count(Notification.id)).filter(
            Notification.user_id == user_id, Notification.is_read == false()).scalar()

    def mark_all_read(self, user_id):
        return self.query(Notification).filter(
            Notification.user_id == user_id, Notification.is_read == false(),
        ).update({Notification.is_read: True}, synchronize_session=False)

    def owned(self, user_id, notification_id):
        return self.query(Notification).filter(Notification.id == notification_id,
                                                Notification.user_id == user_id).first()

    def admins(self):
        return self.query(User).filter(User.role.ilike('admin'), User.status == 'active').all()

    def followers(self, author_id, notification_type):
        """Active followers, without those who turned this type off."""
        turned_off = exists().where(
            NotificationPreference.user_id == Follow.follower_id,
            NotificationPreference.notification_type == notification_type,
            NotificationPreference.channel == IN_APP,
            NotificationPreference.enabled == false(),
        )
        return self.query(Follow).join(User, User.id == Follow.follower_id).filter(
            Follow.following_id == author_id, User.status == 'active', ~turned_off).all()

    def preference(self, user_id, notification_type):
        return self.query(NotificationPreference).filter(
            NotificationPreference.user_id == user_id,
            NotificationPreference.notification_type == notification_type,
            NotificationPreference.channel == IN_APP).first()

    def preferences(self, user_id):
        return self.query(NotificationPreference).filter(
            NotificationPreference.user_id == user_id, NotificationPreference.channel == IN_APP).all()
