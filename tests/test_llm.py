from types import SimpleNamespace

import pytest

from ci_failure_agent.config import Settings, load_settings
from ci_failure_agent.llm import FakeLLM, LLMError, LLMProvider, Message, get_provider
from ci_failure_agent.llm.gemini import GeminiProvider


def test_fake_llm_scripted_and_records_calls():
    llm = FakeLLM(["hi", {"a": 1}])
    assert isinstance(llm, LLMProvider)
    assert llm.complete([Message("user", "x")]) == "hi"
    assert llm.complete([Message("user", "y")]) == '{"a": 1}'
    assert len(llm.calls) == 2
    with pytest.raises(LLMError):
        llm.complete([Message("user", "z")])


def test_fake_llm_responder():
    llm = FakeLLM(responder=lambda msgs: {"echo": msgs[-1].content})
    assert llm.complete([Message("user", "ping")]) == '{"echo": "ping"}'


def test_load_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("CFA_MODEL", "m1")
    s = load_settings(tmp_path / "missing.env")
    assert not s.has_llm and s.model == "m1"
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=abc\n")
    s = load_settings(env)
    assert s.has_llm
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def test_get_provider_none_without_key():
    assert get_provider(Settings(gemini_api_key=None, model="m")) is None


class _FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.kwargs = []

    def generate_content(self, **kwargs):
        self.kwargs.append(kwargs)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(text=out)


def test_gemini_provider_maps_messages(monkeypatch):
    models = _FakeModels(["ok"])
    p = GeminiProvider("k", "gm", client=SimpleNamespace(models=models))
    out = p.complete(
        [Message("system", "sys"), Message("user", "u"), Message("assistant", "a")],
        json_mode=True,
    )
    assert out == "ok"
    kw = models.kwargs[0]
    assert kw["model"] == "gm"
    assert kw["config"]["system_instruction"] == "sys"
    assert kw["config"]["response_mime_type"] == "application/json"
    assert [c["role"] for c in kw["contents"]] == ["user", "model"]


def test_gemini_provider_retries_then_fails(monkeypatch):
    monkeypatch.setattr("ci_failure_agent.llm.gemini.time.sleep", lambda s: None)
    models = _FakeModels([RuntimeError("boom"), "", RuntimeError("x")])
    p = GeminiProvider("k", client=SimpleNamespace(models=models), max_retries=3)
    with pytest.raises(LLMError):
        p.complete([Message("user", "u")])
    models = _FakeModels([RuntimeError("boom"), "fine"])
    p = GeminiProvider("k", client=SimpleNamespace(models=models), max_retries=3)
    assert p.complete([Message("user", "u")]) == "fine"


def test_get_provider_builds_gemini_with_key():
    pytest.importorskip("google.genai")
    p = get_provider(Settings(gemini_api_key="dummy-key", model="gemini-x"))
    assert isinstance(p, GeminiProvider) and p.model == "gemini-x"


def test_response_text_falls_back_to_parts():
    from ci_failure_agent.llm.gemini import response_text

    part = lambda t: SimpleNamespace(text=t)  # noqa: E731
    cand = SimpleNamespace(content=SimpleNamespace(parts=[part('{"a": 1}'), part("")]))
    # MALFORMED_FUNCTION_CALL: .text empty but the parts hold the JSON
    assert response_text(SimpleNamespace(text="", candidates=[cand])) == '{"a": 1}'
    assert response_text(SimpleNamespace(text="ok", candidates=[])) == "ok"

    class Raises:
        candidates = None

        @property
        def text(self):
            raise ValueError("no text")

    assert response_text(Raises()) == ""
    empty = SimpleNamespace(content=SimpleNamespace(parts=None))
    assert response_text(SimpleNamespace(text=None, candidates=[empty])) == ""


def test_gemini_fatal_errors_are_not_retried(monkeypatch):
    from ci_failure_agent.llm import LLMFatalError

    monkeypatch.setattr("ci_failure_agent.llm.gemini.time.sleep", lambda s: None)
    quota = RuntimeError("429 RESOURCE_EXHAUSTED. Generate content requests per day limit")
    models = _FakeModels([quota, "never reached"])
    p = GeminiProvider("k", client=SimpleNamespace(models=models), max_retries=5)
    with pytest.raises(LLMFatalError, match="not retryable"):
        p.complete([Message("user", "u")])
    assert len(models.kwargs) == 1
    models = _FakeModels([RuntimeError("404 NOT_FOUND model retired")])
    with pytest.raises(LLMFatalError):
        GeminiProvider("k", client=SimpleNamespace(models=models)).complete([Message("user", "u")])
