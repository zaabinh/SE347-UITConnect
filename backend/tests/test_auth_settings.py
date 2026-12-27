import io
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from unittest.mock import Mock

from app.core.config import settings
from app.core.security import decode_token
from app.modules.auth import email_service
from app.modules.auth.router import create_session_tokens, refresh_token
from app.modules.auth.dependencies import require_active_user, require_active_verified_user
from app.modules.auth.schemas import RefreshTokenRequest


def test_session_and_refresh_use_validated_token_settings():
    user = SimpleNamespace(id="user-id", email="user@example.com", role="Student", status="active")
    request = SimpleNamespace(client=None, headers={})
    db = Mock()
    db.info = {}
    tokens = create_session_tokens(user, request, db)
    assert tokens.expires_in == settings.access_token_expire_minutes * 60
    assert decode_token(tokens.access_token)["sub"] == user.id
    assert decode_token(tokens.refresh_token)["type"] == "refresh"

    session = db.add.call_args.args[0]
    db.execute.return_value.rowcount = 1
    db.query.return_value.filter.return_value.first.side_effect = [session, user]
    refreshed = refresh_token(RefreshTokenRequest(refresh_token=tokens.refresh_token), db)
    assert refreshed.expires_in == tokens.expires_in
    assert decode_token(refreshed.access_token)["type"] == "access"
    assert refreshed.refresh_token != tokens.refresh_token
    assert decode_token(refreshed.refresh_token)["jti"] != decode_token(tokens.refresh_token)["jti"]


def test_resend_email_provider_request(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self):
            return io.StringIO('{"id":"email-id"}')

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(email_service, "settings", SimpleNamespace(
        resend_api_key=SecretStr("test-api-key"), mail_from="UITConnect <sender@example.com>",
    ))
    monkeypatch.setattr(email_service, "urlopen", fake_urlopen)

    email_service.send_email_message(
        "recipient@example.com", "Subject", "Body", idempotency_key="event-id",
    )

    request = captured["request"]
    assert captured["timeout"] == 20
    assert request.full_url == "https://api.resend.com/emails"
    assert request.get_header("Authorization") == "Bearer test-api-key"
    assert request.get_header("Idempotency-key") == "event-id"
    assert json.loads(request.data) == {
        "from": "UITConnect <sender@example.com>",
        "to": ["recipient@example.com"],
        "subject": "Subject",
        "text": "Body",
    }


@pytest.mark.parametrize("overrides, status, detail", [
    ({ "status": "inactive" }, 403, "User account is inactive."),
    ({ "is_verified": False }, 403, "Email address is not verified."),
    ({ "username": None }, 403, "Please complete your profile"),
])
def test_active_verified_permission_rejects_unqualified_users(overrides, status, detail):
    user = SimpleNamespace(
        status="active", is_verified=True, username="student", role="Student",
    )
    for key, value in overrides.items():
        setattr(user, key, value)

    with pytest.raises(HTTPException) as caught:
        require_active_verified_user(user)

    assert caught.value.status_code == status
    assert caught.value.detail == detail


def test_active_verified_permission_accepts_qualified_user():
    user = SimpleNamespace(
        status="active", is_verified=True, username="student", role="Student",
    )
    assert require_active_verified_user(user) is user


def test_active_permission_allows_incomplete_profile():
    user = SimpleNamespace(
        status="active", is_verified=True, username="", role="Student",
    )
    assert require_active_user(user) is user
