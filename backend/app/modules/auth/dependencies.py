
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.users.models import User
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import is_profile_completed
from app.core.security import decode_token


bearer_scheme = HTTPBearer(auto_error=False)


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """The user behind a valid access token whose session still exists.

    Account state comes from the database on every request, never from the token, so a ban, a
    logout or a revoked session takes effect at once.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )

    try:
        payload = decode_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token.",
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload.",
        )

    repository = AuthRepository(db)
    user = repository.find_user(str(user_id))

    if not user or user.status.lower() == "deleted":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )

    if user.status.lower() == "banned":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is banned",
        )

    # Tokens from before sessions were checked have no "sid". Clients refresh after this 401.
    session_id = payload.get("sid")
    session = repository.find_session_by_id(str(session_id), str(user_id)) if session_id else None
    if not session or session.expires_at < utc_now():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is no longer active.",
        )

    return user


def get_current_session_id(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> str | None:
    """The session of this request's token. Use it together with get_current_user, which validates it."""
    if credentials is None:
        return None

    try:
        payload = decode_token(credentials.credentials)
    except ValueError:
        return None

    session_id = payload.get("sid")
    return str(session_id) if session_id else None


def require_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.status.lower() != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive.",
        )
    return current_user


def require_verified_user(
    current_user: User = Depends(require_active_user),
) -> User:
    if not current_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email address is not verified.",
        )
    return current_user


def require_profile_completed_user(
    current_user: User = Depends(require_active_user),
) -> User:
    if not is_profile_completed(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please complete your profile",
        )
    return current_user


def require_active_verified_user(
    current_user: User = Depends(require_verified_user),
) -> User:
    active_user = require_active_user(current_user)
    verified_user = require_verified_user(active_user)
    return require_profile_completed_user(verified_user)


def require_role(*roles: str):
    normalized_roles = {role.lower() for role in roles}

    def role_dependency(
        current_user: User = Depends(require_active_verified_user),
    ) -> User:
        if current_user.role.lower() not in normalized_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource.",
            )

        return current_user

    return role_dependency
