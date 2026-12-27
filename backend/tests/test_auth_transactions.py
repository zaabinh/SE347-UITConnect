
import json
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from passlib.context import CryptContext
from sqlalchemy import create_engine, event, update
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.core.exceptions import ApplicationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.base import Base
from app.db.outbox import OutboxEvent
from app.db.uow import UnitOfWork
from app.modules.auth import application, email_service
from app.modules.auth.application import AuthApplicationService
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import (
    AuthCallbackCode,
    AuthSession,
    EmailVerificationToken,
    PasswordResetToken,
)
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    CompleteProfileRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UpdatePreferencesRequest,
    VerifyEmailRequest,
)
from app.modules.users.models import User


@compiles(UNIQUEIDENTIFIER, "sqlite")
def sqlite_identifier(type_, compiler, **kwargs):
    return "VARCHAR(36)"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            AuthSession.__table__,
            AuthCallbackCode.__table__,
            EmailVerificationToken.__table__,
            PasswordResetToken.__table__,
            OutboxEvent.__table__,
        ],
    )
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def expect_exception(exception_type, action, match=None):
    with pytest.raises(exception_type, match=match) as caught:
        action()
    return caught


def add_user(db, **values):
    user = User(
        username="student",
        email="student@example.com",
        full_name="Student",
        password_hash=hash_password("password123"),
        role="Student",
        status="active",
        provider="local",
        is_verified=True,
    )
    for key, value in values.items():
        setattr(user, key, value)

    with UnitOfWork(db):
        db.add(user)

    return user


def count_commits(db):
    commits = []
    event.listen(
        db,
        "after_commit",
        lambda session: commits.append(True),
    )
    return commits


def test_password_reset_token_and_email_commit_together(db, monkeypatch):
    user = add_user(db)
    commits = count_commits(db)

    monkeypatch.setattr(
        email_service,
        "send_email_message",
        lambda *args, **kwargs: pytest.fail("email sent in request"),
    )

    AuthApplicationService(db).forgot_password(user.email)

    token = db.query(PasswordResetToken).one()
    message = json.loads(db.query(OutboxEvent).one().payload)

    assert message["recipient"] == user.email
    assert token.token in message["body"]
    assert commits == [True]


def test_registration_creates_unverified_user_and_verification_email(
    db, monkeypatch
):
    monkeypatch.setattr(
        email_service,
        "send_email_message",
        lambda *args, **kwargs: pytest.fail("email sent in request"),
    )

    AuthApplicationService(db).register(
        RegisterRequest(
            username="new-user",
            email="new@example.com",
            password="password123",
            full_name="New User",
        )
    )

    user = db.query(User).one()
    token = db.query(EmailVerificationToken).one()
    message = json.loads(db.query(OutboxEvent).one().payload)

    assert user.is_verified is False
    assert token.token in message["body"]
    assert message["recipient"] == user.email


def test_verify_email_marks_user_verified_and_removes_tokens(db):
    user = add_user(db, is_verified=False)

    with UnitOfWork(db):
        db.add(
            EmailVerificationToken(
                user_id=user.id,
                token="verification-token",
                expires_at=datetime.utcnow() + timedelta(hours=1),
            )
        )

    AuthApplicationService(db).verify_email(
        VerifyEmailRequest(token="verification-token").token
    )

    assert db.query(User).one().is_verified is True
    assert db.query(EmailVerificationToken).count() == 0


def test_resend_verification_replaces_previous_token(db):
    user = add_user(db, is_verified=False)

    with UnitOfWork(db):
        db.add(
            EmailVerificationToken(
                user_id=user.id,
                token="previous-token",
                expires_at=datetime.utcnow() + timedelta(hours=1),
            )
        )

    AuthApplicationService(db).resend_verification(user.email)

    token = db.query(EmailVerificationToken).one()

    assert token.token != "previous-token"
    assert token.token in json.loads(
        db.query(OutboxEvent).one().payload
    )["body"]


def test_reset_password_updates_hash_marks_token_used_and_revokes_sessions(db):
    user = add_user(db)

    with UnitOfWork(db):
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token="reset-token-123",
                expires_at=datetime.utcnow() + timedelta(minutes=10),
            )
        )
        db.add(
            AuthSession(
                user_id=user.id,
                refresh_token="refresh-token",
                expires_at=datetime.utcnow() + timedelta(days=1),
            )
        )

    AuthApplicationService(db).reset_password(
        ResetPasswordRequest(
            token="reset-token-123",
            password="new-password",
        )
    )

    assert verify_password(
        "new-password",
        db.query(User).one().password_hash,
    )
    assert db.query(PasswordResetToken).one().used_at is not None
    assert db.query(AuthSession).count() == 0


def test_reset_password_rejects_expired_token(db):
    user = add_user(db)

    with UnitOfWork(db):
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token="expired-token-123",
                expires_at=datetime.utcnow() - timedelta(seconds=1),
            )
        )

    service = AuthApplicationService(db)
    payload = ResetPasswordRequest(
        token="expired-token-123",
        password="new-password",
    )

    expect_exception(
        ApplicationError,
        lambda: service.reset_password(payload),
        match="Reset token is invalid or expired",
    )

    assert verify_password(
        "password123",
        db.query(User).one().password_hash,
    )


def test_password_reset_enqueue_failure_restores_previous_token(
    db, monkeypatch
):
    user = add_user(db)

    with UnitOfWork(db):
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token="previous-token",
                expires_at=datetime.utcnow() + timedelta(minutes=10),
            )
        )

    def fail_enqueue(*args, **kwargs):
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr(
        application,
        "send_password_reset_email",
        fail_enqueue,
    )

    expect_exception(
        RuntimeError,
        lambda: AuthApplicationService(db).forgot_password(user.email),
        match="outbox unavailable",
    )

    assert [
        record.token
        for record in db.query(PasswordResetToken).all()
    ] == ["previous-token"]

    assert db.query(OutboxEvent).count() == 0


def test_password_reset_commit_failure_rolls_back_token_and_outbox(db):
    user = add_user(db)

    def fail_commit(session):
        session.flush()
        raise RuntimeError("commit failed")

    event.listen(db, "before_commit", fail_commit, once=True)

    expect_exception(
        RuntimeError,
        lambda: AuthApplicationService(db).forgot_password(user.email),
        match="commit failed",
    )

    assert db.query(PasswordResetToken).count() == 0
    assert db.query(OutboxEvent).count() == 0


def test_google_user_and_session_roll_back_together(db, monkeypatch):
    monkeypatch.setattr(
        application,
        "exchange_google_code",
        lambda code: {"access_token": "google-access"},
    )
    monkeypatch.setattr(
        application,
        "fetch_google_userinfo",
        lambda token: {"email": "new@example.com"},
    )

    def fail_commit(session):
        session.flush()
        assert session.query(User).count() == 1
        assert session.query(AuthSession).count() == 1
        raise RuntimeError("commit failed")

    event.listen(db, "before_commit", fail_commit, once=True)

    expect_exception(
        RuntimeError,
        lambda: AuthApplicationService(db).google_callback("code"),
        match="commit failed",
    )

    assert db.query(User).count() == 0
    assert db.query(AuthSession).count() == 0
    assert db.query(AuthCallbackCode).count() == 0


def test_google_callback_uses_one_time_code_without_tokens_in_url(
    db, monkeypatch
):
    monkeypatch.setattr(
        application,
        "exchange_google_code",
        lambda code: {"access_token": "google-access"},
    )
    monkeypatch.setattr(
        application,
        "fetch_google_userinfo",
        lambda token: {
            "email": "new@example.com",
            "name": "New Student",
        },
    )

    redirect = AuthApplicationService(db).google_callback("google-code")
    query = parse_qs(urlparse(redirect).query)

    assert set(query) == {"code"}
    assert len(query["code"][0]) >= 20
    assert "access_token" not in redirect
    assert "refresh_token" not in redirect

    response = AuthApplicationService(db).exchange_google_callback(
        query["code"][0]
    )

    assert response.next_path == "/complete-profile"
    assert decode_token(response.access_token)["type"] == "access"
    assert decode_token(response.refresh_token)["type"] == "refresh"

    service = AuthApplicationService(db)

    caught = expect_exception(
        ApplicationError,
        lambda: service.exchange_google_callback(query["code"][0]),
    )

    assert caught.value.status_code == 401


def test_login_persists_session_once(db):
    user = add_user(db)
    commits = count_commits(db)

    tokens = AuthApplicationService(db).login(
        LoginRequest(
            identifier=user.email,
            password="password123",
        )
    )

    assert db.query(AuthSession).one().refresh_token == tokens.refresh_token
    assert commits == [True]


def test_login_moves_an_older_password_hash_to_the_current_cost(db):
    # The library default cost, used before.
    old_hash = CryptContext(schemes=["argon2"], argon2__memory_cost=65536, argon2__time_cost=3,
                            argon2__parallelism=4).hash("password123")
    user = add_user(db, password_hash=old_hash)
    service = AuthApplicationService(db)

    with pytest.raises(ApplicationError):
        service.login(LoginRequest(identifier=user.email, password="wrong-password"))
    db.expire_all()
    assert user.password_hash == old_hash

    service.login(LoginRequest(identifier=user.email, password="password123"))
    db.expire_all()
    upgraded = user.password_hash
    assert "$m=19456,t=2,p=1$" in upgraded
    assert verify_password("password123", upgraded)

    db.query(AuthSession).delete()  # Tokens made in the same second are identical.
    db.commit()
    service.login(LoginRequest(identifier=user.email, password="password123"))
    db.expire_all()
    assert user.password_hash == upgraded


def test_password_hash_upgrade_keeps_a_password_reset_during_login(db, monkeypatch):
    old_hash = CryptContext(schemes=["argon2"], argon2__memory_cost=65536, argon2__time_cost=3,
                            argon2__parallelism=4).hash("password123")
    user = add_user(db, password_hash=old_hash)
    reset_hash = hash_password("new-password")
    upgrade = application.upgraded_password_hash

    def reset_meanwhile(user, password):
        new_hash = upgrade(user, password)
        db.execute(update(User).values(password_hash=reset_hash).execution_options(synchronize_session=False))
        return new_hash

    monkeypatch.setattr(application, "upgraded_password_hash", reset_meanwhile)
    AuthApplicationService(db).login(LoginRequest(identifier=user.email, password="password123"))
    db.expire_all()
    assert user.password_hash == reset_hash


def test_change_password_preserves_current_session_and_revokes_others(db):
    user = add_user(db)
    current_session_id = "11111111-1111-1111-1111-111111111111"
    other_session_id = "22222222-2222-2222-2222-222222222222"

    with UnitOfWork(db):
        db.add(
            AuthSession(
                id=current_session_id,
                user_id=user.id,
                refresh_token="current-refresh",
                expires_at=datetime.utcnow() + timedelta(days=1),
            )
        )
        db.add(
            AuthSession(
                id=other_session_id,
                user_id=user.id,
                refresh_token="other-refresh",
                expires_at=datetime.utcnow() + timedelta(days=1),
            )
        )

    AuthApplicationService(db).change_password(
        user,
        ChangePasswordRequest(
            current_password="password123",
            new_password="new-password",
        ),
        current_session_id,
    )

    assert verify_password(
        "new-password",
        db.query(User).one().password_hash,
    )
    assert [
        session.id
        for session in db.query(AuthSession).all()
    ] == [current_session_id]


def test_change_password_rejects_wrong_current_password(db):
    user = add_user(db)

    service = AuthApplicationService(db)
    payload = ChangePasswordRequest(
        current_password="wrong-password",
        new_password="new-password",
    )

    expect_exception(
        ApplicationError,
        lambda: service.change_password(user, payload, None),
        match="Invalid password",
    )

    assert verify_password(
        "password123",
        db.query(User).one().password_hash,
    )


def test_list_and_revoke_sessions(db):
    user = add_user(db)
    current_session_id = "33333333-3333-3333-3333-333333333333"
    revoked_session_id = "44444444-4444-4444-4444-444444444444"

    with UnitOfWork(db):
        db.add(
            AuthSession(
                id=current_session_id,
                user_id=user.id,
                refresh_token="current-refresh",
                ip_address="127.0.0.1",
                user_agent="Test Browser",
                expires_at=datetime.utcnow() + timedelta(days=1),
            )
        )
        db.add(
            AuthSession(
                id=revoked_session_id,
                user_id=user.id,
                refresh_token="revoked-refresh",
                expires_at=datetime.utcnow() + timedelta(days=1),
            )
        )

    sessions = AuthApplicationService(db).list_sessions(
        user.id,
        current_session_id,
    )

    assert [
        session.id for session in sessions
    ] == [revoked_session_id, current_session_id]
    assert sessions[1].is_current is True

    AuthApplicationService(db).revoke_session(
        user.id,
        revoked_session_id,
    )

    assert db.query(AuthSession).one().id == current_session_id


def test_revoked_session_immediately_rejects_access_token(db):
    user = add_user(db)
    session_id = "55555555-5555-5555-5555-555555555555"

    with UnitOfWork(db):
        db.add(
            AuthSession(
                id=session_id,
                user_id=user.id,
                refresh_token="current-refresh",
                expires_at=datetime.utcnow() + timedelta(days=1),
            )
        )

    access_token = create_access_token(
        user.id,
        user.email,
        user.role,
        session_id=session_id,
    )
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials=access_token,
    )

    assert get_current_user(credentials, db).id == user.id

    AuthApplicationService(db).revoke_session(user.id, session_id)

    caught = expect_exception(
        HTTPException,
        lambda: get_current_user(credentials, db),
    )

    assert caught.value.status_code == 401


def test_account_preferences_round_trip(db):
    user = add_user(db)

    preferences = AuthApplicationService(db).update_preferences(
        user,
        UpdatePreferencesRequest(
            email_notifications=False,
            post_notifications=True,
            recommendation_notifications=False,
        ),
    )

    assert preferences.model_dump() == {
        "email_notifications": False,
        "post_notifications": True,
        "recommendation_notifications": False,
    }

    assert (
        AuthApplicationService(db).get_preferences(user).model_dump()
        == preferences.model_dump()
    )


def test_login_rejects_unverified_user(db):
    user = add_user(db, is_verified=False)

    service = AuthApplicationService(db)
    payload = LoginRequest(
        identifier=user.email,
        password="password123",
    )

    caught = expect_exception(
        ApplicationError,
        lambda: service.login(payload),
    )

    assert caught.value.status_code == 403
    assert db.query(AuthSession).count() == 0


@pytest.mark.parametrize(
    "reason, status",
    [
        ("expired", 401),
        ("malformed", 401),
        ("wrong-type", 401),
        ("wrong-user", 401),
        ("missing-user", 401),
        ("deleted", 401),
        ("banned", 403),
    ],
)
def test_invalid_refresh_removes_session_before_rejection(
    db, reason, status
):
    user = add_user(
        db,
        status=reason if reason in ("deleted", "banned") else "active",
    )

    token, expires_at = create_refresh_token(user.id)

    if reason == "malformed":
        token = "malformed-refresh-token"
    elif reason == "wrong-type":
        token = create_access_token(user.id, user.email, user.role)
    elif reason == "wrong-user":
        token, expires_at = create_refresh_token(
            "00000000-0000-0000-0000-000000000002"
        )

    with UnitOfWork(db):
        db.add(
            AuthSession(
                user_id=(
                    "00000000-0000-0000-0000-000000000003"
                    if reason == "missing-user"
                    else user.id
                ),
                refresh_token=token,
                expires_at=(
                    datetime.utcnow() - timedelta(seconds=1)
                    if reason == "expired"
                    else expires_at.replace(tzinfo=None)
                ),
            )
        )

    # The JWT subject still needs to match the session for the missing-user branch.
    if reason == "missing-user":
        with UnitOfWork(db):
            record = db.query(AuthSession).one()
            token, _ = create_refresh_token(record.user_id)
            record.refresh_token = token

    commits = count_commits(db)
    service = AuthApplicationService(db)

    caught = expect_exception(
        ApplicationError,
        lambda: service.refresh(token),
    )

    assert caught.value.status_code == status
    assert db.query(AuthSession).count() == 0
    assert commits == [True]


def test_refresh_rotation_rejects_reused_token(db):
    user = add_user(db)
    token, expires_at = create_refresh_token(user.id)

    with UnitOfWork(db):
        db.add(
            AuthSession(
                user_id=user.id,
                refresh_token=token,
                expires_at=expires_at.replace(tzinfo=None),
            )
        )

    refreshed = AuthApplicationService(db).refresh(token)

    assert refreshed.refresh_token != token
    assert (
        db.query(AuthSession).one().refresh_token
        == refreshed.refresh_token
    )

    caught = expect_exception(
        ApplicationError,
        lambda: AuthApplicationService(db).refresh(token),
    )

    assert caught.value.status_code == 401
    assert (
        db.query(AuthSession).one().refresh_token
        == refreshed.refresh_token
    )


def test_concurrent_refresh_allows_only_one_rotation(tmp_path):
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'concurrent.db'}",
        connect_args={
            "check_same_thread": False,
            "timeout": 30,
        },
    )

    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            AuthSession.__table__,
        ],
    )

    user = User(
        username="student",
        email="student@example.com",
        full_name="Student",
        password_hash=hash_password("password123"),
        role="Student",
        status="active",
        provider="local",
        is_verified=True,
    )

    with Session(engine, expire_on_commit=False) as session:
        session.add(user)
        session.flush()

        token, expires_at = create_refresh_token(user.id)

        session.add(
            AuthSession(
                user_id=user.id,
                refresh_token=token,
                expires_at=expires_at.replace(tzinfo=None),
            )
        )

        session.commit()

    barrier = Barrier(2)

    def refresh():
        with Session(engine, expire_on_commit=False) as session:
            barrier.wait()

            try:
                return (
                    "success",
                    AuthApplicationService(session).refresh(token),
                )
            except ApplicationError as exc:
                return ("rejected", exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(refresh),
            executor.submit(refresh),
        ]
        results = [future.result() for future in futures]

    assert sorted(
        result[0] for result in results
    ) == ["rejected", "success"]

    assert [
        result[1]
        for result in results
        if result[0] == "rejected"
    ] == [401]

    successful = next(
        result[1]
        for result in results
        if result[0] == "success"
    )

    with Session(engine) as session:
        assert (
            session.query(AuthSession).one().refresh_token
            == successful.refresh_token
        )

    engine.dispose()


def test_profile_update_accepts_authentication_read_transaction(db):
    user = add_user(db)
    db.expire_all()

    current_user = db.query(User).filter(User.id == user.id).one()

    assert db.in_transaction()

    commits = count_commits(db)

    AuthApplicationService(db).complete_profile(
        current_user,
        CompleteProfileRequest(
            username="updated",
            full_name="Updated Student",
        ),
    )

    assert db.query(User).one().username == "updated"
    assert commits == [True]
