from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from app.core.schemas import UtcDateTime
from app.modules.notifications.domain import OPTIONAL_TYPES

OptionalType = Literal[tuple(OPTIONAL_TYPES)]


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str
    actor_id: str | None
    type: str
    title: str
    message: str | None
    is_read: bool
    post_id: int | None
    comment_id: int | None
    report_id: int | None
    created_at: UtcDateTime


class UnreadCountResponse(BaseModel):
    unread_count: int


class MarkAllReadResponse(BaseModel):
    updated_count: int


class NotificationPreferenceItem(BaseModel):
    type: OptionalType
    in_app: bool


class NotificationPreferencesResponse(BaseModel):
    items: list[NotificationPreferenceItem]


class NotificationPreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    type: OptionalType
    in_app: StrictBool


class NotificationPreferencesUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    items: list[NotificationPreferenceUpdate] = Field(min_length=1, max_length=len(OPTIONAL_TYPES))

    @field_validator('items')
    @classmethod
    def reject_repeated_types(cls, items):
        if len({item.type for item in items}) != len(items):
            raise ValueError('Each notification type may appear only once.')
        return items
