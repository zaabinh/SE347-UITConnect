"""Media persistence. All writes share the caller's unit of work."""

from datetime import timedelta

from sqlalchemy import and_, or_, update

from app.db.repository import Repository
from app.modules.media.models import Media
from app.modules.posts.models import Post
from app.modules.users.models import User


class MediaRepository(Repository):
    def find(self, media_id):
        return self.session.get(Media, media_id, populate_existing=True)

    def user(self, user_id):
        return self.session.get(User, user_id, populate_existing=True)

    def attachment(self, media_id):
        return self.query(Post).filter(Post.cover_media_id == media_id).one_or_none()

    def post(self, post_id):
        return self.session.get(Post, post_id, populate_existing=True)

    def over_quota(self, owner_id, now):
        owned = self.query(Media.id).filter(Media.owner_id == owner_id)
        recent = owned.filter(Media.created_at >= now - timedelta(minutes=10)).count()
        active = owned.filter(or_(
            and_(Media.status == 'pending', Media.upload_expires_at > now),
            and_(Media.status == 'verifying', Media.verification_lease_until > now),
        )).count()
        return recent >= 10 or active >= 3

    def claim(self, media_id, token, now):
        result = self.execute(update(Media).where(
            Media.id == media_id, Media.upload_expires_at > now,
            or_(Media.status == 'pending', and_(
                Media.status == 'verifying', Media.verification_lease_until <= now)),
        ).values(status='verifying', verification_token=token,
                 verification_lease_until=now + timedelta(seconds=120),
                 updated_at=now).execution_options(synchronize_session=False))
        return result.rowcount == 1

    def due(self, now, limit):
        return [row.id for row in self.query(Media.id).filter(
            Media.cleanup_after <= now, Media.status != 'deleted',
        ).order_by(Media.cleanup_after, Media.id).limit(limit)]
