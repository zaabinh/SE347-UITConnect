from sqlalchemy import case, func
from sqlalchemy.orm import joinedload
from app.db.repository import Repository
from app.modules.comments.models import Comment, CommentLike
from app.modules.moderation.models import Report
from app.modules.posts.models import Post


class CommentRepository(Repository):
    def post(self, post_id):
        return self.query(Post).filter(Post.id == post_id).first()

    def comment(self, post_id, comment_id):
        return self.query(Comment).options(joinedload(Comment.author)).filter(
            Comment.id == comment_id, Comment.post_id == post_id).first()

    def reported(self, user_id, comment_id):
        return self.query(Report).filter(Report.reporter_id == user_id, Report.comment_id == comment_id).first()

    def thread(self, post_id, viewer_id):
        likes = self.query(
            CommentLike.comment_id,
            func.count().label('total'),
            func.max(case((CommentLike.user_id == viewer_id, 1), else_=0)).label('liked'),
        ).join(Comment, Comment.id == CommentLike.comment_id).filter(
            Comment.post_id == post_id, Comment.status == 'active',
        ).group_by(CommentLike.comment_id).subquery()
        return self.query(Comment, likes.c.total, likes.c.liked).options(
            joinedload(Comment.author),
        ).outerjoin(likes, likes.c.comment_id == Comment.id).filter(
            Comment.post_id == post_id, Comment.status.in_(('active', 'deleted')),
        ).order_by(Comment.created_at, Comment.id).all()

    def like(self, comment_id, user_id):
        return self.query(CommentLike).filter(CommentLike.comment_id == comment_id, CommentLike.user_id == user_id).first()

    def likes_count(self, comment_id):
        return self.query(CommentLike).filter(CommentLike.comment_id == comment_id).count()
