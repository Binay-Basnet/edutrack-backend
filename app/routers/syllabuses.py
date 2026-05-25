import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.syllabus import Syllabus
from app.models.topic import Topic
from app.schemas.syllabus import SyllabusCreate, SyllabusOut, SyllabusSummary
from app.services import llm

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/syllabuses", tags=["syllabuses"])


async def _get_syllabus_or_404(syllabus_id: uuid.UUID, session: AsyncSession) -> Syllabus:
    result = await session.execute(
        select(Syllabus)
        .options(selectinload(Syllabus.topics))
        .where(Syllabus.id == syllabus_id)
    )
    syllabus = result.scalar_one_or_none()
    print("--> syllabus",syllabus)
    if not syllabus:
        raise HTTPException(status_code=404, detail="Syllabus not found")
    return syllabus


@router.post("", response_model=SyllabusOut, status_code=201)
async def create_syllabus(
    body: SyllabusCreate,
    session: AsyncSession = Depends(get_db),
) -> Syllabus:
    # Parse topics via LLM (handles 503/422 itself)
    print("hello")
    parsed_topics = await llm.parse_syllabus_to_topics(body.raw_text)
    print("--->",parsed_topics)

    # Extract title from LLM if caller didn't supply one
    title = body.title or await llm.extract_title(body.raw_text)

    try:
        syllabus = Syllabus(title=title, subject=body.subject, raw_text=body.raw_text)
        session.add(syllabus)
        await session.flush()  # materialise syllabus.id before creating topics

        topics = [
            Topic(
                syllabus_id=syllabus.id,
                title=t.get("title", "Untitled"),
                description=t.get("description"),
                order_index=t.get("order_index"),
                estimated_difficulty=t.get("estimated_difficulty"),
                prerequisites=t.get("prerequisites") or [],
                subtopics=t.get("subtopics") or [],
            )
            for t in parsed_topics
        ]
        session.add_all(topics)
        await session.commit()
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.error("DB error creating syllabus: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while saving syllabus")

    return await _get_syllabus_or_404(syllabus.id, session)


@router.get("", response_model=list[SyllabusSummary])
async def list_syllabuses(session: AsyncSession = Depends(get_db)) -> list[SyllabusSummary]:
    result = await session.execute(
        select(Syllabus).options(selectinload(Syllabus.topics))
    )
    syllabuses = result.scalars().all()
    return [
        SyllabusSummary(
            id=s.id,
            title=s.title,
            subject=s.subject,
            created_at=s.created_at,
            topic_count=len(s.topics),
        )
        for s in syllabuses
    ]


@router.get("/{syllabus_id}", response_model=SyllabusOut)
async def get_syllabus(
    syllabus_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> Syllabus:
    return await _get_syllabus_or_404(syllabus_id, session)


@router.delete("/{syllabus_id}", status_code=204)
async def delete_syllabus(
    syllabus_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> None:
    syllabus = await _get_syllabus_or_404(syllabus_id, session)
    try:
        await session.delete(syllabus)
        await session.commit()
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.error("DB error deleting syllabus %s: %s", syllabus_id, exc)
        raise HTTPException(status_code=500, detail="Database error while deleting syllabus")
