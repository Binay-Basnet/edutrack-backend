from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class QuizQuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    topic_id: UUID
    question_type: str
    question_text: str | None
    options: list[str] | None
    correct_answer: str | None
    explanation: str | None
    order_index: int | None


class AnswerSubmission(BaseModel):
    question_id: UUID
    user_answer: str


class QuizAttemptCreate(BaseModel):
    answers: list[AnswerSubmission]


class AnswerDetail(BaseModel):
    question_id: UUID
    question_text: str | None = None
    question_type: str | None = None
    user_answer: str
    correct_answer: str | None = None
    explanation: str | None = None
    is_correct: bool


class QuizAttemptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    topic_id: UUID
    score: float | None
    total_questions: int | None
    correct_answers: int | None
    answers_detail: list[AnswerDetail]
    attempted_at: datetime


class QuizHistoryOut(BaseModel):
    attempts: list[QuizAttemptOut]
    best_score: float
    latest_score: float
    total_attempts: int
