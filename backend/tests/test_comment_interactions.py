import pytest
from app.core.exceptions import ApplicationError
from app.modules.comments import application
from app.modules.comments.schemas import CommentCreate, UpdateCommentRequest
from app.modules.comments.models import Comment, CommentLike
from app.db.uow import UnitOfWork
from test_comments_transactions import seed, db

def test_comment_edit_delete_and_idempotent_like(db):
    users, post, parent = seed(db)
    with pytest.raises(ApplicationError) as exc:
        application.update_comment(post.id, parent.id, UpdateCommentRequest(content='nope'), db, users[2])
    assert exc.value.status_code == 403
    edited = application.update_comment(post.id, parent.id, UpdateCommentRequest(content=' Edited '), db, users[1])
    assert edited.content == 'Edited'
    liked = application.toggle_like(post.id, parent.id, True, db, users[2])
    application.toggle_like(post.id, parent.id, True, db, users[2])
    assert db.query(CommentLike).filter_by(comment_id=parent.id, user_id=users[2].id).count() == 1
    assert liked.likes_count == 1
    application.delete_comment(post.id, parent.id, db, users[1])
    assert db.query(Comment).filter_by(id=parent.id).one().status == 'deleted'
