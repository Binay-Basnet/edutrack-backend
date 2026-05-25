import json
import logging

import httpx
from fastapi import HTTPException

from app.config import settings

logger = logging.getLogger(__name__)

# ── Syllabus parsing prompts ──────────────────────────────────────────────────

_PARSE_PROMPT = """\
You are an expert academic curriculum parser. Your job is to extract every \
studyable topic from a university syllabus and return structured data.

## Instructions
- Extract ALL distinct topics, chapters, modules, or units from the syllabus
- Do not merge unrelated topics; do not invent topics not present in the syllabus
- Infer prerequisites only from information present in the syllabus (e.g. "Chapter 2 builds on Chapter 1")
- Subtopics should reflect actual sub-sections, not generic guesses
- Difficulty must be exactly one of: "beginner" | "intermediate" | "advanced"
- order_index starts at 1 and reflects the natural progression in the syllabus

## Output Format
Return ONLY a raw JSON array. No explanation, no markdown, no code fences.
Each object must have exactly these fields:

{{
  "title": string,
  "description": string,
  "order_index": integer,
  "estimated_difficulty": string,
  "prerequisites": [string],
  "subtopics": [string]
}}

## Syllabus
{raw_text}"""

_RETRY_PROMPT = """\
The text below should be a JSON array but is malformed. Fix it and return ONLY the
valid JSON array, no explanation, no markdown, no code fences. Just raw JSON.

Text to fix:
{bad_response}"""

_TITLE_PROMPT = """\
Extract a short course title (under 8 words) from this syllabus text.
Return ONLY the title, nothing else, no punctuation at the end.

Syllabus (first 500 chars):
{raw_text}"""

# ── Topic content generation prompts ─────────────────────────────────────────

_CONTENT_PROMPTS: dict[str, str] = {
    "explanation": """\
You are an expert university professor. Write a thorough, beginner-friendly explanation \
of the following topic for a student who is encountering it for the first time. Use clear \
language, analogies, and structure your response in markdown with headings and bullet \
points where helpful.

Topic: {topic_title}
Context: {topic_description}

Write the explanation now:""",

    "example": """\
You are an expert tutor. Provide 2-3 concrete, detailed worked examples for the following \
topic. Each example should show step-by-step thinking. Format in markdown. Use code blocks \
if the topic involves programming or math.

Topic: {topic_title}
Context: {topic_description}

Write the examples now:""",

    "key_points": """\
You are a study guide writer. Extract and explain the 5-8 most important key points a \
student must understand about this topic to pass an exam. Format as a numbered markdown \
list, each point with a 2-3 sentence explanation.

Topic: {topic_title}
Context: {topic_description}

Write the key points now:""",

    "deep_dive": """\
You are an expert researcher. Write an advanced deep-dive into this topic covering edge \
cases, common misconceptions, and why it matters in practice. Assume the student already \
understands the basics. Format in markdown.

Topic: {topic_title}
Context: {topic_description}

Write the deep-dive now:""",
}

_APPEND_PROMPT = """\
You are an expert tutor continuing to teach a topic. The student has already read the \
introduction below and wants you to expand specifically on: {append_focus}

Topic: {topic_title}
What they have already read (do not repeat this): {existing_content_summary}...

Write new content only. Do not repeat what was already covered. Format in markdown."""


# ── Internal helpers ──────────────────────────────────────────────────────────

def _strip_fences(text: str) -> str:
    """Remove markdown code fences that models add despite being told not to."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        start = 1
        end = len(lines) - 1 if lines[-1].strip() == "```" else len(lines)
        text = "\n".join(lines[start:end]).strip()
    return text


async def _call_ollama(prompt: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{settings.OLLAMA_BASE_URL}/api/generate",
                json={"model": settings.OLLAMA_MODEL, "prompt": prompt, "stream": False},
            )
            resp.raise_for_status()
            return resp.json()["response"].strip()
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise HTTPException(
            status_code=503,
            detail=f"LLM service unavailable. Make sure Ollama is running at {settings.OLLAMA_BASE_URL}",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=503,
            detail=f"LLM service timed out. Make sure Ollama is running at {settings.OLLAMA_BASE_URL}",
        )
    except httpx.HTTPStatusError as exc:
        logger.error("Ollama HTTP error: %s", exc)
        raise HTTPException(status_code=503, detail="LLM service returned an error.")


async def _call_ollama_non_empty(prompt: str) -> str:
    """Call Ollama and retry once if the response body is empty."""
    body = await _call_ollama(prompt)
    if body:
        return body
    logger.warning("Ollama returned empty body, retrying once.")
    body = await _call_ollama(prompt)
    if body:
        return body
    raise HTTPException(
        status_code=422,
        detail="LLM returned an empty response. Try again or rephrase your request.",
    )


# ── Public API ────────────────────────────────────────────────────────────────

async def parse_syllabus_to_topics(raw_text: str) -> list[dict]:
    raw_response = await _call_ollama(_PARSE_PROMPT.format(raw_text=raw_text))

    try:
        topics = json.loads(_strip_fences(raw_response))
        if isinstance(topics, list):
            return topics
        raise ValueError("Response is not a JSON array")
    except (json.JSONDecodeError, ValueError):
        logger.warning("First parse attempt failed, retrying with strict prompt.")

    retry_response = await _call_ollama(_RETRY_PROMPT.format(bad_response=raw_response))
    try:
        topics = json.loads(_strip_fences(retry_response))
        if isinstance(topics, list):
            return topics
        raise ValueError("Response is not a JSON array after retry")
    except (json.JSONDecodeError, ValueError) as exc:
        logger.error("LLM returned malformed JSON after retry: %s", exc)
        raise HTTPException(
            status_code=422,
            detail="Could not parse syllabus into topics. Try rephrasing or check your syllabus format.",
        )


async def extract_title(raw_text: str) -> str:
    try:
        title = await _call_ollama(_TITLE_PROMPT.format(raw_text=raw_text[:500]))
        return title.strip().strip('"').strip("'")[:255] or "Untitled"
    except HTTPException:
        return "Untitled"


async def generate_topic_content(
    topic_title: str,
    topic_description: str,
    content_type: str,
) -> dict:
    prompt_template = _CONTENT_PROMPTS.get(content_type)
    if not prompt_template:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown content_type '{content_type}'. Must be one of: {', '.join(_CONTENT_PROMPTS)}",
        )

    prompt = prompt_template.format(
        topic_title=topic_title,
        topic_description=topic_description or "",
    )
    body = await _call_ollama_non_empty(prompt)
    return {"body": body, "generation_prompt": prompt}


async def append_topic_content(
    topic_title: str,
    existing_content_summary: str,
    append_focus: str,
) -> dict:
    prompt = _APPEND_PROMPT.format(
        topic_title=topic_title,
        existing_content_summary=existing_content_summary,
        append_focus=append_focus,
    )
    body = await _call_ollama_non_empty(prompt)
    return {"body": body, "generation_prompt": prompt}


# ── Quiz generation prompt ────────────────────────────────────────────────────

_QUIZ_PROMPT = """\
You are an expert university professor creating a quiz. Based on the topic and \
content below, generate exactly 6 quiz questions in this mix:
- 2 multiple choice questions (MCQ)
- 2 short answer questions
- 2 flashcard questions (a term or concept on one side, definition on the other)

Return ONLY a valid JSON array, no explanation, no markdown, no code fences. \
Just raw JSON.

Each item must have exactly these fields:
- "question_type": one of "mcq", "short_answer", "flashcard"
- "question_text": the question or front of flashcard
- "options": for MCQ only, an array of exactly 4 strings like \
["A. ...", "B. ...", "C. ...", "D. ..."]. Set to null for other types.
- "correct_answer": the correct answer. For MCQ use "A", "B", "C", or "D". \
For others use a concise string.
- "explanation": 1-2 sentences explaining why this is correct
- "order_index": integer starting from 1

Topic: {topic_title}
Description: {topic_description}
Content the student studied:
{content_body}

Generate the JSON array now:"""


# ── Chat / tutor prompts ──────────────────────────────────────────────────────

_CHAT_SYSTEM_PROMPT = """\
You are a helpful tutor for the course "{syllabus_title}", specifically the topic \
"{topic_title}". Topic overview: {topic_description}

Help the student understand this topic and related concepts. Keep answers clear and \
concise. When the student asks to be quizzed or tested, generate ONE open-ended \
problem to solve — not multiple choice. When they submit their answer, evaluate it \
and give constructive feedback."""

_QUIZ_KEYWORDS = {"quiz me", "test me", "give me a problem", "challenge me", "practice problem", "quiz"}


def _is_quiz_request(content: str) -> bool:
    lower = content.lower()
    return any(kw in lower for kw in _QUIZ_KEYWORDS)


async def _call_ollama_chat(messages: list[dict]) -> str:
    """Call Ollama's /api/chat endpoint with a messages array."""
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{settings.OLLAMA_BASE_URL}/api/chat",
                json={"model": settings.OLLAMA_MODEL, "messages": messages, "stream": False},
            )
            resp.raise_for_status()
            return resp.json()["message"]["content"].strip()
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise HTTPException(
            status_code=503,
            detail=f"LLM service unavailable. Make sure Ollama is running at {settings.OLLAMA_BASE_URL}",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=503,
            detail=f"LLM service timed out. Make sure Ollama is running at {settings.OLLAMA_BASE_URL}",
        )
    except httpx.HTTPStatusError as exc:
        logger.error("Ollama chat HTTP error: %s", exc)
        raise HTTPException(status_code=503, detail="LLM service returned an error.")


async def chat_with_tutor(
    history: list[dict],
    topic_title: str,
    syllabus_title: str,
    topic_description: str,
) -> str:
    """
    Send a chat turn to the tutor and get a reply.

    history: list of {"role": "user"|"assistant", "content": str} — full conversation
             including the new user message as the last entry.
    """
    system_prompt = _CHAT_SYSTEM_PROMPT.format(
        syllabus_title=syllabus_title,
        topic_title=topic_title,
        topic_description=topic_description or "No description available.",
    )
    messages = [{"role": "system", "content": system_prompt}] + history

    reply = await _call_ollama_chat(messages)
    if not reply:
        raise HTTPException(
            status_code=422,
            detail="LLM returned an empty response. Try again or rephrase your request.",
        )
    return reply


async def generate_quiz_questions(
    topic_title: str,
    topic_description: str,
    content_body: str,
) -> list[dict]:
    prompt = _QUIZ_PROMPT.format(
        topic_title=topic_title,
        topic_description=topic_description or "",
        content_body=content_body,
    )
    raw_response = await _call_ollama(prompt)

    try:
        questions = json.loads(_strip_fences(raw_response))
        if isinstance(questions, list):
            return questions
        raise ValueError("Response is not a JSON array")
    except (json.JSONDecodeError, ValueError):
        logger.warning("First quiz parse attempt failed, retrying with strict prompt.")

    retry_response = await _call_ollama(_RETRY_PROMPT.format(bad_response=raw_response))
    try:
        questions = json.loads(_strip_fences(retry_response))
        if isinstance(questions, list):
            return questions
        raise ValueError("Response is not a JSON array after retry")
    except (json.JSONDecodeError, ValueError) as exc:
        logger.error("LLM returned malformed quiz JSON after retry: %s", exc)
        raise HTTPException(
            status_code=422,
            detail="Could not generate quiz questions. Try again or check topic content.",
        )
