from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

# OWASP's minimum Argon2id cost. The library default needs about 7 times more CPU, which took
# 1.5 seconds per login on the small production instance.
pwd_context = CryptContext(
    schemes=["argon2"], deprecated="auto",
    argon2__memory_cost=19456, argon2__time_cost=2, argon2__parallelism=1,
)


def hash_password(password: str) -> str:
    """Hash password with argon2."""
    return pwd_context.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Verify password against argon2 hash."""
    return pwd_context.verify(password, hashed)


def password_needs_rehash(hashed: str) -> bool:
    """True for a hash made with other cost settings than the current ones."""
    return pwd_context.needs_update(hashed)


def _create_token(data: dict[str, Any], expires_delta: timedelta) -> str:
    payload = data.copy()
    expire = datetime.now(timezone.utc) + expires_delta
    payload.update({"exp": expire})
    return jwt.encode(payload, settings.jwt_secret_key.get_secret_value(), algorithm=settings.jwt_algorithm)


def create_access_token(user_id: str, email: str, role: str, session_id: str | None = None) -> str:
    payload = {
            "sub": str(user_id),
            "email": email,
            "role": role,
            "type": "access",
        }
    if session_id:
        payload["sid"] = str(session_id)
    return _create_token(
        payload,
        timedelta(minutes=settings.access_token_expire_minutes),
    )


def create_refresh_token(user_id: str) -> tuple[str, datetime]:
    expires_at = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    token = _create_token(
        {
            "sub": str(user_id),
            "type": "refresh",
            "jti": str(uuid4()),
        },
        timedelta(days=settings.refresh_token_expire_days),
    )
    return token, expires_at


def decode_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, settings.jwt_secret_key.get_secret_value(), algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise ValueError("Invalid or expired token.") from exc
