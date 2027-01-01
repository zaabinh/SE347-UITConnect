"""Render transactional emails. Pure functions: no sending, no database, no network, no logging.

The rendered result contains a secret link, so callers must not log it either.
To add an email, add its text to TEMPLATES; the HTML layout is shared.
"""

import re
import unicodedata
from dataclasses import dataclass

from jinja2 import Environment, PackageLoader

FOOTER = ("UITConnect, diễn đàn sinh viên UIT. "
          "Đây là email tự động về tài khoản của bạn, vui lòng không trả lời.")
MAX_NAME_LENGTH = 60

# Subjects never contain user text, so a name cannot be used to spoof an email.
TEMPLATES = {
    "auth_verify_v1": {
        "subject": "Xác minh email tài khoản UITConnect",
        "preheader": "Liên kết xác minh hết hạn sau {expires_in}.",
        "heading": "Xác minh email của bạn",
        "message": ("Bạn vừa đăng ký UITConnect bằng địa chỉ này. "
                    "Bấm nút bên dưới để xác nhận đây là email của bạn."),
        "action_label": "Xác minh email",
        "expiry_note": "Nếu bạn yêu cầu gửi lại, chỉ liên kết trong email mới nhất còn dùng được.",
        "ignore_note": ("Bạn không đăng ký UITConnect? Hãy bỏ qua email này. "
                        "Tài khoản sẽ không được xác minh nếu không ai mở liên kết."),
    },
    "auth_reset_v1": {
        "subject": "Đặt lại mật khẩu UITConnect",
        "preheader": "Liên kết đặt lại mật khẩu hết hạn sau {expires_in}.",
        "heading": "Đặt lại mật khẩu của bạn",
        "message": ("Chúng tôi nhận được yêu cầu đặt lại mật khẩu cho tài khoản này. "
                    "Bấm nút bên dưới để chọn mật khẩu mới."),
        "action_label": "Đặt lại mật khẩu",
        "expiry_note": ("Liên kết chỉ dùng được một lần. "
                        "Sau khi đổi mật khẩu, bạn sẽ cần đăng nhập lại trên mọi thiết bị."),
        "ignore_note": "Bạn không yêu cầu việc này? Hãy bỏ qua email. Mật khẩu hiện tại vẫn được giữ nguyên.",
    },
}

_environment = Environment(
    loader=PackageLoader("app.modules.notifications"), autoescape=True, trim_blocks=True, lstrip_blocks=True,
)


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    html_body: str
    text_body: str


def _display_name(value: str) -> str:
    """One short line: a name must not add lines, hidden characters or a long message to the email."""
    name = " ".join(value.split())
    name = "".join(char for char in name if not unicodedata.category(char).startswith("C"))
    return name if len(name) <= MAX_NAME_LENGTH else name[:MAX_NAME_LENGTH - 1].rstrip() + "…"


def render_email(template_id: str, data: dict) -> RenderedEmail:
    """Render subject, HTML and plain text, or raise ValueError rather than return an incomplete email.

    Required data: full_name, action_url, expires_in (display text such as "24 giờ"). Optional: logo_url.
    Error messages name the field only, because action_url contains a token.
    """
    if template_id not in TEMPLATES:
        raise ValueError(f"Unknown email template: {template_id}")
    for field in ("full_name", "action_url", "expires_in"):
        if not isinstance(data.get(field), str) or not data[field].strip():
            raise ValueError(f"Email template {template_id} requires {field}")
    action_url, expires_in = data["action_url"], data["expires_in"]
    if not re.fullmatch(r"https?://[^\s/]\S*", action_url):
        raise ValueError("action_url must be an http or https URL")

    template = TEMPLATES[template_id]
    greeting = f"Chào {_display_name(data['full_name'])},"
    html_body = _environment.get_template("email_layout.html").render(
        template,
        preheader=template["preheader"].format(expires_in=expires_in),
        greeting=greeting,
        action_url=action_url,
        expires_in=expires_in,
        logo_url=data.get("logo_url"),
        footer=FOOTER,
    )
    text_body = "\n\n".join((
        template["heading"],
        greeting,
        template["message"],
        f"{template['action_label']}:\n{action_url}",
        f"Liên kết hết hạn sau {expires_in}. {template['expiry_note']}",
        template["ignore_note"],
        FOOTER,
    )) + "\n"
    return RenderedEmail(template["subject"], html_body, text_body)
