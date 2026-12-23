"""Versioned realtime event envelopes shared by API and WebSocket clients."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class RealtimeEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    event_id: str
    event: str
    sent_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    data: dict[str, Any]


def notification_event(notification) -> dict[str, Any]:
    return RealtimeEvent(
        event_id=f"notification:{notification.id}",
        event="notification.created",
        data={
            "notification": {
                "id": notification.id,
                "user_id": notification.user_id,
                "actor_id": notification.actor_id,
                "type": notification.type,
                "title": notification.title,
                "message": notification.message,
                "is_read": notification.is_read,
                "post_id": notification.post_id,
                "comment_id": notification.comment_id,
                "report_id": notification.report_id,
                "created_at": notification.created_at,
            }
        },
    ).model_dump(mode="json")


def user_state_event(event: str, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    return RealtimeEvent(
        event_id=f"{event}:{user_id}:{uuid4()}",
        event=event,
        data=data,
    ).model_dump(mode="json")
