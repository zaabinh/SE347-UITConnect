from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.schemas import ProblemDetails
from app.db.session import get_db
from app.modules.auth.dependencies import require_active_user, require_active_verified_user
from app.modules.media import application
from app.modules.media.schemas import (
    CreateUploadIntentRequest, MediaAccessUrlResponse, MediaDeletionResponse,
    MediaReadyResponse, MediaVerifyingResponse, UploadImageResponse, UploadIntentResponse,
)
from app.modules.users.models import User


router = APIRouter(prefix='/media', tags=['Media'])
Database = Annotated[Session, Depends(get_db)]
Member = Annotated[User, Depends(require_active_verified_user)]
STORAGE_ERRORS = {503: {'model': ProblemDetails, 'description': 'Media storage unavailable'}}


@router.post('/images', response_model=UploadImageResponse,
             status_code=status.HTTP_201_CREATED, operation_id='media_upload_image')
def upload_image(request: Request, file: Annotated[UploadFile, File()],
                 current_user: Annotated[User, Depends(require_active_user)]):
    return application.upload_image(file, str(request.base_url))


@router.post('/upload-intents', response_model=UploadIntentResponse, status_code=201,
             operation_id='media_create_upload_intent',
             responses={**STORAGE_ERRORS, 415: {'model': ProblemDetails}})
def create_upload_intent(payload: CreateUploadIntentRequest, db: Database, user: Member, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return application.create_intent(db, user, payload)


@router.put('/{media_id}/completion', response_model=MediaReadyResponse,
            operation_id='media_complete_upload', responses={
                **STORAGE_ERRORS, 202: {'model': MediaVerifyingResponse},
                410: {'model': ProblemDetails}, 415: {'model': ProblemDetails},
            })
def complete_upload(media_id: UUID, db: Database, user: Member):
    result = application.complete_upload(db, user, str(media_id))
    if isinstance(result, MediaVerifyingResponse):
        return JSONResponse(result.model_dump(mode='json'), status_code=202,
                            headers={'Retry-After': str(result.retry_after_seconds)})
    return result


@router.get('/{media_id}/access-url', response_model=MediaAccessUrlResponse,
            operation_id='media_get_access_url', responses=STORAGE_ERRORS)
def get_access_url(media_id: UUID, db: Database, user: Member, response: Response, post_id: int | None = None):
    response.headers['Cache-Control'] = 'private, no-store'
    return application.access_url(db, user, str(media_id), post_id)


@router.delete('/{media_id}', response_model=MediaDeletionResponse, status_code=202,
               operation_id='media_delete', responses={204: {'description': 'Already deleted'}})
def delete_media(media_id: UUID, db: Database, user: Member):
    result = application.delete_media(db, user, str(media_id))
    return result if result else Response(status_code=204)
