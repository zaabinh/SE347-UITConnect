from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app.core.schemas import UtcDateTime


class CreateTagRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class UpdateTagRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=100)


class TagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    created_at: UtcDateTime


TagCreate = CreateTagRequest
TagUpdate = UpdateTagRequest


class TagSuggestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=255)
    content: str = Field(max_length=1500)
    selected_tags: list[str] = Field(default_factory=list)
    limit: int = Field(default=5, ge=1, le=10)


class TagSuggestion(BaseModel):
    id: int
    name: str
    slug: str
    reason: Literal["keyword_match", "semantic_match", "interest_match", "popular"]


class TagSuggestionResponse(BaseModel):
    items: list[TagSuggestion]
