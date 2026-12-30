from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.schemas import UtcDateTime


class UploadImageResponse(BaseModel):
    url: str


class CreateUploadIntentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    purpose: Literal['post_cover']
    filename: str = Field(min_length=1, max_length=255)
    content_type: str
    size_bytes: int = Field(strict=True, ge=1)


class UploadTarget(BaseModel):
    method: Literal['PUT'] = 'PUT'
    url: str = Field(repr=False)
    headers: dict[str, str]
    expires_at: UtcDateTime
    max_size_bytes: int


class UploadIntentResponse(BaseModel):
    media_id: UUID
    status: Literal['pending'] = 'pending'
    upload: UploadTarget


class MediaReadyResponse(BaseModel):
    media_id: UUID
    status: Literal['ready'] = 'ready'
    content_type: str
    size_bytes: int
    width: int
    height: int


class MediaVerifyingResponse(BaseModel):
    media_id: UUID
    status: Literal['verifying'] = 'verifying'
    retry_after_seconds: int = 2


class MediaAccessUrlResponse(BaseModel):
    media_id: UUID
    url: str = Field(repr=False)
    expires_at: UtcDateTime


class MediaDeletionResponse(BaseModel):
    media_id: UUID
    status: Literal['deleting'] = 'deleting'
