from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.schemas import ProblemDetails
from app.db.session import get_db
from app.modules.ai import application
from app.modules.ai.schemas import AIDraftRequest, AIDraftResponse
from app.modules.auth.dependencies import require_active_verified_user
from app.modules.users.models import User

router = APIRouter(prefix="/ai", tags=["AI"])


@router.post("/drafts", response_model=AIDraftResponse, operation_id="ai_generate_draft", responses={
    429: {"model": ProblemDetails, "description": "Daily AI quota exceeded", "headers": {
        "Retry-After": {"description": "Seconds until the quota resets at 00:00 UTC",
                        "schema": {"type": "integer", "minimum": 1}}}},
    503: {"model": ProblemDetails, "description": "AI temporarily unavailable"},
})
async def generate_draft(
    payload: AIDraftRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_active_verified_user),
):
    state = request.app.state
    return await application.generate_draft(
        payload,
        settings=state.settings,
        client=getattr(state, "ai_client", None),
        limiter=getattr(state, "ai_limiter", None),
        db=db,
        current_user=current_user,
    )
