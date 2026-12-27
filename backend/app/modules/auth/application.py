
"""Auth use cases. Each one owns its transaction and works with rules from domain.py."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.config import settings
from app.core.exceptions import ApplicationError
from app.core.realtime import access_changed
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
)
from app.db.uow import UnitOfWork
from app.modules.auth.domain import (
    require_available_user,
    require_callback_code,
    require_credentials,
    require_current_password,
    require_public_user,
    require_refresh_session,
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
from app.modules.users.models import User

# Two browser tabs may refresh with the same token at the same moment. Within this time after a
# rotation the late one is only rejected; later, reuse means that the token was copied.
REUSE_GRACE = timedelta(seconds=30)


class AuthApplicationService:
    def __init__(self, db):
        self.db = db
        self.repository = AuthRepository(db)

    @staticmethod
    def _utc_now():
        return datetime.now(timezone.utc).replace(tzinfo=None)

    def _create_session(self, user, ip_address, user_agent):
        """Store a new session. Return its ID and its refresh token, which cannot be read back."""
        session_id = str(uuid4())
        refresh_token, expires_at = create_refresh_token(user.id, session_id)
        self.repository.add(AuthSession(
            id=session_id,
            user_id=user.id,
            refresh_token=hash_token(refresh_token),
            ip_address=ip_address,
            user_agent=user_agent,
            expires_at=expires_at.replace(tzinfo=None),
        ))
        self.repository.flush()
        return session_id, refresh_token

    def _end_session(self, session):
        """Delete a session. Its open realtime connections close once this is committed."""
        access_changed(self.db, "user", session.user_id)
        self.repository.delete(session)

    @staticmethod
    def _tokens(user, session_id, refresh_token):
        """The answer to every successful sign-in or refresh."""
        return TokenResponse(
            access_token=create_access_token(user.id, user.email, user.role, session_id),
            refresh_token=refresh_token,
            expires_in=settings.access_token_expire_minutes * 60,
        )

    def create_session_tokens(self, user, ip_address=None, user_agent=None):
        with UnitOfWork(self.db):
            tokens = self._tokens(user, *self._create_session(user, ip_address, user_agent))
        return tokens

    def register(self, payload):
        """[OUTBOX 5/7: producer] Save the unverified user, the token and its email in one commit."""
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

                send_verification_email(self.db, user, create_email_verification_token(self.db, user))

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
            require_credentials(user, payload.password)
            new_hash = upgraded_password_hash(user, payload.password)
            if new_hash:
                self.repository.replace_password_hash(user.id, user.password_hash, new_hash)
            tokens = self._tokens(user, *self._create_session(user, ip_address, user_agent))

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

            # The URL carries only a one-time code. The exchange issues the first usable tokens.
            session_id, _ = self._create_session(user, ip_address, user_agent)

            completed = is_profile_completed(user)
            callback_code = token_urlsafe(32)

            self.repository.add(
                AuthCallbackCode(
                    code_hash=sha256(
                        callback_code.encode()
                    ).hexdigest(),
                    session_id=session_id,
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

            refresh_token, expires_at = create_refresh_token(user.id, session.id)
            session.refresh_token = hash_token(refresh_token)
            session.expires_at = expires_at.replace(tzinfo=None)
            tokens = self._tokens(user, session.id, refresh_token)

            response = OAuthExchangeResponse(
                **tokens.model_dump(),
                next_path=record.next_path,
            )

        return response

    def refresh(self, token):
        """Exchange a refresh token for a new pair. Each refresh token works once."""
        # Raised after the `with` block, so that deleting a rejected session is still committed.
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
                    self._revoke_reused(token)

            else:
                new_token, expires_at = create_refresh_token(user.id, session.id)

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
                    tokens = self._tokens(user, session.id, new_token)

        if rejection:
            raise rejection

        return tokens

    def _revoke_reused(self, token):
        """End the session of a refresh token that was already exchanged.

        Either the user or a thief holds the newer token. They cannot be told apart, so both must
        sign in again. The signature check stops anyone from ending a session with a made-up token.
        """
        try:
            payload = decode_token(token)
        except ValueError:
            return
        if payload.get("type") != "refresh" or not payload.get("sid"):
            return
        session = self.repository.find_session_by_id(payload["sid"], payload.get("sub"))
        if not session:
            return
        # Every rotation sets the expiry to "now + lifetime", so this is when it last happened.
        rotated_at = session.expires_at - timedelta(days=settings.refresh_token_expire_days)
        if self._utc_now() - rotated_at > REUSE_GRACE:
            self._end_session(session)

    def logout(self, token):
        with UnitOfWork(self.db):
            session = self.repository.find_session(token)

            if session:
                self._end_session(session)

    def list_sessions(self, user_id, current_session_id):
        """Devices where the user is signed in, newest first."""
        sessions = self.repository.list_user_sessions(
            user_id,
            self._utc_now(),
        )

        return [
            AuthSessionResponse(
                id=session.id.lower(),  # SQL Server may return upper case.
                ip_address=session.ip_address,
                user_agent=session.user_agent,
                created_at=session.created_at,
                expires_at=session.expires_at,
                is_current=session.id.lower() == current_session_id,
            )
            for session in sessions
        ]

    def revoke_session(self, user_id, session_id):
        """Sign out one device of this user. Its access token stops working at once."""
        with UnitOfWork(self.db):
            session = self.repository.find_session_by_id(
                session_id,
                user_id,
            )
            require_session(session)
            self._end_session(session)

    def change_password(self, user, payload, current_session_id):
        """Set a new password, sign out the other devices and cancel any pending reset link."""
        with UnitOfWork(self.db):
            require_current_password(user, payload.current_password)
            user.password_hash = hash_password(payload.new_password)

            self.repository.delete_unused_reset_tokens(user.id)
            self.repository.delete_other_user_sessions(
                user.id,
                current_session_id,
            )
            access_changed(self.db, "user", user.id)

    def verify_email(self, token):
        """Confirm the address and delete the token, so the link works once."""
        with UnitOfWork(self.db):
            record = self.repository.find_verification_token(token)
            require_verification_token(record)

            user = self.repository.find_user(record.user_id)
            require_available_user(user)

            user.is_verified = True
            self.repository.delete_verification_tokens(user.id)

    def resend_verification(self, email):
        """[OUTBOX 5/7: producer] Queue a new link, or do nothing without telling the caller."""
        with UnitOfWork(self.db):
            user = self.repository.find_email(email.lower().strip())

            if (
                not user
                or user.is_verified
                or user.status.lower() != "active"
            ):
                return

            send_verification_email(self.db, user, create_email_verification_token(self.db, user))

    def forgot_password(self, email):
        """[OUTBOX 5/7: producer] Save the reset token and its email event in one commit."""
        with UnitOfWork(self.db):
            user = self.repository.find_email(email.lower().strip())

            if not should_reset_password(user):
                return

            send_password_reset_email(self.db, user, create_password_reset_token(self.db, user))

    def reset_password(self, payload):
        """Set a new password with an emailed token and sign out every device."""
        with UnitOfWork(self.db):
            user_id = self.repository.consume_reset_token(payload.token, self._utc_now())
            if not user_id:
                raise ApplicationError(400, "Reset token is invalid or expired.")

            # A rejection below rolls back, so the token stays usable.
            user = self.repository.find_user(user_id)
            require_available_user(user)

            user.password_hash = hash_password(payload.password)
            self.repository.delete_user_sessions(user.id)
            access_changed(self.db, "user", user.id)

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
