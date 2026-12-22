"""Configuration loaded from environment / .env (never committed)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MODEL = "gemini-3.5-flash-lite"


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str | None
    model: str

    @property
    def has_llm(self) -> bool:
        return bool(self.gemini_api_key)


def load_settings(env_file: str | Path | None = None) -> Settings:
    """Read settings, loading a .env file first if python-dotenv is available."""
    try:
        from dotenv import load_dotenv

        load_dotenv(env_file or Path.cwd() / ".env", override=False)
    except ImportError:  # pragma: no cover - dotenv is a hard dependency
        pass
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or None
    return Settings(gemini_api_key=key, model=os.environ.get("CFA_MODEL", DEFAULT_MODEL))
