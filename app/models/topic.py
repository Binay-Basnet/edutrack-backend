import uuid
from typing import TYPE_CHECKING, List

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.syllabus import Syllabus
    from app.models.topic_content import TopicContent
    from app.models.quiz_question import QuizQuestion
    from app.models.quiz_attempt import QuizAttempt


class Topic(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "topics"

    syllabus_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("syllabuses.id", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    order_index: Mapped[int | None] = mapped_column(Integer)
    estimated_difficulty: Mapped[str | None] = mapped_column(
        String(50)
    )  # beginner / intermediate / advanced
    prerequisites: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    subtopics: Mapped[list[str] | None] = mapped_column(ARRAY(String))
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default="not_started"
    )  # not_started / in_progress / completed

    syllabus: Mapped["Syllabus"] = relationship("Syllabus", back_populates="topics")
    contents: Mapped[List["TopicContent"]] = relationship(
        "TopicContent", back_populates="topic", cascade="all, delete-orphan"
    )
    quiz_questions: Mapped[List["QuizQuestion"]] = relationship(
        "QuizQuestion", back_populates="topic", cascade="all, delete-orphan"
    )
    quiz_attempts: Mapped[List["QuizAttempt"]] = relationship(
        "QuizAttempt", back_populates="topic", cascade="all, delete-orphan"
    )
