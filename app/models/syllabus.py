from typing import TYPE_CHECKING, List

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.models.topic import Topic


class Syllabus(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "syllabuses"

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_text: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(String(255))

    topics: Mapped[List["Topic"]] = relationship(
        "Topic", back_populates="syllabus", cascade="all, delete-orphan"
    )
