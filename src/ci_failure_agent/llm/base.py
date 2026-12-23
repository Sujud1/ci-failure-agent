"""Provider-agnostic LLM interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


class LLMError(RuntimeError):
    """Raised when a provider call fails irrecoverably."""


class LLMFatalError(LLMError):
    """Retrying cannot help: unknown model, bad key, or the daily quota is used up."""


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    def complete(self, messages: list[Message], *, json_mode: bool = False) -> str:
        """Return the assistant's reply text for the conversation."""
        ...
