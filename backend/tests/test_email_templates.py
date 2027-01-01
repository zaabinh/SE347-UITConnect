import re
from html import unescape

import pytest

from app.modules.notifications.email_templates import MAX_NAME_LENGTH, TEMPLATES, render_email

URL = "https://uitconnect.example/verify-email?token=fake-token&source=test"
DATA = {"full_name": "Nguyễn Minh Anh", "action_url": URL, "expires_in": "24 giờ"}


@pytest.mark.parametrize(("template_id", "subject", "heading", "action_label", "expires_in"), [
    ("auth_verify_v1", "Xác minh email tài khoản UITConnect", "Xác minh email của bạn", "Xác minh email", "24 giờ"),
    ("auth_reset_v1", "Đặt lại mật khẩu UITConnect", "Đặt lại mật khẩu của bạn", "Đặt lại mật khẩu", "30 phút"),
])
def test_html_and_text_carry_the_same_content(template_id, subject, heading, action_label, expires_in):
    email = render_email(template_id, {**DATA, "expires_in": expires_in})
    html = unescape(email.html_body).replace("\u00a0", " ")

    assert email.subject == subject
    assert re.findall(r'href="([^"]*)"', html) == [URL, URL]
    assert f"<strong>{expires_in}</strong>" in html
    assert f"hết hạn sau {expires_in}." in html  # preheader
    assert f"{action_label}:\n{URL}\n" in email.text_body
    assert f"Liên kết hết hạn sau {expires_in}." in email.text_body
    assert "Nút không hoạt động?" not in email.text_body
    template = TEMPLATES[template_id]
    for content in (heading, "Chào Nguyễn Minh Anh,", template["message"], template["expiry_note"],
                    template["ignore_note"], "UITConnect, diễn đàn sinh viên UIT."):
        assert content in html
        assert content in email.text_body
    assert len(email.html_body.encode()) < 100_000


def test_full_name_cannot_inject_html_or_lines():
    email = render_email("auth_verify_v1", {**DATA, "full_name": 'A <script>"x"</script>\r\n& B\u2028C\u202e'})

    assert "<script" not in email.html_body
    assert "Chào A &lt;script&gt;&#34;x&#34;&lt;/script&gt; &amp; B C," in email.html_body
    assert 'Chào A <script>"x"</script> & B C,\n' in email.text_body
    assert "script" not in email.subject


def test_long_full_name_is_shortened():
    email = render_email("auth_reset_v1", {**DATA, "full_name": "a" * 255})

    greeting = f"Chào {'a' * (MAX_NAME_LENGTH - 1)}…,"
    assert greeting in email.html_body
    assert greeting in email.text_body


@pytest.mark.parametrize("logo", [{}, {"logo_url": ""}, {"logo_url": None}])
def test_without_logo_there_is_no_image(logo):
    html = render_email("auth_verify_v1", {**DATA, **logo}).html_body

    assert "<img" not in html
    assert ">UITConnect</td>" in html


def test_logo_url_is_rendered_and_escaped():
    html = render_email("auth_verify_v1", {**DATA, "logo_url": 'https://cdn.example/logo.png?a="b'}).html_body

    assert html.count("<img") == 1
    assert 'src="https://cdn.example/logo.png?a=&#34;b"' in html


def test_unknown_template_is_rejected():
    with pytest.raises(ValueError, match="Unknown email template"):
        render_email("missing_v1", DATA)


@pytest.mark.parametrize("field", ["full_name", "action_url", "expires_in"])
@pytest.mark.parametrize("value", [None, " "])
def test_missing_data_is_rejected(field, value):
    with pytest.raises(ValueError, match=field):
        render_email("auth_verify_v1", {**DATA, field: value})
    with pytest.raises(ValueError, match=field):
        render_email("auth_verify_v1", {key: item for key, item in DATA.items() if key != field})


@pytest.mark.parametrize("url", [
    "javascript:alert('fake-token')", "/verify-email?token=fake-token", "https://",
    "https://uitconnect.example/?token=fake-token\nX",
])
def test_unsafe_action_url_is_rejected_without_leaking_it(url):
    with pytest.raises(ValueError, match="action_url") as error:
        render_email("auth_verify_v1", {**DATA, "action_url": url})
    assert "fake-token" not in str(error.value)
