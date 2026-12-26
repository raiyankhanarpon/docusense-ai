"""Application configuration loaded from environment variables."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(BASE_DIR.parent / ".env"), str(BASE_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "DocuSense AI — Document Intelligence System"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    STORAGE_DIR: str = str(BASE_DIR / "data" / "uploads")
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'data' / 'doc_intelligence.db').as_posix()}"
    MAX_UPLOAD_SIZE_MB: int = 50
    WORKER_CONCURRENCY: int = 4

    # OCR Settings (auto-enabled on Render free tier unless explicitly set to false)
    OCR_ENABLED: bool = True
    OCR_LOW_MEMORY_MODE: bool = os.environ.get("RENDER", "").lower() == "true"
    OCR_LOW_TEXT_THRESHOLD: int = 30
    OCR_DPI: int = 200
    OCR_LOW_CONFIDENCE_THRESHOLD: float = 0.70

    # Validation Settings
    AMOUNT_TOLERANCE: float = 0.02
    MAX_TAX_RATE: float = 0.40

    # LLM Extraction Settings
    LLM_PROVIDER: str = "auto"  # auto | gemini | openai | anthropic | heuristic
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.0-flash"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-3-5-sonnet-20241022"
    LLM_TIMEOUT_SECONDS: int = 30

    # Embedding Settings
    EMBEDDING_PROVIDER: str = "auto"  # auto | openai | gemini | local
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"
    EMBEDDING_DIM: int = 384

    # Security / CORS
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"
    ALLOWED_EXTENSIONS: str = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"

    # Production optional Redis URL (documented upgrade path)
    REDIS_URL: str = ""

    @property
    def storage_path(self) -> Path:
        p = Path(self.STORAGE_DIR)
        if not p.is_absolute():
            p = (BASE_DIR / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def allowed_extensions_set(self) -> set:
        return {e.strip().lower() for e in self.ALLOWED_EXTENSIONS.split(",") if e.strip()}

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
