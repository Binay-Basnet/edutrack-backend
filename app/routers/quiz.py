import logging
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.quiz_attempt import QuizAttempt
from app.models.quiz_question import QuizQuestion
from app.models.topic import Topic
from app.models.topic_content import TopicContent
from app.schemas.quiz import (
    AnswerDetail,
    QuizAttemptCreate,
    QuizAttemptOut,
    QuizHistoryOut,
    QuizQuestionOut,
)
from app.services import llm

logger = logging.getLogger(__name__)

router = APIRouter(tags=["quiz"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_topic_or_404(topic_id: uuid.UUID, session: AsyncSession) -> Topic:
    result = await session.execute(select(Topic).where(Topic.id == topic_id))
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    return topic


def _score_answer(question_type: str, user_answer: str, correct_answer: str) -> bool:
    ua = user_answer.strip()
    ca = (correct_answer or "").strip()

    if question_type == "mcq":
        # Accept "A", "A.", "A. Some option text" — extract just the letter
        m = re.match(r'^([A-Da-d])[.)]?\s*', ua)
        user_letter = m.group(1).upper() if m else ua.upper()
        return user_letter == ca.strip().upper()
    else:
        # short_answer / flashcard: exact OR correct_answer contained in user_answer
        return ua.lower() == ca.lower() or ca.lower() in ua.lower()


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/topics/{topic_id}/quiz", response_model=list[QuizQuestionOut])
async def get_quiz(
    topic_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> list[QuizQuestionOut]:
    await _get_topic_or_404(topic_id, session)

    result = await session.execute(
        select(QuizQuestion)
        .where(QuizQuestion.topic_id == topic_id)
        .order_by(QuizQuestion.order_index)
    )
    questions = result.scalars().all()

    if not questions:
        raise HTTPException(
            status_code=404,
            detail=f"Quiz not generated yet. Call POST /api/topics/{topic_id}/quiz/generate first.",
        )

    # Return questions without spoiling answers
    return [
        QuizQuestionOut(
            id=q.id,
            topic_id=q.topic_id,
            question_type=q.question_type,
            question_text=q.question_text,
            options=q.options,
            correct_answer=None,
            explanation=None,
            order_index=q.order_index,
        )
        for q in questions
    ]


@router.post("/topics/{topic_id}/quiz/generate", response_model=list[QuizQuestionOut], status_code=201)
async def generate_quiz(
    topic_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> list[QuizQuestion]:
    topic = await _get_topic_or_404(topic_id, session)

    # 409 if quiz already exists
    existing = await session.execute(
        select(QuizQuestion.id).where(QuizQuestion.topic_id == topic_id).limit(1)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Quiz already exists for this topic.")

    # 400 if no content to base the quiz on
    contents_result = await session.execute(
        select(TopicContent)
        .where(TopicContent.topic_id == topic_id)
        .order_by(TopicContent.created_at)
    )
    contents = contents_result.scalars().all()
    if not contents:
        raise HTTPException(
            status_code=400,
            detail="Generate topic content first before creating a quiz.",
        )

    content_body = "\n\n".join(c.body or "" for c in contents if c.body)

    parsed = await llm.generate_quiz_questions(
        topic_title=topic.title,
        topic_description=topic.description or "",
        content_body=content_body,
    )

    try:
        questions = [
            QuizQuestion(
                topic_id=topic_id,
                question_type=q.get("question_type", "short_answer"),
                question_text=q.get("question_text"),
                options=q.get("options"),
                correct_answer=q.get("correct_answer"),
                explanation=q.get("explanation"),
                order_index=q.get("order_index", i + 1),
            )
            for i, q in enumerate(parsed)
        ]
        session.add_all(questions)
        await session.commit()
        for q in questions:
            await session.refresh(q)
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.error("DB error saving quiz questions: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while saving quiz")

    return questions


@router.post("/topics/{topic_id}/quiz/attempt", response_model=QuizAttemptOut, status_code=201)
async def submit_attempt(
    topic_id: uuid.UUID,
    body: QuizAttemptCreate,
    session: AsyncSession = Depends(get_db),
) -> QuizAttempt:
    await _get_topic_or_404(topic_id, session)

    # Load all referenced questions in one query
    question_ids = [a.question_id for a in body.answers]
    result = await session.execute(
        select(QuizQuestion).where(QuizQuestion.id.in_(question_ids))
    )
    questions_by_id: dict[uuid.UUID, QuizQuestion] = {
        q.id: q for q in result.scalars().all()
    }

    # Validate every submitted question_id exists
    for qid in question_ids:
        if qid not in questions_by_id:
            raise HTTPException(
                status_code=404,
                detail=f"Question {qid} not found.",
            )

    # Score each answer and build answers_detail
    correct_count = 0
    answers_detail: list[dict] = []

    for submission in body.answers:
        q = questions_by_id[submission.question_id]
        is_correct = _score_answer(
            question_type=q.question_type,
            user_answer=submission.user_answer,
            correct_answer=q.correct_answer or "",
        )
        if is_correct:
            correct_count += 1

        answers_detail.append({
            "question_id": str(submission.question_id),
            "question_text": q.question_text,
            "question_type": q.question_type,
            "user_answer": submission.user_answer,
            "correct_answer": q.correct_answer,
            "explanation": q.explanation,
            "is_correct": is_correct,
        })

    total = len(body.answers)
    score = correct_count / total if total > 0 else 0.0

    try:
        attempt = QuizAttempt(
            topic_id=topic_id,
            score=score,
            total_questions=total,
            correct_answers=correct_count,
            answers_detail=answers_detail,
        )
        session.add(attempt)
        await session.commit()
        await session.refresh(attempt)
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.error("DB error saving quiz attempt: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while saving attempt")

    return attempt


@router.get("/topics/{topic_id}/quiz/attempts", response_model=QuizHistoryOut)
async def get_attempt_history(
    topic_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> QuizHistoryOut:
    await _get_topic_or_404(topic_id, session)

    result = await session.execute(
        select(QuizAttempt)
        .where(QuizAttempt.topic_id == topic_id)
        .order_by(QuizAttempt.attempted_at.desc())
    )
    attempts = result.scalars().all()

    if not attempts:
        return QuizHistoryOut(
            attempts=[],
            best_score=0.0,
            latest_score=0.0,
            total_attempts=0,
        )

    scores = [a.score or 0.0 for a in attempts]
    return QuizHistoryOut(
        attempts=attempts,
        best_score=max(scores),
        latest_score=scores[0],  # already ordered desc
        total_attempts=len(attempts),
    )


@router.get("/topics/{topic_id}/quiz/attempts/{attempt_id}", response_model=QuizAttemptOut)
async def get_attempt(
    topic_id: uuid.UUID,
    attempt_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> QuizAttempt:
    await _get_topic_or_404(topic_id, session)

    result = await session.execute(
        select(QuizAttempt).where(
            QuizAttempt.id == attempt_id,
            QuizAttempt.topic_id == topic_id,
        )
    )
    attempt = result.scalar_one_or_none()
    if not attempt:
        raise HTTPException(status_code=404, detail="Attempt not found")
    return attempt
