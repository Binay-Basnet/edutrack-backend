from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers.chat import router as chat_router
from app.routers.quiz import router as quiz_router
from app.routers.syllabuses import router as syllabuses_router
from app.routers.topics import router as topics_router

app = FastAPI(title="EduTrack", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(syllabuses_router, prefix="/api")
app.include_router(topics_router, prefix="/api")
app.include_router(quiz_router, prefix="/api")
app.include_router(chat_router, prefix="/api")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}
