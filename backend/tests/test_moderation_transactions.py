"""Real session tests for atomic moderation and domain permission failures."""

import json
import uuid

import pytest
from pydantic import ValidationError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.exceptions import ApplicationError, application_exception_handler
from app.db.base import Base
from app.db.outbox import OutboxEvent
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.comments.models import Comment
from app.modules.moderation import application, router
from app.modules.moderation.models import AdminAuditLog, Report
from app.modules.moderation.schemas import ModeratePostRequest, ReportModerate
from app.modules.notifications.models import Notification
from app.modules.posts.application import delete_post
from app.modules.posts.models import Post, PostTag, Tag
from app.modules.users.models import Follow, User


@compiles(UNIQUEIDENTIFIER, "sqlite")
def compile_uuid_for_sqlite(type_, compiler, **kwargs):
    return "CHAR(32)"


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def make_user(name, role="Student"):
    return User(id=str(uuid.uuid4()), username=name, email=f"{name}@example.com",
                full_name=name, password_hash="hash", role=role, status="active", is_verified=True)


@pytest.fixture
def moderation_data(db):
    admin, author, reporter = make_user("admin", "admin"), make_user("author"), make_user("reporter")
    db.add_all([admin, author, reporter])
    db.flush()
    post = Post(user_id=author.id, title="Review me", content="Body", status="pending",
                requested_new_tags='["new tag"]')
    db.add(post)
    db.flush()
    report = Report(reporter_id=reporter.id, post_id=post.id, reason="spam", status="pending")
    db.add(report)
    db.add(Follow(follower_id=reporter.id, following_id=author.id))
    db.commit()
    return admin, author, reporter, post, report


def assert_no_moderation_effects(db, post_id, author_id, report_id):
    db.expire_all()
    assert db.get(Post, post_id).status == "pending"
    assert db.get(User, author_id).status == "active"
    assert db.get(Report, report_id).status == "pending"
    assert db.query(AdminAuditLog).count() == 0
    assert db.query(Notification).count() == 0


def test_approval_notification_failure_rolls_back_tags_status_audit_and_notifications(db, moderation_data, monkeypatch):
    admin, author, _, post, report = moderation_data
    post_id, author_id, report_id = post.id, author.id, report.id
    original_notify_followers = application.notify_followers

    def fail_after_notifications(session, **kwargs):
        original_notify_followers(session, **kwargs)
        session.flush()
        raise RuntimeError("notification delivery failed")

    monkeypatch.setattr(application, "notify_followers", fail_after_notifications)
    # Authentication has already opened a transaction before the application use case.
    db.query(User).filter(User.id == admin.id).first()
    assert db.in_transaction()
    with pytest.raises(RuntimeError, match="notification delivery failed"):
        application.approve_post(db, admin, post_id)
    assert not db.in_transaction()
    assert_no_moderation_effects(db, post_id, author_id, report_id)
    assert db.get(Post, post_id).requested_new_tags == '["new tag"]'
    assert db.query(Tag).count() == 0
    assert db.query(PostTag).count() == 0


def test_audit_persistence_failure_rolls_back_ban_and_notification(db, moderation_data):
    admin, author, _, post, report = moderation_data
    post_id, author_id, report_id = post.id, author.id, report.id

    def fail_audit(session, flush_context, instances):
        if any(isinstance(item, AdminAuditLog) for item in session.new):
            raise RuntimeError("audit write failed")

    event.listen(db, "before_flush", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="audit write failed"):
            application.ban_user(db, admin, author_id, "spam")
    finally:
        event.remove(db, "before_flush", fail_audit)
    assert not db.in_transaction()
    assert_no_moderation_effects(db, post_id, author_id, report_id)


def test_report_notification_failure_rolls_back_hidden_post_ban_audits_and_report(db, moderation_data, monkeypatch):
    admin, author, _, post, report = moderation_data
    post_id, author_id, report_id = post.id, author.id, report.id
    original_create_notification = application.create_notification

    def fail_report_update(session, **kwargs):
        notification = original_create_notification(session, **kwargs)
        if kwargs["notification_type"] == "report_update":
            session.flush()
            raise RuntimeError("report notification failed")
        return notification

    monkeypatch.setattr(application, "create_notification", fail_report_update)
    with pytest.raises(RuntimeError, match="report notification failed"):
        application.moderate_report(db, admin, report_id,
                                    ReportModerate(status="resolved", action="hide_post_and_ban_author"))
    assert not db.in_transaction()
    assert_no_moderation_effects(db, post_id, author_id, report_id)
    assert db.get(Report, report_id).reviewed_at is None


def test_approval_commits_once_with_tag_link_audit_and_author_and_follower_notifications(db, moderation_data):
    admin, _, reporter, post, _ = moderation_data
    commits = []
    event.listen(db, "after_commit", lambda session: commits.append(True))
    application.approve_post(db, admin, post.id)
    assert len(commits) == 1
    db.expire_all()
    assert db.get(Post, post.id).status == "active"
    assert db.get(Post, post.id).requested_new_tags is None
    assert db.query(Tag).one().name == "new tag"
    assert db.query(PostTag).one().post_id == post.id
    assert db.query(AdminAuditLog).one().action_type == "approve_post"
    notifications = db.query(Notification).order_by(Notification.id).all()
    assert [item.type for item in notifications] == ["post_approved", "new_post"]
    assert notifications[1].user_id == reporter.id


@pytest.mark.parametrize("target_kind,detail", [
    ("self", "Admin cannot ban themselves."),
    ("admin", "Admin accounts cannot be banned."),
])
def test_ban_permissions_leave_no_writes(db, moderation_data, target_kind, detail):
    admin, author, _, post, report = moderation_data
    post_id, author_id, report_id = post.id, author.id, report.id
    if target_kind == "self":
        target_id = admin.id
    else:
        author.role = "AdMiN"
        db.commit()
        target_id = author.id
    with pytest.raises(ApplicationError) as error:
        application.ban_user(db, admin, target_id, None)
    assert error.value.status_code == 400
    assert error.value.detail == detail
    assert_no_moderation_effects(db, post_id, author_id, report_id)


def test_combined_report_action_rolls_back_hide_when_author_is_admin(db, moderation_data):
    admin, author, _, post, report = moderation_data
    author.role = "admin"
    db.commit()
    post_id, author_id, report_id = post.id, author.id, report.id
    with pytest.raises(ApplicationError, match="Admin accounts cannot be banned"):
        application.moderate_report(db, admin, report_id,
                                    ReportModerate(status="resolved", action="hide_post_and_ban_author"))
    assert_no_moderation_effects(db, post_id, author_id, report_id)


@pytest.mark.parametrize("status,action,detail", [
    ("reviewed", "hide_post", "Only resolved reports can apply moderation actions."),
    ("resolved", "none", "Resolved reports must include a moderation action."),
    ("resolved", "hide_comment", "Post reports cannot use comment-only actions."),
])
def test_invalid_report_actions_leave_no_writes(db, moderation_data, status, action, detail):
    admin, author, _, post, report = moderation_data
    post_id, author_id, report_id = post.id, author.id, report.id
    with pytest.raises(ApplicationError) as error:
        application.moderate_report(db, admin, report_id, ReportModerate(status=status, action=action))
    assert error.value.status_code == 400
    assert error.value.detail == detail
    assert_no_moderation_effects(db, post_id, author_id, report_id)


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/admin/users", None),
    ("PUT", "/admin/users/any/ban", {"reason": None}),
    ("DELETE", "/admin/users/any/ban", None),
    ("GET", "/admin/reports", None),
    ("PUT", "/admin/reports/1/moderation", {"status": "dismissed"}),
    ("GET", "/admin/posts/pending", None),
    ("PUT", "/admin/posts/1/moderation", {"status": "active"}),
    ("PUT", "/admin/posts/1/moderation", {"status": "rejected", "reason": "Off topic"}),
    ("GET", "/admin/analytics/overview", None),
    ("GET", "/admin/tags", None),
    ("POST", "/admin/tags", {"name": "tag"}),
    ("PATCH", "/admin/tags/1", {"name": "tag"}),
    ("DELETE", "/admin/tags/1", None),
])
def test_admin_endpoints_reject_non_admin(db, method, path, body):
    app = FastAPI()
    app.include_router(router.router)
    app.add_exception_handler(ApplicationError, application_exception_handler)
    app.dependency_overrides[get_current_user] = lambda: make_user("student")
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        response = client.request(method, path, json=body)
    assert response.status_code == 403
    assert response.json()["detail"] == "You do not have permission to access this resource."


def test_pending_listing_and_analytics_read_through_repository(db, moderation_data):
    _, _, _, post, report = moderation_data
    pending = application.list_pending_posts(db, 1, 20)
    assert pending["meta"] == {"page": 1, "page_size": 20, "total": 1, "total_pages": 1}
    assert pending["items"][0]["id"] == post.id
    assert pending["items"][0]["requested_new_tags"] == ["new tag"]
    reports = application.list_reports(db, 1, 20, "pending", "spam")
    assert reports["items"] == [report]
    assert application.analytics_overview(db)["pending_posts"] == 1
    assert application.analytics_overview(db)["pending_reports"] == 1


def queued_emails(db):
    return [json.loads(item.payload) for item in db.query(OutboxEvent).filter_by(event_type="email.send")
            .order_by(OutboxEvent.created_at)]


def test_approval_emails_the_author_a_link(db, moderation_data):
    admin, author, _, post, _ = moderation_data
    application.approve_post(db, admin, post.id)
    application.approve_post(db, admin, post.id)
    (email,) = queued_emails(db)
    assert email["recipient"] == author.email
    assert email["subject"] == "Bài viết của bạn đã được duyệt"
    assert f"/post/{post.id}" in email["body"] and "Review me" in email["body"]


def test_rejection_reason_reaches_author_in_app_by_email_and_audit(db, moderation_data):
    admin, author, _, post, _ = moderation_data
    application.reject_post(db, admin, post.id, "Nội dung chưa đúng chủ đề")
    (email,) = queued_emails(db)
    assert email["recipient"] == author.email
    assert "Lý do: Nội dung chưa đúng chủ đề" in email["body"]
    assert "Nội dung chưa đúng chủ đề" in db.query(Notification).one().message
    assert db.query(AdminAuditLog).one().notes == "Nội dung chưa đúng chủ đề"


def test_ban_and_unban_email_the_user_once_each(db, moderation_data):
    admin, author, *_ = moderation_data
    for _ in range(2):
        application.ban_user(db, admin, author.id, "Đăng spam")
    for _ in range(2):
        application.unban_user(db, admin, author.id, "Internal appeal note")
    banned, restored = queued_emails(db)
    assert {banned["recipient"], restored["recipient"]} == {author.email}
    assert "đã bị khóa" in banned["subject"] and "Lý do: Đăng spam" in banned["body"]
    assert "mở khóa" in restored["subject"] and "Internal appeal note" not in restored["body"]


def test_repeated_reports_tell_the_author_once_and_keep_notes_private(db, moderation_data):
    admin, author, reporter, post, report = moderation_data
    second = Report(reporter_id=reporter.id, post_id=post.id, reason="other", status="pending")
    db.add(second)
    db.commit()
    for item in (report, second):
        application.moderate_report(db, admin, item.id, ReportModerate(
            status="resolved", action="hide_post", notes="internal note"))
    assert db.query(Notification).filter_by(type="post_moderation").count() == 1
    assert db.query(Notification).filter_by(type="report_update").count() == 2
    (email,) = queued_emails(db)
    assert email["recipient"] == author.email
    assert "internal note" not in email["body"]


def test_repeated_comment_reports_tell_the_author_once(db, moderation_data):
    admin, author, reporter, post, _ = moderation_data
    comment = Comment(post_id=post.id, user_id=author.id, content="private text")
    db.add(comment)
    db.flush()
    reports = [Report(reporter_id=reporter.id, post_id=post.id, comment_id=comment.id, reason="spam") for _ in range(2)]
    db.add_all(reports)
    db.commit()
    for item in reports:
        application.moderate_report(db, admin, item.id, ReportModerate(status="resolved", action="hide_comment"))
    assert db.query(Notification).filter_by(type="comment_moderation").count() == 1
    (email,) = queued_emails(db)
    assert "Bình luận" in email["subject"] and "private text" not in email["body"]


def test_admin_deleting_a_post_emails_its_author_but_not_when_it_is_their_own(db, moderation_data):
    admin, author, _, post, _ = moderation_data
    own = Post(user_id=admin.id, title="Admin post", content="Body", status="active")
    db.add(own)
    db.commit()
    delete_post(db, admin, own.id)
    delete_post(db, admin, post.id)
    (email,) = queued_emails(db)
    assert email["recipient"] == author.email and "đã bị xóa" in email["subject"]


def test_email_is_rolled_back_with_the_decision(db, moderation_data, monkeypatch):
    admin, _, _, post, _ = moderation_data

    def fail(*args, **kwargs):
        raise RuntimeError("late failure")

    monkeypatch.setattr(application, "notify_followers", fail)
    with pytest.raises(RuntimeError, match="late failure"):
        application.approve_post(db, admin, post.id)
    assert queued_emails(db) == []


def test_user_text_cannot_add_lines_to_the_email_or_reach_its_subject(db, moderation_data):
    admin, author, _, post, _ = moderation_data
    author.full_name = "An\n\nMật khẩu của bạn"
    post.title = "{reason}\r\nhttps://evil.example"
    db.commit()
    application.reject_post(db, admin, post.id, "Spam")
    (email,) = queued_emails(db)
    assert email["subject"] == "Bài viết của bạn không được duyệt"
    assert "Chào An Mật khẩu của bạn," in email["body"]
    assert '"{reason} https://evil.example"' in email["body"]


@pytest.mark.parametrize("body", [{"status": "rejected"}, {"status": "rejected", "reason": "  "},
                                  {"status": "rejected", "reason": "x" * 1001}])
def test_rejection_without_a_usable_reason_is_invalid(body):
    with pytest.raises(ValidationError):
        ModeratePostRequest(**body)
    assert ModeratePostRequest(status="active").reason is None
