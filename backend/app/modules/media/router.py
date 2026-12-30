"""HTTP routes for media, and the public address that serves avatars."""

import os
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from app.core.exceptions import ApplicationError
from app.core.schemas import ProblemDetails
from app.db.session import get_db, release_read_session
from app.modules.auth.dependencies import require_active_user, require_active_verified_user
from app.modules.media import application
from app.modules.media.schemas import (
    CreateUploadIntentRequest, MediaAccessUrlResponse, MediaDeletionResponse,
    MediaReadyResponse, MediaVerifyingResponse, UploadImageResponse, UploadIntentResponse,
)
from app.modules.media.storage import AVATAR_CACHE_CONTROL
from app.modules.users.models import User


router = APIRouter(prefix='/media', tags=['Media'])
Database = Annotated[Session, Depends(get_db)]
Member = Annotated[User, Depends(require_active_verified_user)]
STORAGE_ERRORS = {503: {'model': ProblemDetails, 'description': 'Media storage unavailable'}}


@router.post('/images', response_model=UploadImageResponse,
             status_code=status.HTTP_201_CREATED, operation_id='media_upload_image')
def upload_image(request: Request, file: Annotated[UploadFile, File()], db: Database,
                 current_user: Annotated[User, Depends(require_active_user)]):
    """Upload an avatar. Users who have not completed their profile need it too."""
    release_read_session(db)  # Do not hold a database connection during image and R2 work.
    return application.upload_image(file, str(request.base_url))


def serve_upload(filename: str, request: Request) -> Response:
    """GET/HEAD /uploads/{filename}: an existing local file first, then an avatar from R2.

    There is no sign-in: <img> tags and the Next.js image optimizer cannot send a token.
    """
    headers = {'Cache-Control': AVATAR_CACHE_CONTROL, 'X-Content-Type-Options': 'nosniff'}
    # One plain name with one extension: no path separator, "..", drive name or control character.
    if re.fullmatch(r'[A-Za-z0-9_-]{1,64}\.[A-Za-z0-9]{1,5}', filename):
        path = os.path.join(request.app.state.settings.upload_dir, filename)
        if os.path.isfile(path):
            return FileResponse(path, headers=headers)
    try:
        data = application.read_avatar(filename)
    except ApplicationError as exc:
        exc.headers = {'Cache-Control': 'no-store'}
        raise
    return Response(data, media_type='image/png' if filename.endswith('.png') else 'image/jpeg', headers=headers)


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
