"""Deterministic fake LLM for tests and offline runs."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any

from .base import LLMError, Message

Responder = Callable[[list[Message]], "str | dict[str, Any]"]


class FakeLLM:
    """Replays scripted responses, or delegates to a responder function.

    Responses may be strings or dicts (dicts are JSON-encoded). Every call's
    messages are recorded in ``calls`` so tests can assert on prompts.
    """

    name = "fake"

    def __init__(
        self,
        responses: Iterable[str | dict[str, Any]] | None = None,
        responder: Responder | None = None,
    ) -> None:
        self._responses = list(responses or [])
        self._responder = responder
        self.calls: list[list[Message]] = []

    def complete(self, messages: list[Message], *, json_mode: bool = False) -> str:
        self.calls.append(list(messages))
        if self._responder is not None:
            out = self._responder(messages)
        elif self._responses:
            out = self._responses.pop(0)
        else:
            raise LLMError("FakeLLM ran out of scripted responses")
        return out if isinstance(out, str) else json.dumps(out)
