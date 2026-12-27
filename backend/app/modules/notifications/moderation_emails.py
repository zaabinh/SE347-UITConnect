"""Emails telling a user what an administrator did to their content or account.

Plain text for now. When the shared HTML layout of issue #44 exists, only the rendering here
changes: callers keep passing a template ID (see docs/NOTIFICATION_ARCHITECTURE.md) and data.
"""

from app.core.config import settings
from app.db.outbox import OutboxEvent, enqueue_email

# template ID -> (subject, opening sentence, link label, link path).
# Subjects never contain user text, so a post title cannot be used to spoof an email.
TEMPLATES = {
    "approved_v1": (
        "Bài viết của bạn đã được duyệt",
        'Bài viết "{title}" của bạn đã được duyệt và hiển thị trên UITConnect.',
        "Xem bài viết", "/post/{post_id}",
    ),
    "rejected_v1": (
        "Bài viết của bạn không được duyệt",
        'Bài viết "{title}" của bạn không được duyệt.',
        "Xem lại bài viết", "/post/{post_id}",
    ),
    "post_hidden_v1": (
        "Bài viết của bạn đã bị ẩn",
        'Bài viết "{title}" của bạn đã bị ẩn sau khi quản trị viên xem xét báo cáo.',
        "Xem lại bài viết", "/post/{post_id}",
    ),
    "post_removed_v1": (
        "Bài viết của bạn đã bị xóa",
        'Bài viết "{title}" của bạn đã bị quản trị viên xóa.',
        None, None,
    ),
    "comment_hidden_v1": (
        "Bình luận của bạn đã bị ẩn",
        'Bình luận của bạn trong bài viết "{title}" đã bị ẩn sau khi quản trị viên xem xét báo cáo.',
        None, None,
    ),
    "account_banned_v1": (
        "Tài khoản UITConnect của bạn đã bị khóa",
        "Quản trị viên đã khóa tài khoản UITConnect của bạn. Bạn không thể đăng nhập khi tài khoản đang bị khóa.",
        None, None,
    ),
    "account_restored_v1": (
        "Tài khoản UITConnect của bạn đã được mở khóa",
        "Quản trị viên đã mở khóa tài khoản UITConnect của bạn. Bạn có thể đăng nhập lại.",
        "Mở UITConnect", "/feed",
    ),
}

FOOTER = ("UITConnect, diễn đàn sinh viên UIT. "
          "Đây là email tự động về tài khoản của bạn, vui lòng không trả lời.")


def _one_line(value: str | None) -> str:
    """User text must not be able to add lines that look like part of the email."""
    return " ".join((value or "").split())


def enqueue_moderation_email(db, user, template_id: str, *, post=None, reason: str | None = None) -> OutboxEvent | None:
    """Queue the email in the caller's Unit of Work; the outbox worker sends it later."""
    if user is None or user.status == "deleted":
        return None
    subject, opening, link_label, link_path = TEMPLATES[template_id]
    data = {"title": _one_line(post.title), "post_id": post.id} if post else {}
    parts = [f"Chào {_one_line(user.full_name)},", opening.format(**data)]
    if _one_line(reason):
        parts.append(f"Lý do: {_one_line(reason)}")
    if link_path:
        parts.append(f"{link_label}: {str(settings.frontend_url).rstrip('/')}{link_path.format(**data)}")
    parts.append(FOOTER)
    return enqueue_email(db, user.email, subject, "\n\n".join(parts))
