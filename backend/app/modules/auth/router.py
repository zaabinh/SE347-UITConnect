from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.rate_limit import auth_rate_limit
from app.modules.auth.application import AuthApplicationService
from app.modules.auth.dependencies import (
    get_current_session_id, get_current_user, require_active_verified_user,
)
from app.modules.auth.schemas import (
    AuthSessionResponse, ChangePasswordRequest, CompleteProfileRequest, CurrentUserResponse,
    ForgotPasswordRequest, LoginRequest,
    LogoutRequest, MessageResponse, OAuthExchangeRequest, OAuthExchangeResponse,
    RefreshTokenRequest, RegisterRequest,
    PreferencesResponse, ResendVerificationRequest, ResetPasswordRequest, TokenResponse,
    UpdatePreferencesRequest, UserResponse,
    VerificationResponse, VerifyEmailRequest,
)
from app.modules.auth.service import is_profile_completed
from app.modules.users.models import User


router = APIRouter(prefix="/auth", tags=["Authentication"])
public_user_router = APIRouter(tags=["Users"])
profile_completion_router = APIRouter(tags=["Users"])


def parse_interest_tags(raw_tags: str | None) -> list[str]:
    if not raw_tags:
        return []
    return [tag for tag in [item.strip() for item in raw_tags.split(",")] if tag]


def build_current_user_response(user: User) -> CurrentUserIdentityResponse:
    return CurrentUserIdentityResponse(
        id=user.id, username=user.username, email=user.email, full_name=user.full_name,
        avatar_url=user.avatar_url, bio=user.bio, major=user.major,
        academic_year=user.academic_year, career_goal=user.career_goal,
        interest_tags=parse_interest_tags(user.interest_tags), role=user.role,
        status=user.status, provider=user.provider, is_verified=user.is_verified,
        profile_completed=is_profile_completed(user),
    )


def request_metadata(request: Request):
    return {
        "ip_address": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
    }


def create_session_tokens(user: User, request: Request, db: Session) -> TokenResponse:
    return AuthApplicationService(db).create_session_tokens(user, **request_metadata(request))


@router.post("/register", response_model=VerificationResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("register")),
):
    AuthApplicationService(db).register(payload)
    return VerificationResponse(message="Registration successful. Check your email to verify your account.")


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("login")),
):
    return AuthApplicationService(db).login(payload, **request_metadata(request))


@router.get("/google/login", status_code=307, response_class=RedirectResponse, operation_id="auth_google_login")
def google_login():
    return RedirectResponse(AuthApplicationService.google_login())


@router.get("/google/callback")
def google_callback(
    code: str,
    request: Request,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("google-callback")),
):
    return RedirectResponse(AuthApplicationService(db).google_callback(code, **request_metadata(request)))


@router.post("/google/exchange", response_model=OAuthExchangeResponse)
def exchange_google_callback(
    payload: OAuthExchangeRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("google-exchange")),
):
    return AuthApplicationService(db).exchange_google_callback(payload.code)


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    payload: RefreshTokenRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("refresh")),
):
    return AuthApplicationService(db).refresh(payload.refresh_token)


@router.post("/logout", response_model=MessageResponse)
def logout(
    payload: LogoutRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("logout")),
):
    AuthApplicationService(db).logout(payload.refresh_token)
    return Response(status_code=204)


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(require_active_verified_user),
    current_session_id: str | None = Depends(get_current_session_id),
    db: Session = Depends(get_db),
):
    AuthApplicationService(db).change_password(current_user, payload, current_session_id)
    return MessageResponse(message="Password changed successfully.")


@router.get("/sessions", response_model=list[AuthSessionResponse])
def list_sessions(
    current_user: User = Depends(require_active_verified_user),
    current_session_id: str | None = Depends(get_current_session_id),
    db: Session = Depends(get_db),
):
    return AuthApplicationService(db).list_sessions(current_user.id, current_session_id)


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
def revoke_session(
    session_id: str,
    current_user: User = Depends(require_active_verified_user),
    db: Session = Depends(get_db),
):
    AuthApplicationService(db).revoke_session(current_user.id, session_id)
    return MessageResponse(message="Session revoked successfully.")


@router.get("/preferences", response_model=PreferencesResponse)
def get_preferences(current_user: User = Depends(require_active_verified_user)):
    return AuthApplicationService.get_preferences(current_user)


@router.put("/preferences", response_model=PreferencesResponse)
def update_preferences(
    payload: UpdatePreferencesRequest,
    current_user: User = Depends(require_active_verified_user),
    db: Session = Depends(get_db),
):
    return AuthApplicationService(db).update_preferences(current_user, payload)


@router.post("/verify-email", response_model=MessageResponse)
def verify_email(
    payload: VerifyEmailRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("verify-email")),
):
    AuthApplicationService(db).verify_email(payload.token)
    return MessageResponse(message="Email verified successfully.")


@router.post("/resend-verification", response_model=VerificationResponse)
def resend_verification(
    payload: ResendVerificationRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("resend-verification")),
):
    AuthApplicationService(db).resend_verification(payload.email)
    return VerificationResponse(message="If the account requires verification, a new email has been sent.")


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("forgot-password")),
):
    AuthApplicationService(db).forgot_password(payload.email)
    return MessageResponse(message="If the email exists, a password reset email has been queued.")


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
    _rate_limit=Depends(auth_rate_limit("reset-password")),
):
    AuthApplicationService(db).reset_password(payload)
    return MessageResponse(message="Password has been reset successfully.")


@profile_completion_router.put("/users/me/profile-completion", response_model=CurrentUserIdentityResponse, operation_id="users_complete_profile")
def complete_profile(
    payload: CompleteProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return build_current_user_response(AuthApplicationService(db).complete_profile(current_user, payload))


@router.get("/me", response_model=CurrentUserIdentityResponse, operation_id="auth_me")
def get_me(current_user: User = Depends(get_current_user)):
    return build_current_user_response(current_user)


@public_user_router.get("/users/{user_id}", response_model=PublicUserSummary, operation_id="users_get_by_id")
def get_user_by_id(user_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return PublicUserSummary.model_validate(AuthApplicationService(db).get_user(user_id))
