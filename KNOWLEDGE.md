# EduTrack — Developer Knowledge Base

Everything you need to debug, extend, or reason about this codebase.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Directory Structure](#2-directory-structure)
3. [Technology Stack & Why Each Piece Exists](#3-technology-stack--why-each-piece-exists)
4. [Configuration & Environment](#4-configuration--environment)
5. [Database Layer — SQLAlchemy Models](#5-database-layer--sqlalchemy-models)
6. [Database Relationships (Entity Map)](#6-database-relationships-entity-map)
7. [How Alembic Migrations Work](#7-how-alembic-migrations-work)
8. [Async Database Sessions — How They Flow](#8-async-database-sessions--how-they-flow)
9. [Pydantic Schemas — Input & Output Contracts](#9-pydantic-schemas--input--output-contracts)
10. [LLM Service — Ollama Integration](#10-llm-service--ollama-integration)
11. [FastAPI Routers — Endpoint Map](#11-fastapi-routers--endpoint-map)
12. [Complete Request Lifecycle (Trace)](#12-complete-request-lifecycle-trace)
13. [Error Handling Patterns](#13-error-handling-patterns)
14. [How to Add a New Feature](#14-how-to-add-a-new-feature)
15. [Makefile Command Reference](#15-makefile-command-reference)
16. [Common Debugging Scenarios](#16-common-debugging-scenarios)

---

## 1. Project Overview

EduTrack is a backend API that takes a raw university syllabus, uses a local LLM
(Gemma via Ollama) to parse it into structured topics, generates rich learning
content per topic, and runs quizzes with attempt tracking.

**The four phases built so far:**

| Phase | What it does | Key files |
|-------|-------------|-----------|
| 1 | DB models + Alembic setup | `models/`, `alembic/` |
| 2 | Syllabus upload + topic parsing | `routers/syllabuses.py`, `llm.py` |
| 3 | Per-topic content generation | `routers/topics.py`, `llm.py` |
| 4 | Quiz generation + attempt scoring | `routers/quiz.py`, `llm.py` |

**The system never stores LLM API keys.** The LLM runs locally via Ollama.

---

## 2. Directory Structure

```
edutrack/
├── app/
│   ├── config.py          ← reads .env into a Settings object (single source of truth)
│   ├── database.py        ← creates the async SQLAlchemy engine + session factory
│   ├── main.py            ← creates the FastAPI app, registers all routers
│   │
│   ├── models/            ← SQLAlchemy ORM models (one class = one table)
│   │   ├── __init__.py    ← imports ALL models (required for Alembic autogenerate)
│   │   ├── base.py        ← Base class + UUIDMixin + TimestampMixin
│   │   ├── syllabus.py
│   │   ├── topic.py
│   │   ├── topic_content.py
│   │   ├── quiz_question.py
│   │   └── quiz_attempt.py
│   │
│   ├── schemas/           ← Pydantic v2 models (request/response shapes)
│   │   ├── syllabus.py    ← SyllabusCreate, SyllabusOut, TopicOut, SyllabusSummary
│   │   ├── topic.py       ← TopicDetailOut, TopicContentOut, TopicSummary, request bodies
│   │   └── quiz.py        ← QuizQuestionOut, QuizAttemptCreate, QuizAttemptOut, QuizHistoryOut
│   │
│   ├── routers/           ← FastAPI routers (one file per resource)
│   │   ├── syllabuses.py  ← CRUD for syllabuses
│   │   ├── topics.py      ← topic viewing, content generation, status update
│   │   └── quiz.py        ← quiz generation, quiz-taking, attempt history
│   │
│   └── services/
│       └── llm.py         ← all Ollama/Gemma communication lives here
│
├── alembic/
│   ├── env.py             ← Alembic runtime config (async-aware)
│   ├── script.py.mako     ← template for new migration files
│   └── versions/
│       └── 68199ae063c1_initial_schema.py  ← the one migration that created all tables
│
├── alembic.ini            ← Alembic config file (points to alembic/ dir)
├── .env                   ← your local secrets (never commit this)
├── .env.example           ← template to copy for new environments
├── Makefile               ← developer commands
└── requirements.txt       ← pinned dependencies
```

---

## 3. Technology Stack & Why Each Piece Exists

### FastAPI
The web framework. It handles HTTP routing, request parsing, response serialization,
and automatic OpenAPI docs generation. Every API endpoint is a Python async function
decorated with `@router.get(...)`, `@router.post(...)`, etc.

FastAPI uses Pydantic models both for validating incoming request bodies and for
serializing outgoing responses. The `response_model=` argument on each route tells
FastAPI which Pydantic schema to use when serializing the return value.

### SQLAlchemy 2.x (async)
The ORM (Object-Relational Mapper). You write Python classes and SQLAlchemy
translates them to SQL. The async version (`AsyncSession`) lets DB operations happen
without blocking the event loop — critical for a FastAPI app that may have many
concurrent requests.

### asyncpg
The low-level async PostgreSQL driver. SQLAlchemy itself does not talk to the DB
directly; it delegates to asyncpg via the `postgresql+asyncpg://` connection string.
You will never call asyncpg directly — it operates invisibly under SQLAlchemy.

### psycopg2-binary
A synchronous PostgreSQL driver. This is only included for Alembic, which runs
synchronously in some code paths (offline mode). The app itself never uses it at
runtime.

### Alembic
Database migration tool. It compares your SQLAlchemy models against the actual
PostgreSQL schema and generates SQL `ALTER TABLE`, `CREATE TABLE`, etc. statements
to bring the DB in sync with your code.

### Pydantic v2 + pydantic-settings
Pydantic v2 is used for all request/response schemas. `pydantic-settings` is a
separate package that extends Pydantic to read from `.env` files and environment
variables — used in `app/config.py`.

### httpx
Async HTTP client used to call Ollama's REST API. The standard `requests` library
is synchronous and would block the event loop inside an async FastAPI handler —
httpx is the async equivalent.

### Ollama + Gemma 3 4B
Ollama is a local server that runs LLM models. It exposes a REST API on port 11434.
Gemma 3 4B is the specific model being used (`gemma3:4b`). All LLM calls go through
`app/services/llm.py` which POSTs to `http://localhost:11434/api/generate`.

---

## 4. Configuration & Environment

### `app/config.py`

```python
class Settings(BaseSettings):
    DATABASE_URL: str
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "gemma3:4b"

    model_config = {"env_file": ".env", "extra": "ignore"}

settings = Settings()
```

`Settings()` is instantiated once at module import time. It reads from `.env`
(via `env_file`) then falls back to actual environment variables. Any module that
needs a setting imports `settings` from here:

```python
from app.config import settings
settings.OLLAMA_MODEL   # "gemma3:4b"
settings.DATABASE_URL   # "postgresql+asyncpg://..."
```

**`extra = "ignore"`** means unknown keys in `.env` (like `OLLAMA_BASE_URL` when
you only defined `DATABASE_URL` and `OLLAMA_MODEL`) are silently ignored instead
of raising a validation error.

### `.env` file (your local secrets)

```
DATABASE_URL=postgresql+asyncpg://binaybasnet@localhost:5432/edutrack
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=gemma3:4b
```

`DATABASE_URL` uses the `postgresql+asyncpg://` scheme, which tells SQLAlchemy
to use asyncpg as the driver. If you switch to a different driver (e.g. psycopg3),
you would change this prefix.

**No password in the URL** — this works because the local PostgreSQL is configured
to trust connections from the local OS user (`binaybasnet`). On a server you would
add `:password` after the username.

---

## 5. Database Layer — SQLAlchemy Models

### `app/models/base.py` — The Mixins

```python
class Base(DeclarativeBase):
    pass

class UUIDMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("uuid_generate_v4()"),
    )

class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(...)
    updated_at: Mapped[datetime] = mapped_column(..., onupdate=datetime.utcnow)
```

Every model inherits from `UUIDMixin` to get a UUID primary key. The key is
generated by PostgreSQL (`uuid_generate_v4()`), not by Python. This requires the
`uuid-ossp` extension to be enabled on the DB — which `make db-create` does.

`TimestampMixin` gives `created_at` and `updated_at`. **`topic_contents`,
`quiz_questions`, and `quiz_attempts` do NOT use `TimestampMixin`** because they
only need `created_at`, not `updated_at`. They declare `created_at` inline.

### Model Inheritance Pattern

```python
class Syllabus(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "syllabuses"
    ...
```

Python's MRO (Method Resolution Order) means Python reads the class attributes
left to right. `UUIDMixin` contributes `id`, `TimestampMixin` contributes
`created_at` + `updated_at`, `Base` provides the SQLAlchemy declarative machinery.

### `app/models/__init__.py` — Why This File Is Critical

```python
from app.models.base import Base
from app.models.syllabus import Syllabus
from app.models.topic import Topic
from app.models.topic_content import TopicContent
from app.models.quiz_question import QuizQuestion
from app.models.quiz_attempt import QuizAttempt
```

Alembic's `env.py` does `import app.models` to trigger this file. This ensures
all model classes are loaded into Python memory and registered with `Base.metadata`
before Alembic compares them against the live DB schema. **If you create a new
model and forget to add it here, Alembic will never detect it.**

### `TYPE_CHECKING` Pattern in Models

```python
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from app.models.topic import Topic
```

The models have circular references: `Syllabus` knows about `Topic`, `Topic`
knows about `Syllabus`. Importing them at module level would cause a circular
import error. `TYPE_CHECKING` is `False` at runtime (so the import is skipped),
but `True` when a type checker like mypy runs (so type hints work). SQLAlchemy
handles the actual relationship using string forward references like
`relationship("Topic", ...)`.

---

## 6. Database Relationships (Entity Map)

```
syllabuses
  id            UUID PK
  title         VARCHAR(255)   NOT NULL
  raw_text      TEXT
  subject       VARCHAR(255)
  created_at    TIMESTAMPTZ
  updated_at    TIMESTAMPTZ
      │
      │ 1
      │ ─────────────────────────────────────────────┐
      │ N                                             │
    topics                                           │
      id            UUID PK                          │
      syllabus_id   UUID FK → syllabuses.id          │ CASCADE DELETE
      title         VARCHAR(255)   NOT NULL           │
      description   TEXT                             │
      order_index   INTEGER                          │
      estimated_difficulty  VARCHAR(50)              │
        (beginner / intermediate / advanced)         │
      status        VARCHAR(50)   DEFAULT not_started│
        (not_started / in_progress / completed)      │
      created_at    TIMESTAMPTZ                      │
      updated_at    TIMESTAMPTZ                      │
          │                                          │
          ├──────────────────────────────────────────┤
          │ 1 → N (CASCADE DELETE)                   │
          │                                          │
          ├─── topic_contents                        │
          │      id                UUID PK           │
          │      topic_id          UUID FK → topics  │
          │      content_type      VARCHAR(50)        │
          │        (explanation / example /           │
          │         key_points / deep_dive)           │
          │      body              TEXT               │
          │      generation_prompt TEXT               │
          │      created_at        TIMESTAMPTZ        │
          │                                          │
          ├─── quiz_questions                        │
          │      id                UUID PK           │
          │      topic_id          UUID FK → topics  │
          │      question_type     VARCHAR(50)        │
          │        (mcq / short_answer / flashcard)   │
          │      question_text     TEXT               │
          │      options           JSONB  (MCQ only)  │
          │        ["A. ...", "B. ...", "C. ...", "D. ..."]
          │      correct_answer    TEXT               │
          │      explanation       TEXT               │
          │      order_index       INTEGER            │
          │      created_at        TIMESTAMPTZ        │
          │                                          │
          └─── quiz_attempts                         │
                 id                UUID PK           │
                 topic_id          UUID FK → topics  │
                 score             FLOAT (0.0–1.0)   │
                 total_questions   INTEGER            │
                 correct_answers   INTEGER            │
                 answers_detail    JSONB              │
                   [{                                 │
                     question_id, question_text,      │
                     question_type, user_answer,      │
                     correct_answer, explanation,     │
                     is_correct                       │
                   }]                                │
                 attempted_at      TIMESTAMPTZ        │
```

### Cascade Delete Chain

Deleting a `Syllabus` cascades to delete all its `Topic` rows. Deleting a
`Topic` cascades to delete all its `TopicContent`, `QuizQuestion`, and
`QuizAttempt` rows. This is enforced at the PostgreSQL level via
`ON DELETE CASCADE` on the foreign key constraints, AND at the SQLAlchemy
level via `cascade="all, delete-orphan"` on the relationships.

Both layers are needed:
- SQLAlchemy cascade handles deletes issued through `session.delete(obj)`
- PostgreSQL cascade handles deletes issued with raw SQL or by Alembic

### Why `answers_detail` Is Self-Contained

`QuizAttempt.answers_detail` stores the full context of each answer at the time
of the attempt (question text, correct answer, explanation, whether user was
correct). This means you can read the full history of an attempt even if the
original `QuizQuestion` is later deleted. It's a deliberate denormalization.

---

## 7. How Alembic Migrations Work

### The Three Files That Matter

**`alembic.ini`** — tells Alembic where the migration scripts live:
```ini
script_location = alembic   ← look in the alembic/ directory
prepend_sys_path = .         ← add . to sys.path so `import app.models` works
sqlalchemy.url =             ← intentionally blank; overridden in env.py
```

**`alembic/env.py`** — the runtime that Alembic executes before running
any migration. The key parts:

```python
load_dotenv()                          # 1. load .env
import app.models                      # 2. load all models into metadata
from app.models.base import Base
config.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])  # 3. set URL

target_metadata = Base.metadata        # 4. tell Alembic what "should exist"
```

The async part: Alembic itself is synchronous, but our SQLAlchemy engine is
async. The `run_async_migrations()` function bridges this:

```python
async def run_async_migrations() -> None:
    connectable = create_async_engine(config.get_main_option("sqlalchemy.url"))
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)  # ← run sync migration inside async conn
```

`run_sync()` is the SQLAlchemy escape hatch that lets you call synchronous
Alembic code inside an async connection.

**`alembic/versions/68199ae063c1_initial_schema.py`** — the migration file.
It contains `upgrade()` (creates tables) and `downgrade()` (drops tables).

### The `alembic_version` Table

Alembic automatically creates a table called `alembic_version` in your database.
It stores a single row with the current revision ID. When you run
`alembic upgrade head`, Alembic reads this table, figures out which migration
files it hasn't run yet, and runs them in order.

```
psql -d edutrack -c "\d alembic_version"
psql -d edutrack -c "SELECT * FROM alembic_version;"
```

### Workflow for Adding a New Column

1. Change the SQLAlchemy model (add the column with `mapped_column(...)`)
2. Run: `make migration msg="add_column_xyz_to_topics"`
3. Alembic compares your models to the live DB and generates a migration file
4. Review the generated file in `alembic/versions/`
5. Run: `make migrate` to apply it

**Never edit an already-applied migration file.** Alembic tracks which
revisions have been applied by their ID. If you change a file after applying
it, Alembic won't know and your DB and models will silently diverge.

### Offline vs Online Mode

`env.py` checks `context.is_offline_mode()`. Offline mode (`alembic upgrade head --sql`)
generates SQL statements to stdout without connecting to the DB — useful for
reviewing what would run. Online mode (the default) connects and runs
the migration directly.

---

## 8. Async Database Sessions — How They Flow

### Setup in `app/database.py`

```python
engine = create_async_engine(settings.DATABASE_URL, echo=False, pool_pre_ping=True)

async_session_maker = async_sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)
```

`pool_pre_ping=True` — before handing out a connection from the pool, SQLAlchemy
sends a lightweight `SELECT 1` to check the connection is alive. Prevents errors
after the DB has been restarted.

`expire_on_commit=False` — normally after `session.commit()`, SQLAlchemy marks
all loaded objects as "expired", meaning the next access to any attribute would
trigger another DB query to refresh. With `expire_on_commit=False`, objects stay
usable in memory after a commit. This matters for async code where you can't do
lazy DB queries outside of an async context.

### The `get_db` Dependency

```python
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session
```

This is a FastAPI dependency. Each incoming request gets a fresh session.
The session is automatically closed (and the connection returned to the pool)
when the request finishes — whether it succeeded or failed.

### How Routers Use It

```python
@router.post("/syllabuses")
async def create_syllabus(
    body: SyllabusCreate,
    session: AsyncSession = Depends(get_db),   # ← injected by FastAPI
) -> Syllabus:
    ...
```

`Depends(get_db)` tells FastAPI to call `get_db()`, run it up to the `yield`,
inject the session into the handler, then after the handler returns, run the
cleanup after `yield`. You never instantiate sessions manually in routers.

### flush() vs commit()

In the `POST /api/syllabuses` handler:
```python
session.add(syllabus)
await session.flush()   # ← sends INSERT to DB but does NOT commit the transaction
                        #   gives syllabus.id back (UUID is now assigned)
session.add_all(topics) # ← now we can use syllabus.id for the FK
await session.commit()  # ← commits the transaction; both syllabus + topics persisted
```

`flush()` is like a "soft commit" — it sends the SQL to the DB and makes the
ID available, but the data is only visible within the current transaction.
If you `rollback()` after `flush()`, nothing persists.

### selectinload — Eager Loading Relationships

```python
select(Syllabus).options(selectinload(Syllabus.topics))
```

SQLAlchemy relationships are lazy by default — accessing `syllabus.topics` in
async code would fail because it would try to run a synchronous DB query.
`selectinload` eagerly loads the relationship with a second query
(`SELECT * FROM topics WHERE syllabus_id IN (...)`) and attaches the results
before control returns to your code. Always use `selectinload` (or `joinedload`)
when you know you'll need a relationship's data.

---

## 9. Pydantic Schemas — Input & Output Contracts

### The Two Roles of Schemas

**Input schemas** (request bodies): validate and parse what the client sends.
FastAPI calls Pydantic automatically before your handler runs.

**Output schemas** (`response_model=`): serialize and filter what your handler
returns. FastAPI calls Pydantic on the return value. Fields that are in the ORM
model but NOT in the schema are automatically excluded from the response.

### `model_config = ConfigDict(from_attributes=True)`

This is required on any schema that receives a SQLAlchemy ORM object (not a dict).
Without it, Pydantic can't read `obj.field` — it only knows how to read dict keys.
With it, Pydantic uses `getattr(obj, "field")` instead.

```python
class SyllabusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)  # ← must have this
    id: UUID
    title: str
    topics: list[TopicOut]   # ← SQLAlchemy relationship auto-loaded here
```

When FastAPI serializes a `Syllabus` ORM object through `SyllabusOut`, Pydantic
reads `syllabus.id`, `syllabus.title`, and `syllabus.topics` (which is a list of
`Topic` ORM objects, and each of those gets serialized through `TopicOut`).

### Schema File Map

| File | Schemas | Used by |
|------|---------|---------|
| `schemas/syllabus.py` | `SyllabusCreate`, `SyllabusOut`, `SyllabusSummary`, `TopicOut` | syllabuses router, topics router |
| `schemas/topic.py` | `TopicDetailOut`, `TopicContentOut`, `TopicSummary`, `GenerateContentRequest`, `AppendContentRequest`, `StatusUpdate` | topics router |
| `schemas/quiz.py` | `QuizQuestionOut`, `QuizAttemptCreate`, `AnswerSubmission`, `AnswerDetail`, `QuizAttemptOut`, `QuizHistoryOut` | quiz router |

### The Hidden-Answer Pattern

`GET /api/topics/{id}/quiz` returns questions without correct answers. The schema
(`QuizQuestionOut`) has `correct_answer: str | None` — it can hold null. The router
explicitly sets it to `None`:

```python
return [
    QuizQuestionOut(
        id=q.id,
        ...
        correct_answer=None,    # ← overridden, not from DB
        explanation=None,       # ← same
    )
    for q in questions
]
```

This is safer than having two separate schemas because it's harder to accidentally
forget to exclude a field.

### `field_validator` for Enum-Like Constraints

Instead of a full Python `Enum`, string validation is done with `@field_validator`:

```python
@field_validator("content_type")
@classmethod
def validate_content_type(cls, v: str) -> str:
    if v not in {"explanation", "example", "key_points", "deep_dive"}:
        raise ValueError("...")
    return v
```

When validation fails, FastAPI returns a `422 Unprocessable Entity` with a
structured error body that tells the client exactly which field failed and why.

---

## 10. LLM Service — Ollama Integration

### Architecture

All LLM code lives in `app/services/llm.py`. Routers call functions here and
never talk to Ollama directly. This means you can swap Ollama for OpenAI or any
other provider by only changing `llm.py`.

### How an Ollama Call Works

```python
async with httpx.AsyncClient(timeout=120.0) as client:
    resp = await client.post(
        f"{settings.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": settings.OLLAMA_MODEL,   # "gemma3:4b"
            "prompt": prompt,
            "stream": False,                   # get the full response at once
        },
    )
    return resp.json()["response"].strip()
```

Ollama's `/api/generate` endpoint accepts a model name and a prompt. With
`stream: false`, it waits until the full response is ready and returns it as
`{"response": "...generated text..."}`. Streaming would send chunks one by one
(useful for live UI updates, not implemented here).

### The 120-Second Timeout

Gemma 3 4B on a CPU can take 30–90 seconds for long prompts. The 120s timeout
gives it headroom. If you switch to a GPU or a faster model, you can lower this.

### Prompt → Parse → Retry Pattern (for JSON outputs)

For endpoints that need structured JSON from the LLM (syllabus parsing, quiz
generation), there's a two-attempt pattern:

```
Attempt 1: send the full prompt → parse JSON
    ↓ success? return result
    ↓ JSONDecodeError or not a list?
Attempt 2: send a "fix this JSON" prompt with the bad response as input
    ↓ success? return result
    ↓ still broken?
raise HTTPException(422, "Could not parse...")
```

The retry prompt sends the broken output back to the LLM and asks it to fix it.
This handles the common case where the model adds unwanted markdown fences or
a preamble sentence before the JSON.

`_strip_fences()` handles the even more common case where the model wraps the
JSON in ` ```json ... ``` ` despite being explicitly told not to.

### Prompt Registry

All prompts are stored as module-level string constants (not in a database or
config file). The convention is `_ALL_CAPS_NAME`:

| Constant | Purpose |
|----------|---------|
| `_PARSE_PROMPT` | Parse raw syllabus text → JSON array of topics |
| `_RETRY_PROMPT` | Fix malformed JSON from a previous response |
| `_TITLE_PROMPT` | Extract a short course title from raw text |
| `_CONTENT_PROMPTS` | Dict keyed by `content_type` → explanation/example/key_points/deep_dive prompts |
| `_APPEND_PROMPT` | Generate additional content that doesn't repeat existing content |
| `_QUIZ_PROMPT` | Generate 6 quiz questions in mixed format → JSON array |

### Error Mapping

| Ollama error | HTTP response |
|-------------|---------------|
| `ConnectError` / `ConnectTimeout` — Ollama not running | 503 |
| `TimeoutException` — model took too long | 503 |
| `HTTPStatusError` — Ollama returned 4xx/5xx | 503 |
| Empty body after retry | 422 |
| Malformed JSON after retry | 422 |

---

## 11. FastAPI Routers — Endpoint Map

Routers are registered in `main.py`:
```python
app.include_router(syllabuses_router, prefix="/api")  # prefix="/syllabuses" in router
app.include_router(topics_router, prefix="/api")       # no prefix in router
app.include_router(quiz_router, prefix="/api")         # no prefix in router
```

`syllabuses_router` has its own `prefix="/syllabuses"` so routes become `/api/syllabuses/...`.
`topics_router` and `quiz_router` have no prefix; they define full paths like
`/topics/{topic_id}` so they become `/api/topics/{topic_id}`.

### Full Endpoint Table

| Method | Path | File | What it does |
|--------|------|------|-------------|
| POST | `/api/syllabuses` | syllabuses.py | Parse raw syllabus via LLM, save syllabus + topics |
| GET | `/api/syllabuses` | syllabuses.py | List all syllabuses with topic count |
| GET | `/api/syllabuses/{id}` | syllabuses.py | Get one syllabus with all topics |
| DELETE | `/api/syllabuses/{id}` | syllabuses.py | Delete syllabus (cascades to all children) |
| GET | `/api/syllabuses/{id}/topics` | topics.py | List topics for a syllabus with content count |
| GET | `/api/topics/{id}` | topics.py | Get topic + all content, auto-flip status to in_progress |
| POST | `/api/topics/{id}/generate-content` | topics.py | Generate new content piece via LLM |
| POST | `/api/topics/{id}/append-content` | topics.py | Append additional content via LLM |
| PATCH | `/api/topics/{id}/status` | topics.py | Manually update topic status |
| GET | `/api/topics/{id}/quiz` | quiz.py | Get quiz questions (answers hidden) |
| POST | `/api/topics/{id}/quiz/generate` | quiz.py | Generate quiz via LLM, bulk insert questions |
| POST | `/api/topics/{id}/quiz/attempt` | quiz.py | Submit answers, score them, save attempt |
| GET | `/api/topics/{id}/quiz/attempts` | quiz.py | Get all attempts + best/latest score |
| GET | `/api/topics/{id}/quiz/attempts/{aid}` | quiz.py | Get single attempt with full detail |
| GET | `/health` | main.py | Health check |

### The `_get_*_or_404` Helper Pattern

Every router file has private async helpers like:
```python
async def _get_topic_or_404(topic_id: uuid.UUID, session: AsyncSession) -> Topic:
    result = await session.execute(select(Topic).where(Topic.id == topic_id))
    topic = result.scalar_one_or_none()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    return topic
```

Rather than duplicating the lookup + 404 logic in every endpoint, all endpoints
call this helper. This is the only pattern used — there are no generic base
classes or complex abstractions.

---

## 12. Complete Request Lifecycle (Trace)

### Example: `POST /api/topics/{topic_id}/generate-content`

```
1. HTTP POST arrives at uvicorn (the ASGI server)

2. uvicorn passes the request to the FastAPI app

3. FastAPI matches the route to generate_content() in routers/topics.py

4. FastAPI calls get_db() → yields an AsyncSession (from the connection pool)

5. FastAPI parses the request body as GenerateContentRequest
   → field_validator checks content_type is one of the 4 valid values
   → if invalid: return 422 immediately, never reach step 6

6. generate_content() runs:
   a. await _get_topic_or_404(topic_id, session)
      → SELECT * FROM topics WHERE id = $1
      → if not found: raise HTTPException(404)

   b. SELECT * FROM topic_contents WHERE topic_id = $1 AND content_type = $2
      → if exists: raise HTTPException(409)

   c. await llm.generate_topic_content(topic.title, topic.description, content_type)
      → builds the prompt string (e.g. _CONTENT_PROMPTS["explanation"].format(...))
      → httpx.AsyncClient.post("http://localhost:11434/api/generate", json={...})
      → waits up to 120 seconds for Gemma's response
      → if Ollama is down: raise HTTPException(503)
      → if response is empty: retry once, then raise HTTPException(422)
      → returns {"body": "...markdown...", "generation_prompt": "..."}

   d. content = TopicContent(topic_id=..., body=..., generation_prompt=...)
      session.add(content)
      await session.commit()
      await session.refresh(content)

7. FastAPI serializes the returned TopicContent ORM object through TopicContentOut
   (response_model=TopicContentOut)
   → Pydantic reads content.id, content.topic_id, content.body, etc.
   → converts UUID objects to strings, datetime to ISO8601

8. FastAPI sends HTTP 201 response with JSON body

9. get_db()'s cleanup runs: session closes, connection returns to pool
```

### DB Operations Per Request (Typical Read)

`GET /api/syllabuses/{id}`:
1. `SELECT * FROM syllabuses WHERE id = $1` (one row)
2. `SELECT * FROM topics WHERE syllabus_id IN ($1)` (selectinload)

Two queries total. No N+1 problem because selectinload batches the relationship
load into a single `IN` query.

---

## 13. Error Handling Patterns

### HTTPException

Routers raise `HTTPException` directly for known error conditions:
```python
raise HTTPException(status_code=404, detail="Syllabus not found")
```

FastAPI catches these and returns the appropriate HTTP status code with a
`{"detail": "..."}` JSON body.

### SQLAlchemyError

DB errors are caught explicitly:
```python
try:
    session.add(syllabus)
    await session.commit()
except SQLAlchemyError as exc:
    await session.rollback()
    logger.error("DB error: %s", exc)
    raise HTTPException(status_code=500, detail="Database error while saving syllabus")
```

The rollback is critical — if you don't call it after an error, the session is
in a broken state and subsequent DB operations in the same request will fail.

### Pydantic Validation Errors

When a request body fails schema validation, FastAPI automatically returns 422
with a structured body showing which field failed. You never write code to handle
this — it's automatic.

### LLM Errors

`llm.py` raises `HTTPException` directly (imported from fastapi):
```python
from fastapi import HTTPException
raise HTTPException(status_code=503, detail="LLM service unavailable...")
```

This propagates up through the router to FastAPI unchanged — there's no
additional wrapping needed.

### Status Code Reference

| Code | Meaning in this app |
|------|---------------------|
| 200 | Successful GET / PATCH |
| 201 | Successful POST that created something |
| 204 | Successful DELETE (no body) |
| 400 | Bad input (empty raw_text, no content to generate quiz from) |
| 404 | Resource not found |
| 409 | Conflict (content already exists, quiz already exists) |
| 422 | LLM returned unparseable output / Pydantic validation failed |
| 500 | Database error |
| 503 | Ollama not running or timed out |

---

## 14. How to Add a New Feature

### Adding a New Endpoint to an Existing Resource

Example: `GET /api/topics/{id}/summary` that returns a LLM-generated summary.

1. **Add the LLM function** in `app/services/llm.py`:
   ```python
   _SUMMARY_PROMPT = "Summarize this topic in 3 sentences: {topic_title}"

   async def generate_topic_summary(topic_title: str) -> str:
       return await _call_ollama_non_empty(_SUMMARY_PROMPT.format(topic_title=topic_title))
   ```

2. **Add a schema** in `app/schemas/topic.py`:
   ```python
   class TopicSummaryOut(BaseModel):
       topic_id: UUID
       summary: str
   ```

3. **Add the endpoint** in `app/routers/topics.py`:
   ```python
   @router.get("/topics/{topic_id}/summary", response_model=TopicSummaryOut)
   async def get_topic_summary(topic_id: uuid.UUID, session: AsyncSession = Depends(get_db)):
       topic = await _get_topic_or_404(topic_id, session)
       summary = await llm.generate_topic_summary(topic.title)
       return TopicSummaryOut(topic_id=topic_id, summary=summary)
   ```

No changes to `main.py` needed — the endpoint is already in a registered router.

### Adding a New DB Column

Example: adding a `user_id` column to `topics`.

1. Edit `app/models/topic.py`:
   ```python
   user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
   ```

2. Generate migration:
   ```bash
   make migration msg="add_user_id_to_topics"
   ```

3. Review the generated file in `alembic/versions/`, then apply:
   ```bash
   make migrate
   ```

4. Update schemas if the new field should appear in API responses.

### Adding a Completely New Resource

Example: adding a `users` table and `/api/users` endpoints.

1. Create `app/models/user.py` with the SQLAlchemy model
2. Add `from app.models.user import User` to `app/models/__init__.py`
3. Run `make migration msg="add_users_table"` and `make migrate`
4. Create `app/schemas/user.py` with request/response schemas
5. Create `app/routers/users.py` with an `APIRouter`
6. In `app/main.py`, import and register:
   ```python
   from app.routers.users import router as users_router
   app.include_router(users_router, prefix="/api")
   ```

---

## 15. Makefile Command Reference

Run all commands from inside the `edutrack/` directory.

| Command | What it does |
|---------|-------------|
| `make help` | Print all available commands with descriptions |
| `make install` | Create `.venv` and install all dependencies from `requirements.txt` |
| `make env` | Copy `.env.example` → `.env` (safe, won't overwrite) |
| `make dev` | Start uvicorn with hot-reload on port 8000 |
| `make run` | Start uvicorn without hot-reload (production mode) |
| `make migrate` | `alembic upgrade head` — apply all pending migrations |
| `make rollback` | `alembic downgrade -1` — undo the last migration |
| `make migration msg="..."` | Autogenerate a new migration from model changes |
| `make db-current` | Show which migration revision the DB is at |
| `make db-history` | Show full migration history |
| `make db-create` | Create `edutrack` DB and enable `uuid-ossp` extension |
| `make db-drop` | Drop the DB (prompts for confirmation) |
| `make db-reset` | Drop + recreate + migrate in one shot |
| `make check-db` | Run `\dt` in psql — list all tables |
| `make check-models` | Python import of all models, prints table names |
| `make health` | `curl /health` against the running server |
| `make clean` | Delete `.venv` and all `__pycache__` |

All `alembic` commands use `PYTHONPATH=.` so `import app.models` resolves
correctly. All uvicorn commands use the `.venv/bin/` binary, not the system Python.

---

## 16. Common Debugging Scenarios

### "ImportError: No module named 'app'"

You're running a script without setting `PYTHONPATH`. Always use:
```bash
PYTHONPATH=. .venv/bin/alembic ...
PYTHONPATH=. .venv/bin/python -c "..."
```
Or activate the venv and run from the `edutrack/` directory.

### "greenlet library required" when running Alembic

greenlet is needed for SQLAlchemy's async bridge. Install it:
```bash
.venv/bin/pip install greenlet
```
It is in `requirements.txt` but could be missing if you installed selectively.

### "relation does not exist" from PostgreSQL

The table doesn't exist — migrations haven't been applied. Run:
```bash
make migrate
```
If that says "no migrations to run", check that Alembic actually ran:
```bash
make db-current    # should show the revision ID, not "No current revision"
```

### "uuid_generate_v4() does not exist"

The `uuid-ossp` extension is not enabled on the database:
```bash
psql -d edutrack -c 'CREATE EXTENSION IF NOT EXISTS "uuid-ossp";'
```
`make db-create` does this automatically for new databases.

### "LLM service unavailable" (503)

Ollama isn't running. Check:
```bash
curl http://localhost:11434/api/tags    # list available models
```
If that fails, start Ollama. If it works but the model is wrong:
```bash
curl http://localhost:11434/api/tags | python3 -m json.tool
```
Check the model name matches what's in `.env` (`OLLAMA_MODEL=gemma3:4b`).
The model name is case-sensitive and must include the tag (`:4b`, not just `gemma3`).

### LLM Takes Forever / Times Out

The 120s timeout in `_call_ollama` is generous. If Gemma routinely times out:
- Check CPU load — Gemma 3 4B needs ~4GB RAM and is slow on CPU
- Consider switching to a smaller model (`OLLAMA_MODEL=gemma3:1b` in `.env`)
- For testing, use `dolphin-mistral:7b` which is also installed locally

### "Quiz already exists" When You Want to Regenerate

You need to delete the existing questions manually:
```bash
psql -d edutrack -c "DELETE FROM quiz_questions WHERE topic_id = 'your-topic-uuid';"
```
Then call `POST /api/topics/{id}/quiz/generate` again.

### SQLAlchemy "This session is already in a transaction" Error

This happens if you call `session.commit()` inside a `try` block but forget
to `rollback()` on the except path, then try to use the session again. The
fix is always:
```python
except SQLAlchemyError:
    await session.rollback()   # ← must be here
    raise HTTPException(...)
```

### Checking What's Actually in the DB

```bash
# List all syllabuses
psql -d edutrack -c "SELECT id, title, subject FROM syllabuses;"

# All topics for a syllabus
psql -d edutrack -c "SELECT id, title, status, order_index FROM topics WHERE syllabus_id = 'your-uuid';"

# Content for a topic
psql -d edutrack -c "SELECT id, content_type, length(body) FROM topic_contents WHERE topic_id = 'your-uuid';"

# Quiz questions for a topic
psql -d edutrack -c "SELECT id, question_type, question_text FROM quiz_questions WHERE topic_id = 'your-uuid';"

# All attempts for a topic
psql -d edutrack -c "SELECT id, score, total_questions, correct_answers, attempted_at FROM quiz_attempts WHERE topic_id = 'your-uuid' ORDER BY attempted_at DESC;"
```

### Viewing API Docs

With the server running (`make dev`), open:
- `http://localhost:8000/docs` — Swagger UI (interactive, can send requests)
- `http://localhost:8000/redoc` — ReDoc (better for reading)

### Turning On SQL Query Logging

In `app/database.py`, change `echo=False` to `echo=True`:
```python
engine = create_async_engine(settings.DATABASE_URL, echo=True, ...)
```
This prints every SQL statement SQLAlchemy executes to the console. Useful for
debugging N+1 queries or unexpected SELECTs. Turn it off before going to production.
