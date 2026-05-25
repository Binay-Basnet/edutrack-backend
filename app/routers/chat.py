import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models.chat_message import ChatMessage
from app.models.chat_session import ChatSession
from app.models.syllabus import Syllabus
from app.models.topic import Topic
from app.schemas.chat import (
    ChatMessageOut,
    ChatReplyOut,
    ChatSendMessage,
    ChatSessionCreate,
    ChatSessionOut,
    ChatSessionWithMessages,
)
from app.services import llm

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_topic_or_404(topic_id: uuid.UUID, session: AsyncSession) -> Topic:
    result = await session.execute(
        select(Topic).where(Topic.id == topic_id)
    )
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    return topic


async def _get_session_or_404(session_db_id: uuid.UUID, db: AsyncSession) -> ChatSession:
    result = await db.execute(
        select(ChatSession)
        .where(ChatSession.id == session_db_id)
        .options(selectinload(ChatSession.messages))
    )
    chat_session = result.scalar_one_or_none()
    if not chat_session:
        raise HTTPException(status_code=404, detail="Chat session not found")
    return chat_session


def _infer_message_type(user_content: str, last_assistant_type: str | None) -> str:
    """Determine what type to tag the assistant's reply as."""
    if llm._is_quiz_request(user_content):
        return "quiz_problem"
    if last_assistant_type == "quiz_problem":
        return "quiz_eval"
    return "chat"


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/chat/sessions", response_model=ChatSessionOut, status_code=201)
async def create_session(
    body: ChatSessionCreate,
    db: AsyncSession = Depends(get_db),
) -> ChatSession:
    """
    Create a new chat session for a topic.
    If a session already exists for this (topic_id, session_id) pair, return it.
    """
    await _get_topic_or_404(body.topic_id, db)

    # Return existing session if present so the frontend can re-use it
    existing = await db.execute(
        select(ChatSession).where(
            ChatSession.topic_id == body.topic_id,
            ChatSession.session_id == body.session_id,
        )
    )
    chat_session = existing.scalar_one_or_none()
    if chat_session:
        return chat_session

    try:
        chat_session = ChatSession(topic_id=body.topic_id, session_id=body.session_id)
        db.add(chat_session)
        await db.commit()
        await db.refresh(chat_session)
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error("DB error creating chat session: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while creating chat session")

    return chat_session


@router.get("/chat/sessions/{session_db_id}/messages", response_model=ChatSessionWithMessages)
async def get_messages(
    session_db_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> ChatSession:
    """Return the full chat history for a session."""
    return await _get_session_or_404(session_db_id, db)


@router.post("/chat/sessions/{session_db_id}/message", response_model=ChatReplyOut, status_code=201)
async def send_message(
    session_db_id: uuid.UUID,
    body: ChatSendMessage,
    db: AsyncSession = Depends(get_db),
) -> ChatReplyOut:
    """Send a user message and get the tutor's reply."""
    chat_session = await _get_session_or_404(session_db_id, db)

    # Load topic + syllabus for context
    topic_result = await db.execute(
        select(Topic).where(Topic.id == chat_session.topic_id)
    )
    topic = topic_result.scalar_one()

    syllabus_result = await db.execute(
        select(Syllabus).where(Syllabus.id == topic.syllabus_id)
    )
    syllabus = syllabus_result.scalar_one()

    # Build history for the LLM (oldest first, only role + content)
    history = [
        {"role": m.role, "content": m.content}
        for m in chat_session.messages
    ]
    history.append({"role": "user", "content": body.content})

    # Determine reply message_type before calling LLM
    last_assistant_msg = next(
        (m for m in reversed(chat_session.messages) if m.role == "assistant"), None
    )
    reply_type = _infer_message_type(body.content, last_assistant_msg.message_type if last_assistant_msg else None)

    reply_text = await llm.chat_with_tutor(
        history=history,
        topic_title=topic.title,
        syllabus_title=syllabus.title,
        topic_description=topic.description or "",
    )

    try:
        user_msg = ChatMessage(
            chat_session_id=session_db_id,
            role="user",
            content=body.content,
            message_type="chat",
        )
        assistant_msg = ChatMessage(
            chat_session_id=session_db_id,
            role="assistant",
            content=reply_text,
            message_type=reply_type,
        )
        db.add(user_msg)
        db.add(assistant_msg)
        await db.commit()
        await db.refresh(user_msg)
        await db.refresh(assistant_msg)
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.error("DB error saving chat messages: %s", exc)
        raise HTTPException(status_code=500, detail="Database error while saving messages")

    return ChatReplyOut(
        user_message=ChatMessageOut.model_validate(user_msg),
        assistant_message=ChatMessageOut.model_validate(assistant_msg),
    )
