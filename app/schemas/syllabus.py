from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator


class SyllabusCreate(BaseModel):
    title: str | None = None
    subject: str | None = None
    raw_text: str

    @field_validator("raw_text")
    @classmethod
    def raw_text_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("raw_text cannot be empty")
        return v


class TopicOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    description: str | None
    order_index: int | None
    estimated_difficulty: str | None
    prerequisites: list[str] | None
    subtopics: list[str] | None
    status: str


class SyllabusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    subject: str | None
    raw_text: str | None
    created_at: datetime
    topics: list[TopicOut]


class SyllabusSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    subject: str | None
    created_at: datetime
    topic_count: int
