from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

_VALID_CONTENT_TYPES = {"explanation", "example", "key_points", "deep_dive"}
_VALID_STATUSES = {"not_started", "in_progress", "completed"}


class TopicContentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    topic_id: UUID
    content_type: str
    body: str | None
    created_at: datetime


class TopicDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: str | None
    order_index: int | None
    estimated_difficulty: str | None
    prerequisites: list[str] | None
    subtopics: list[str] | None
    status: str
    contents: list[TopicContentOut]


class TopicSummary(BaseModel):
    """Used for list endpoints — no content bodies, just a count."""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: str | None
    order_index: int | None
    estimated_difficulty: str | None
    prerequisites: list[str] | None
    subtopics: list[str] | None
    status: str
    content_count: int


class GenerateContentRequest(BaseModel):
    content_type: str = "explanation"

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, v: str) -> str:
        if v not in _VALID_CONTENT_TYPES:
            raise ValueError(f"content_type must be one of: {', '.join(sorted(_VALID_CONTENT_TYPES))}")
        return v


class AppendContentRequest(BaseModel):
    append_focus: str
    content_type: str = "deep_dive"

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, v: str) -> str:
        if v not in _VALID_CONTENT_TYPES:
            raise ValueError(f"content_type must be one of: {', '.join(sorted(_VALID_CONTENT_TYPES))}")
        return v


class StatusUpdate(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        if v not in _VALID_STATUSES:
            raise ValueError(f"status must be one of: {', '.join(sorted(_VALID_STATUSES))}")
        return v
