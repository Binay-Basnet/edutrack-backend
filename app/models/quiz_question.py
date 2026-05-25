import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UUIDMixin

if TYPE_CHECKING:
    from app.models.topic import Topic


class QuizQuestion(UUIDMixin, Base):
    __tablename__ = "quiz_questions"

    topic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # mcq / short_answer / flashcard
    question_text: Mapped[str | None] = mapped_column(Text)
    options: Mapped[Any | None] = mapped_column(JSONB, nullable=True)  # nullable, MCQ only
    correct_answer: Mapped[str | None] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)
    order_index: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
        nullable=False,
    )

    topic: Mapped["Topic"] = relationship("Topic", back_populates="quiz_questions")
