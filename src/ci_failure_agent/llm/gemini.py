"""Google Gemini provider (google-genai SDK)."""

from __future__ import annotations

import time

from .base import LLMError, Message


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        *,
        max_retries: int = 5,
        temperature: float = 0.1,
        timeout_s: float = 90.0,
        client=None,
    ) -> None:
        self.model = model
        self.max_retries = max_retries
        self.temperature = temperature
        if client is None:
            try:
                from google import genai
            except ImportError as e:  # pragma: no cover - depends on extras
                raise LLMError(
                    "google-genai is not installed: pip install 'ci-failure-agent[gemini]'"
                ) from e
            client = genai.Client(api_key=api_key, http_options={"timeout": int(timeout_s * 1000)})
        self._client = client

    def complete(self, messages: list[Message], *, json_mode: bool = False) -> str:
        system = "\n\n".join(m.content for m in messages if m.role == "system") or None
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role != "system"
        ]
        config: dict = {"temperature": self.temperature}
        if system:
            config["system_instruction"] = system
        if json_mode:
            config["response_mime_type"] = "application/json"

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = self._client.models.generate_content(
                    model=self.model, contents=contents, config=config
                )
                text = getattr(resp, "text", None)
                if not text:
                    raise LLMError("empty response from Gemini")
                return text
            except Exception as e:  # noqa: BLE001 - SDK raises many types
                last_err = e
                if attempt < self.max_retries - 1:
                    time.sleep(2 ** (attempt + 1))  # 2, 4, 8, 16s: rides out 429/503 spikes
        raise LLMError(f"Gemini call failed after {self.max_retries} attempts: {last_err}")
