"""Tests for the benchmark runner's LLM bookkeeping (eval/run_eval.py)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import run_eval  # noqa: E402

from ci_failure_agent.llm import FakeLLM, LLMFatalError  # noqa: E402


def _bug(bug, llm_cat, rule_cat, rule_conf, fix):
    v = lambda cat, conf, f: {  # noqa: E731
        "root_cause": "rc", "category": cat, "confidence": conf, "suggested_fix": f,
        "evidence": [], "files": [],
    }  # fmt: skip
    return {
        "bug": bug, "detected": True, "mode": "llm",
        "llm_verdict": v(llm_cat, 0.9, fix), "rule_verdict": v(rule_cat, rule_conf, "rule fix"),
    }  # fmt: skip


def _doc():
    sc = {"scenario": "s", "bugs": ["wx_dependency", "tasks_test_bug"], "failures": 4,
          "clusters": 2, "pairwise": {"f1": 1.0}, "ari": 1.0, "purity": 1.0,
          "count_exact": True}  # fmt: skip
    per_bug = [
        # confident rule (0.45 < 0.5 is NOT confident) -> LLM category kept
        _bug("wx_dependency", "code_bug", "dependency", 0.45, "use timeout_s in client.py"),
        _bug("tasks_test_bug", "code_bug", "test_bug", 0.6, "update the test expectation"),
    ]
    return {
        "mode": "llm (m)",
        "summary": {"fallbacks": 0, "cluster_fallbacks": 0},
        "scenarios": [{**sc, "per_bug": per_bug}],
    }


def test_derive_hybrid_uses_saved_verdicts():
    out = run_eval.derive_hybrid(_doc())
    dep, tb = out["scenarios"][0]["per_bug"]
    assert (dep["predicted_category"], dep["category_source"]) == ("code_bug", "llm")
    assert not dep["category_correct"]
    assert (tb["predicted_category"], tb["category_source"]) == ("test_bug", "rules")
    assert tb["category_correct"] and tb["suggested_fix"] == "update the test expectation"
    assert dep["fix_score"] == 1.0  # LLM fix kept: mentions client.py and timeout_s


def test_derive_hybrid_rejects_missing_verdicts():
    doc = _doc()
    del doc["scenarios"][0]["per_bug"][0]["llm_verdict"]
    with pytest.raises(SystemExit):
        run_eval.derive_hybrid(doc)


def test_write_derived_hybrid_refuses_fallbacks(tmp_path):
    import json

    src = tmp_path / "llm.json"
    for key in ("fallbacks", "cluster_fallbacks"):  # scored bug, or any analyzed cluster
        doc = _doc()
        doc["summary"][key] = 1
        src.write_text(json.dumps(doc))
        assert run_eval.write_derived_hybrid(src) == 1, key
    doc = _doc()
    del doc["summary"]["cluster_fallbacks"]  # old format without per-cluster checks
    src.write_text(json.dumps(doc))
    assert run_eval.write_derived_hybrid(src) == 1
    assert run_eval.write_derived_hybrid(tmp_path / "missing.json") == 2


def test_throttled_enforces_budget():
    t = run_eval.Throttled(FakeLLM(["a", "b", "c"]), delay=0, budget=2)
    assert t.complete([]) == "a" and t.complete([]) == "b"
    with pytest.raises(LLMFatalError, match="budget"):
        t.complete([])
    assert t.requests == 2


def test_llm_run_saves_verdicts_and_hybrid_derives(monkeypatch, tmp_path):
    """End to end on a real scenario with a fake LLM: saved verdicts -> derived hybrid."""
    monkeypatch.setattr(run_eval, "WORK", tmp_path / "work")
    sc = next(s for s in run_eval.SCENARIOS if s.id == "weather-env")
    final = {"final": {"root_cause": "x", "category": "code_bug", "confidence": 0.9,
                       "suggested_fix": "export WEATHER_API_KEY in the CI env"}}  # fmt: skip
    llm = run_eval.Throttled(FakeLLM(responder=lambda m: final), delay=0)
    r = run_eval.run_scenario(sc, llm, max_steps=4, agent_mode="llm")
    (b,) = r["per_bug"]
    assert b["mode"] == "llm" and b["predicted_category"] == "code_bug"
    assert b["rule_verdict"]["category"] == "environment"
    assert b["tools"][0] == "git_diff"  # the answer gate ran the diff first
    (cv,) = r["cluster_verdicts"]
    assert cv["mode"] == "llm" and cv["scored_for"] == ["wx_missing_env"]
    doc = {"mode": "llm (fake)", "summary": {"fallbacks": 0}, "scenarios": [r]}
    (h,) = run_eval.derive_hybrid(doc)["scenarios"][0]["per_bug"]
    assert (h["predicted_category"], h["category_source"]) == ("environment", "rules")
    assert h["category_correct"] and h["fix_score"] == b["fix_score"]


def test_unscored_cluster_fallback_is_counted(monkeypatch, tmp_path):
    """tasks-flaky splits 1 bug into 2 clusters: a fallback in the unscored one must count."""
    monkeypatch.setattr(run_eval, "WORK", tmp_path / "work")
    sc = next(s for s in run_eval.SCENARIOS if s.id == "tasks-flaky")
    final = {"final": {"root_cause": "x", "category": "flaky", "confidence": 0.9,
                       "suggested_fix": "use job.wait()"}}  # fmt: skip
    seen = []

    def responder(msgs):
        # the first cluster gets real answers; the second only ever gets garbage
        key = msgs[1].content
        if key not in seen:
            seen.append(key)
        return final if seen.index(key) == 0 else "not json"

    llm = run_eval.Throttled(FakeLLM(responder=responder), delay=0)
    r = run_eval.run_scenario(sc, llm, max_steps=3, agent_mode="llm")
    assert sorted(cv["mode"] for cv in r["cluster_verdicts"]) == ["heuristic-fallback", "llm"]
    s = run_eval.summarize([r])
    assert s["clusters_analyzed"] == 2 and s["clusters_scored"] == 1
    assert s["cluster_fallbacks"] == 1
    assert s["fallbacks"] == (r["per_bug"][0]["mode"] == "heuristic-fallback")


def test_scrub_paths_removes_checkout_prefix_in_every_spelling():
    root = Path("C:/Users/someone/work/ci-failure-agent")
    native = str(root)
    text = "\n".join(
        [
            f"from 'inventory.stock' ({native}\\eval\\.work\\x\\stock.py)",
            f"{root.as_posix()}/eval/.work/x/stock.py",
            json.dumps(f"{native}\\eval\\.work\\x\\stock.py"),
            f"{native.lower()}\\eval\\x.py",
        ]
    )
    out = run_eval.scrub_paths(text, root)
    assert "someone" not in out
    assert "(eval\\.work\\x\\stock.py)" in out
    assert "eval/.work/x/stock.py" in out
    assert json.loads(out.splitlines()[2]) == "eval\\.work\\x\\stock.py"
