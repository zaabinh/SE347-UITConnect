
"""Auth rules, independent of HTTP and persistence. Each `require_*` raises when its rule fails."""

from datetime import datetime, timezone

from app.core.exceptions import ApplicationError
from app.core.security import decode_token, hash_password, password_needs_rehash, verify_password


def utc_now():
    """Current time in UTC without time zone, the form the database stores."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def require_available_user(user, *, missing_status=404):
    """Only an active account may sign in, refresh or change its credentials."""
    if not user or user.status.lower() == "deleted":
        raise ApplicationError(missing_status, "User not found.")

    if user.status.lower() == "banned":
        raise ApplicationError(403, "User is banned")

    if user.status.lower() != "active":
        raise ApplicationError(403, "User account is inactive.")


def require_credentials(user, password):
    """Sign-in rules. The account's state is revealed only to someone who knows the password.

    A missing account and a wrong password get the same answer after the same amount of work, so
    a caller cannot find out which emails are registered.
    """
    exists = user is not None and user.status.lower() != "deleted"

    if not verify_password(password, user.password_hash if exists else None):
        raise ApplicationError(401, "Incorrect email, username or password.")

    require_available_user(user)

    if not user.is_verified:
        raise ApplicationError(403, "Email address is not verified.", "EMAIL_NOT_VERIFIED")


def require_current_password(user, password):
    """Confirm a signed-in user. Not 401: clients answer that by refreshing and trying again."""
    if not verify_password(password, user.password_hash):
        raise ApplicationError(400, "Current password is incorrect.")


def upgraded_password_hash(user, password):
    """New hash for a correct password stored with an older cost, or None when it is current."""
    return hash_password(password) if password_needs_rehash(user.password_hash) else None


def should_reset_password(user):
    """Decide silently: an error here would tell the caller that the account exists."""
    return user is not None and user.status.lower() == "active"


def require_public_user(user):
    if not user or user.status != "active":
        raise ApplicationError(404, "User not found.")


def require_refresh_session(session, token):
    if not session:
        raise ApplicationError(401, "Refresh token not found.")

    if session.expires_at < utc_now():
        raise ApplicationError(401, "Refresh token expired.")

    try:
        payload = decode_token(token)
    except ValueError as exc:
        raise ApplicationError(401, str(exc)) from exc

    if (
        payload.get("type") != "refresh"
        or str(session.user_id) != str(payload.get("sub"))
    ):
        raise ApplicationError(401, "Refresh token is invalid.")


def require_callback_code(record, now):
    if (
        not record
        or record.used_at is not None
        or record.expires_at < now
    ):
        raise ApplicationError(
            401,
            "OAuth callback code is invalid or expired.",
        )


def require_verification_token(record):
    if (
        not record
        or record.expires_at < utc_now()
    ):
        raise ApplicationError(
            400,
            "Verification token is invalid or expired.",
        )


def require_session(record):
    if not record:
        raise ApplicationError(404, "Session not found.")
