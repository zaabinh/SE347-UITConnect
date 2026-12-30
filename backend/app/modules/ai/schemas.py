from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class AIDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field(min_length=5, max_length=200)
    key_points: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=8)
    tone: Literal["neutral", "friendly", "academic"] = "neutral"
    language: Literal["vi", "en"] = "vi"


class SuggestedTag(BaseModel):
    id: int
    name: str
    slug: str


class AIDraftResponse(BaseModel):
    title: str = Field(min_length=5, max_length=255)
    content: str = Field(min_length=1, max_length=3000)
    suggested_tags: list[SuggestedTag] = Field(max_length=5)
    prompt_version: str


class AIModerationSuggestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Literal["vi", "en"] = "vi"


class AIModerationFlag(BaseModel):
    category: Literal["spam", "harassment", "hate_speech", "violence", "misinformation", "other"]
    quote: str | None = Field(max_length=500)
    explanation: str = Field(min_length=1, max_length=500)


class AIModerationSuggestionResponse(BaseModel):
    """Advice for an admin. It carries no approve or reject verdict on purpose."""

    summary: str = Field(min_length=1, max_length=1000)
    flags: list[AIModerationFlag] = Field(max_length=10)
    truncated: bool
    prompt_version: str
