"""Runtime settings, read from the repository's root `.env` (never from the browser bundle).

GROQ_API_KEY / GEMINI_API_KEY / SUPABASE_* are read here and nowhere else. Values are never logged
or returned by any endpoint.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_publishable_key: str
    groq_api_key: str | None
    gemini_api_key: str | None
    groq_model: str
    gemini_model: str
    llm_enabled: bool
    llm_timeout_s: float
    cors_origins: tuple[str, ...]
    rate_limit_per_minute: int
    max_query_chars: int
    vocabulary_ttl_s: int

    @property
    def llm_configured(self) -> bool:
        return self.llm_enabled and bool(self.groq_api_key or self.gemini_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(REPO_ROOT / ".env", override=False)
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_PUBLISHABLE_KEY") or "").strip()
    if not url or not key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY must be set in the repository .env"
        )
    origins = os.getenv("MEDICINE_API_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    return Settings(
        supabase_url=url,
        supabase_publishable_key=key,
        groq_api_key=(os.getenv("GROQ_API_KEY") or "").strip() or None,
        gemini_api_key=(os.getenv("GEMINI_API_KEY") or "").strip() or None,
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
        llm_enabled=_bool(os.getenv("MEDICINE_LLM_ENABLED"), True),
        llm_timeout_s=float(os.getenv("MEDICINE_LLM_TIMEOUT_S", "15")),
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        rate_limit_per_minute=int(os.getenv("MEDICINE_RATE_LIMIT_PER_MINUTE", "20")),
        max_query_chars=300,
        vocabulary_ttl_s=3600,
    )
