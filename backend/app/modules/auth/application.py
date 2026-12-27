
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
)
from app.db.uow import UnitOfWork
from app.modules.auth.domain import (
    require_available_user,
    require_callback_code,
    require_password,
    require_public_user,
    require_refresh_session,
    require_reset_token,
    require_session,
    require_verification_token,
    should_reset_password,
    upgraded_password_hash,
)
from app.modules.auth.google_oauth_service import (
    build_google_auth_url,
    exchange_google_code,
    fetch_google_userinfo,
)
from app.modules.auth.models import AuthCallbackCode, AuthSession
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import (
    AuthSessionResponse,
    OAuthExchangeResponse,
    PreferencesResponse,
    TokenResponse,
)
from app.modules.auth.service import (
    create_email_verification_token,
    create_google_user,
    create_password_reset_token,
    is_profile_completed,
    send_password_reset_email,
    send_verification_email,
)
from app.modules.users.domain import parse_preferences, serialize_preferences
from app.modules.users.models import User


class AuthApplicationService:
    def __init__(self, db):
        self.db = db
        self.repository = AuthRepository(db)

    @staticmethod
    def _utc_now():
        return datetime.now(timezone.utc).replace(tzinfo=None)

    def _session_tokens(self, user, ip_address, user_agent):
        refresh_token, expires_at = create_refresh_token(user.id)
        session = AuthSession(
            id=str(uuid4()),
            user_id=user.id,
            refresh_token=refresh_token,
            ip_address=ip_address,
            user_agent=user_agent,
            expires_at=expires_at.replace(tzinfo=None),
        )
        self.repository.add(session)
        self.repository.flush()

        access_token = create_access_token(
            user.id,
            user.email,
            user.role,
            session_id=session.id,
        )

        return self._token_response(access_token, refresh_token)

    @staticmethod
    def _token_response(access_token, refresh_token):
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=settings.access_token_expire_minutes * 60,
        )

    def create_session_tokens(self, user, ip_address=None, user_agent=None):
        with UnitOfWork(self.db):
            tokens = self._session_tokens(user, ip_address, user_agent)
        return tokens

    def register(self, payload):
        email = payload.email.lower().strip()
        username = payload.username.strip().lower()

        try:
            with UnitOfWork(self.db):
                existing = self.repository.registration_conflict(
                    email,
                    username,
                )

                if existing:
                    detail = (
                        "Email already exists."
                        if existing.email == email
                        else "Username already exists."
                    )
                    raise ApplicationError(400, detail)

                self.repository.add(
                    User(
                        username=username,
                        email=email,
                        password_hash=hash_password(payload.password),
                        full_name=payload.full_name.strip(),
                        role="Student",
                        status="active",
                        provider="local",
                        is_verified=False,
                    )
                )

                self.repository.flush()
                user = self.repository.find_email(email)

                token = create_email_verification_token(self.db, user)
                send_verification_email(self.db, user, token.token)

        except IntegrityError as exc:
            raise ApplicationError(
                400,
                "Registration conflicts with an existing user.",
            ) from exc
        except SQLAlchemyError as exc:
            raise ApplicationError(
                500,
                "Database error during registration.",
            ) from exc

    def login(self, payload, ip_address=None, user_agent=None):
        with UnitOfWork(self.db):
            user = self.repository.find_identifier(
                payload.identifier.lower().strip()
            )
            require_password(user, payload.password)
            new_hash = upgraded_password_hash(user, payload.password)
            if new_hash:
                self.repository.replace_password_hash(user.id, user.password_hash, new_hash)
            tokens = self._session_tokens(user, ip_address, user_agent)

        return tokens

    @staticmethod
    def google_login():
        return build_google_auth_url()

    def google_callback(self, code, ip_address=None, user_agent=None):
        google_tokens = exchange_google_code(code)
        google_user = fetch_google_userinfo(
            google_tokens["access_token"]
        )

        email = google_user.get("email", "").lower().strip()

        if not email:
            raise ApplicationError(
                400,
                "Google account did not provide an email.",
            )

        with UnitOfWork(self.db):
            user = self.repository.find_email(email)

            if not user:
                user = create_google_user(
                    email=email,
                    full_name=(
                        google_user.get("name")
                        or email.split("@", 1)[0]
                    ).strip(),
                    avatar_url=google_user.get("picture"),
                )
                self.repository.add(user)
                self.repository.flush()

            require_available_user(user)

            tokens = self._session_tokens(
                user,
                ip_address,
                user_agent,
            )

            completed = is_profile_completed(user)
            callback_code = token_urlsafe(32)
            session = self.repository.find_session(tokens.refresh_token)

            self.repository.add(
                AuthCallbackCode(
                    code_hash=sha256(
                        callback_code.encode()
                    ).hexdigest(),
                    session_id=session.id,
                    user_id=user.id,
                    next_path=(
                        "/feed"
                        if completed
                        else "/complete-profile"
                    ),
                    expires_at=self._utc_now() + timedelta(minutes=5),
                )
            )

        return (
            f"{str(settings.frontend_url).rstrip('/')}"
            f"/auth/callback?code={callback_code}"
        )

    def exchange_google_callback(self, code):
        code_hash = sha256(code.encode()).hexdigest()
        now = self._utc_now()

        with UnitOfWork(self.db):
            record = self.repository.find_callback_code(code_hash)
            require_callback_code(record, now)

            if not self.repository.consume_callback_code(
                code_hash,
                now,
            ):
                raise ApplicationError(
                    401,
                    "OAuth callback code was already used.",
                )

            session = self.repository.find_session_by_id(
                record.session_id,
                record.user_id,
            )
            require_session(session)

            user = self.repository.find_user(record.user_id)
            require_available_user(user, missing_status=401)

            tokens = self._token_response(
                create_access_token(
                    user.id,
                    user.email,
                    user.role,
                    session_id=session.id,
                ),
                session.refresh_token,
            )

            response = OAuthExchangeResponse(
                **tokens.model_dump(),
                next_path=record.next_path,
            )

        return response

    def refresh(self, token):
        rejection = None

        with UnitOfWork(self.db):
            session = self.repository.find_session(token)

            try:
                require_refresh_session(session, token)
                user = self.repository.find_user(session.user_id)
                require_available_user(user, missing_status=401)

            except ApplicationError as exc:
                rejection = exc

                if session:
                    self.repository.delete(session)

            else:
                new_token, expires_at = create_refresh_token(user.id)

                if not self.repository.rotate_session(
                    session.id,
                    session.user_id,
                    token,
                    new_token,
                    expires_at.replace(tzinfo=None),
                ):
                    rejection = ApplicationError(
                        401,
                        "Refresh token was already used.",
                    )
                else:
                    tokens = self._token_response(
                        create_access_token(
                            user.id,
                            user.email,
                            user.role,
                            session_id=session.id,
                        ),
                        new_token,
                    )

        if rejection:
            raise rejection

        return tokens

    def logout(self, token):
        with UnitOfWork(self.db):
            session = self.repository.find_session(token)

            if session:
                self.repository.delete(session)

    def list_sessions(self, user_id, current_session_id):
        sessions = self.repository.list_user_sessions(
            user_id,
            self._utc_now(),
        )

        return [
            AuthSessionResponse(
                id=session.id,
                ip_address=session.ip_address,
                user_agent=session.user_agent,
                created_at=session.created_at,
                expires_at=session.expires_at,
                is_current=session.id == current_session_id,
            )
            for session in sessions
        ]

    def revoke_session(self, user_id, session_id):
        with UnitOfWork(self.db):
            session = self.repository.find_session_by_id(
                session_id,
                user_id,
            )
            require_session(session)
            self.repository.delete(session)

    def change_password(self, user, payload, current_session_id):
        with UnitOfWork(self.db):
            require_password(user, payload.current_password)
            user.password_hash = hash_password(payload.new_password)

            self.repository.delete_other_user_sessions(
                user.id,
                current_session_id,
            )

    @staticmethod
    def get_preferences(user):
        return PreferencesResponse(
            **parse_preferences(user.preferences)
        )

    def update_preferences(self, user, payload):
        with UnitOfWork(self.db):
            user.preferences = serialize_preferences(
                payload.model_dump()
            )
            self.repository.flush()
            self.repository.refresh(user)

        return PreferencesResponse(
            **parse_preferences(user.preferences)
        )

    def verify_email(self, token):
        with UnitOfWork(self.db):
            record = self.repository.find_verification_token(token)
            require_verification_token(record)

            user = self.repository.find_user(record.user_id)
            require_available_user(user)

            user.is_verified = True
            self.repository.delete_verification_tokens(user.id)

    def resend_verification(self, email):
        with UnitOfWork(self.db):
            user = self.repository.find_email(email.lower().strip())

            if (
                not user
                or user.is_verified
                or user.status.lower() != "active"
            ):
                return

            token = create_email_verification_token(self.db, user)
            send_verification_email(self.db, user, token.token)

    def forgot_password(self, email):
        """[OUTBOX 5/7: producer] Save the reset token and its email event in one commit."""
        with UnitOfWork(self.db):
            user = self.repository.find_email(email.lower().strip())

            if not should_reset_password(user):
                return

            token = create_password_reset_token(self.db, user)
            send_password_reset_email(self.db, user, token.token)

    def reset_password(self, payload):
        with UnitOfWork(self.db):
            record = self.repository.find_reset_token(payload.token)
            require_reset_token(record)

            user = self.repository.find_user(record.user_id)
            require_available_user(user)

            user.password_hash = hash_password(payload.password)
            record.used_at = self._utc_now()

            self.repository.delete_user_sessions(user.id)

    def complete_profile(self, user, payload):
        with UnitOfWork(self.db):
            require_available_user(user)

            username = payload.username.strip().lower()

            if self.repository.username_taken(username, user.id):
                raise ApplicationError(
                    400,
                    "Username already exists.",
                )

            user.username = username
            user.full_name = payload.full_name.strip()

            for field in (
                "avatar_url",
                "bio",
                "major",
                "academic_year",
                "career_goal",
            ):
                value = getattr(payload, field)

                if value:
                    setattr(user, field, value.strip())

            user.interest_tags = ",".join(
                dict.fromkeys(
                    tag.strip().lower()
                    for tag in payload.interest_tags
                    if tag.strip()
                )
            ) or user.interest_tags

            self.repository.flush()
            self.repository.refresh(user)

        return user

    def get_user(self, user_id):
        user = self.repository.find_user(user_id)
        require_public_user(user)
        return user
