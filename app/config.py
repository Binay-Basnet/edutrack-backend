from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "gemma3:4b"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
