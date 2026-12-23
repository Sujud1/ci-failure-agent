"""LLM provider abstraction."""

from __future__ import annotations

from .base import LLMError, LLMFatalError, LLMProvider, Message
from .fake import FakeLLM


def get_provider(settings=None) -> LLMProvider | None:
    """Return the configured real provider, or None when no API key is set."""
    from ..config import load_settings

    settings = settings or load_settings()
    if not settings.has_llm:
        return None
    from .gemini import GeminiProvider

    return GeminiProvider(api_key=settings.gemini_api_key, model=settings.model)


__all__ = ["FakeLLM", "LLMError", "LLMFatalError", "LLMProvider", "Message", "get_provider"]
