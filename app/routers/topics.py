import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.syllabus import Syllabus
from app.models.topic import Topic
from app.models.topic_content import TopicContent
from app.schemas.syllabus import TopicOut
from app.schemas.topic import (
    AppendContentRequest,
    GenerateContentRequest,
    StatusUpdate,
    TopicContentOut,
    TopicDetailOut,
    TopicSummary,
)
from app.services import llm

logger = logging.getLogger(__name__)

router = APIRouter(tags=["topics"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_topic_or_404(topic_id: uuid.UUID, session: AsyncSession) -> Topic:
    result = await session.execute(select(Topic).where(Topic.id == topic_id))
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    return topic


async def _get_topic_with_contents(topic_id: uuid.UUID, session: AsyncSession) -> Topic:
    result = await session.execute(
        select(Topic)
        .options(selectinload(Topic.contents))
        .where(Topic.id == topic_id)
    )
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    return topic


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/topics/{topic_id}", response_model=TopicDetailOut)
async def get_topic(
    topic_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> TopicDetailOut:
    topic = await _get_topic_with_contents(topic_id, session)

    if topic.status == "not_started":
        try:
            topic.status = "in_progress"
            await session.commit()
        except SQLAlchemyError as exc:
            await session.rollback()
            logger.error("Failed to update topic status: %s", exc)

    topic.contents.sort(key=lambda c: c.created_at)
    return topic


@router.post("/topics/{topic_id}/generate-content", response_model=TopicContentOut, status_code=201)
async def generate_content(
    topic_id: uuid.UUID,
    body: GenerateContentRequest,
    session: AsyncSession = Depends(get_db),
) -> TopicContent:
    topic = await _get_topic_or_404(topic_id, session)

    # 409 if this content_type already exists for this topic
    existing = await session.execute(
        select(TopicContent).where(
            TopicContent.topic_id == topic_id,
            TopicContent.content_type == body.content_type,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=409,
            detail=f"Content of type '{body.content_type}' already exists for this topic. "
                   "Use /append-content to add more.",
        )

    result = await llm.generate_topic_content(
        topic_title=topic.title,
        topic_description=topic.description or "",
        content_type=body.content_type,
    )

    try:
        content = TopicContent(
            topic_id=topic_id,
            content_type=body.content_type,
            body=result["body"],
            generation_prompt=result["generation_prompt"],
        )
        session.add(content)
        await session.commit()
        await session.refresh(content)
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.error("DB error saving generated content: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while saving content")

    return content


@router.post("/topics/{topic_id}/append-content", response_model=TopicContentOut, status_code=201)
async def append_content(
    topic_id: uuid.UUID,
    body: AppendContentRequest,
    session: AsyncSession = Depends(get_db),
) -> TopicContent:
    topic = await _get_topic_with_contents(topic_id, session)

    # Build a summary from the first existing content piece (any type)
    existing_summary = ""
    if topic.contents:
        first_body = sorted(topic.contents, key=lambda c: c.created_at)[0].body or ""
        existing_summary = first_body[:500]

    result = await llm.append_topic_content(
        topic_title=topic.title,
        existing_content_summary=existing_summary,
        append_focus=body.append_focus,
    )

    try:
        content = TopicContent(
            topic_id=topic_id,
            content_type=body.content_type,
            body=result["body"],
            generation_prompt=result["generation_prompt"],
        )
        session.add(content)
        await session.commit()
        await session.refresh(content)
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.error("DB error saving appended content: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while saving content")

    return content


@router.patch("/topics/{topic_id}/status", response_model=TopicOut)
async def update_status(
    topic_id: uuid.UUID,
    body: StatusUpdate,
    session: AsyncSession = Depends(get_db),
) -> Topic:
    topic = await _get_topic_or_404(topic_id, session)
    try:
        topic.status = body.status
        await session.commit()
        await session.refresh(topic)
    except SQLAlchemyError as exc:
        await session.rollback()
        logger.error("DB error updating topic status: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while updating status")
    return topic


@router.get("/syllabuses/{syllabus_id}/topics", response_model=list[TopicSummary])
async def list_syllabus_topics(
    syllabus_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> list[TopicSummary]:
    # Confirm syllabus exists
    syllabus_exists = await session.execute(
        select(Syllabus.id).where(Syllabus.id == syllabus_id)
    )
    if not syllabus_exists.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Syllabus not found")

    # Topics + content count via LEFT JOIN — no content bodies loaded
    rows = await session.execute(
        select(Topic, func.count(TopicContent.id).label("content_count"))
        .outerjoin(TopicContent, TopicContent.topic_id == Topic.id)
        .where(Topic.syllabus_id == syllabus_id)
        .group_by(Topic.id)
        .order_by(Topic.order_index)
    )

    return [
        TopicSummary(
            id=topic.id,
            title=topic.title,
            description=topic.description,
            order_index=topic.order_index,
            estimated_difficulty=topic.estimated_difficulty,
            prerequisites=topic.prerequisites,
            subtopics=topic.subtopics,
            status=topic.status,
            content_count=count,
        )
        for topic, count in rows.all()
    ]
