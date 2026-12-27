from app.db.outbox import OutboxEvent
from app.modules.comments import application as comment_application
from app.modules.comments.schemas import CommentCreate
from app.modules.moderation.schemas import ReportCreate
from app.modules.posts import application as post_application
from app.modules.posts.schemas import CreatePostRequest, UpdatePostRequest
from test_comments_transactions import db, seed


def event_types(session):
    return {event.event_type for event in session.query(OutboxEvent).all()}


def test_post_comment_and_report_domain_events_share_the_transaction(db):
    users, post, parent = seed(db)
    post_application.update_post(db, users[0], post.id, UpdatePostRequest(content='Changed'))
    post.status = 'active'
    db.commit()
    comment_application.create_comment(post.id, CommentCreate(content='Hello'), db, users[2])
    comment_application.report_comment(post.id, parent.id, ReportCreate(reason='spam'), db, users[2])
    assert {'domain.post.updated', 'domain.comment.created', 'domain.report.created'} <= event_types(db)


def test_domain_event_requires_unit_of_work(db):
    from app.db.outbox import enqueue_domain_event
    import pytest
    with pytest.raises(RuntimeError, match='unit of work'):
        enqueue_domain_event(db, 'domain.post.created', {'post_id': 1})
