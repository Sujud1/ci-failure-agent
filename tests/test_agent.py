import json
from pathlib import Path

from ci_failure_agent.agent import (
    RepoTools,
    TriageAgent,
    describe_cluster,
    parse_json_reply,
)
from ci_failure_agent.clustering import cluster_failures
from ci_failure_agent.llm import FakeLLM, LLMError
from ci_failure_agent.models import Category, Cluster, Failure
from ci_failure_agent.parsers import parse_junit

FIX = Path(__file__).parent / "fixtures"

FINAL = {
    "root_cause": "apply_discount adds the discount instead of subtracting it.",
    "category": "code_bug",
    "confidence": 0.9,
    "suggested_fix": "In src/shop/pricing.py use (1 - percent / 100).",
    "evidence": ["git diff shows 1 - percent -> 1 + percent"],
    "files": ["src/shop/pricing.py"],
}


def _pricing_cluster():
    return cluster_failures(parse_junit(FIX / "shop_report.xml"))[0]


def test_parse_json_reply_variants():
    assert parse_json_reply('{"a": 1}') == {"a": 1}
    assert parse_json_reply('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_reply('Sure! {"a": 1} hope it helps') == {"a": 1}
    assert parse_json_reply("nope") is None
    assert parse_json_reply("[1, 2]") is None


def test_describe_cluster_contains_key_facts():
    c = _pricing_cluster()
    text = describe_cluster(c)
    assert "5 failing test(s)" in text
    assert "apply_discount" in text
    assert "tests/test_pricing.py::test_ten_percent" in text
    assert "Other messages" in text
    big = Cluster(1, "sig", [Failure(f"t{i}", "E", "m") for i in range(20)])
    assert "(+5 more)" in describe_cluster(big)


def test_agent_uses_tools_then_answers(sample_repo):
    llm = FakeLLM(
        [
            {"thought": "look", "tool": "read_source", "args": {"path": "src/shop/pricing.py"}},
            {"thought": "diff", "tool": "git_diff", "args": {}},
            {"thought": "done", "final": FINAL},
        ]
    )
    res = TriageAgent(llm, RepoTools(sample_repo), require_diff=False).analyze(_pricing_cluster())
    assert res.mode == "llm"
    assert res.verdict.category is Category.CODE_BUG
    assert res.verdict.confidence == 0.9
    assert [s.tool for s in res.steps] == ["read_source", "git_diff"]
    # the observation of the diff tool was fed back to the model
    last_prompt = llm.calls[-1][-1].content
    assert last_prompt.startswith("Observation from git_diff")
    assert "1 + percent" in last_prompt
    # system prompt documents the tools
    assert "read_test(test_id: str)" in llm.calls[0][0].content
    assert json.dumps(res.to_dict())


def test_agent_recovers_from_bad_json_and_bad_category(sample_repo):
    bad_cat = dict(FINAL, category="mystery")
    llm = FakeLLM(
        ["not json", {"final": bad_cat}, "```json\n" + json.dumps({"final": FINAL}) + "```"]
    )
    res = TriageAgent(llm, RepoTools(sample_repo), require_diff=False).analyze(_pricing_cluster())
    assert res.mode == "llm" and res.verdict.category is Category.CODE_BUG
    assert "Not valid JSON" in llm.calls[1][-1].content
    assert "category must be one of" in llm.calls[2][-1].content


def test_agent_unknown_tool_and_missing_tool(sample_repo):
    llm = FakeLLM(
        [
            {"tool": "delete_everything", "args": {}},
            {"thought": "hmm"},
            {"final": FINAL},
        ]
    )
    res = TriageAgent(llm, RepoTools(sample_repo), require_diff=False).analyze(_pricing_cluster())
    assert res.steps[0].observation.startswith("ERROR: unknown tool")
    assert res.mode == "llm"


def test_agent_budget_forces_final(sample_repo):
    def responder(msgs):
        if "budget exhausted" in msgs[-1].content:
            return {"final": FINAL}
        return {"tool": "list_files", "args": {}}

    llm = FakeLLM(responder=responder)
    res = TriageAgent(llm, RepoTools(sample_repo), max_steps=3, require_diff=False).analyze(
        _pricing_cluster()
    )
    assert len(res.steps) == 3 and res.mode == "llm"


def test_agent_gives_up_to_heuristic(sample_repo):
    llm = FakeLLM(responder=lambda m: "garbage")
    res = TriageAgent(llm, RepoTools(sample_repo), max_steps=2).analyze(_pricing_cluster())
    assert res.mode == "heuristic-fallback" and res.error
    # never produces a final even after budget
    llm = FakeLLM(responder=lambda m: {"tool": "list_files", "args": {}})
    res = TriageAgent(llm, RepoTools(sample_repo), max_steps=1).analyze(_pricing_cluster())
    assert res.mode == "heuristic-fallback"


def test_agent_llm_error_falls_back(sample_repo):
    class Boom:
        name = "boom"

        def complete(self, messages, json_mode=False):
            raise LLMError("quota")

    res = TriageAgent(Boom(), RepoTools(sample_repo)).analyze(_pricing_cluster())
    assert res.mode == "heuristic-fallback" and res.error == "quota"


def test_no_llm_uses_heuristics(sample_repo):
    clusters = cluster_failures(parse_junit(FIX / "shop_report.xml"))
    res = TriageAgent(None, RepoTools(sample_repo)).analyze_all(clusters)
    cats = [r.verdict.category for r in res]
    assert cats == [Category.CODE_BUG, Category.ENVIRONMENT, Category.CODE_BUG]
    assert all(r.mode == "heuristic" for r in res)


# ---------------- requirement gate: git diff + dependency files ----------------
from ci_failure_agent.agent.agent import is_dependency_file  # noqa: E402


def _bump_dependency(repo):
    """Add a dependency file change on top of the sample repo's buggy commit."""
    from tests.conftest import _git

    (repo / "requirements.txt").write_text("fakelib==1.0\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "add reqs")
    (repo / "requirements.txt").write_text("fakelib==2.0\n", encoding="utf-8")


def test_is_dependency_file():
    for p in [
        "requirements.txt",
        "requirements-dev.txt",
        "a/pyproject.toml",
        "poetry.lock",
        "package.json",
        "vendor/site-packages/lib/x.py",
        "go.mod",
        r"sub\Cargo.toml",
    ]:
        assert is_dependency_file(p), p
    for p in ["src/app.py", "tests/test_x.py", "README.md"]:
        assert not is_dependency_file(p), p


def test_gate_requires_git_diff_then_dependency_reads(sample_repo):
    _bump_dependency(sample_repo)
    llm = FakeLLM(
        [
            {"final": FINAL},  # rejected: no git_diff yet
            {"tool": "git_diff", "args": {}},
            {"final": FINAL},  # rejected: requirements.txt changed but not read
            {"tool": "read_source", "args": {"path": "requirements.txt"}},
            {"final": FINAL},
        ]
    )
    res = TriageAgent(llm, RepoTools(sample_repo)).analyze(_pricing_cluster())
    assert res.mode == "llm"
    assert [s.tool for s in res.steps] == ["git_diff", "read_source"]
    assert "you must call git_diff()" in llm.calls[1][-1].content
    assert 'read_source({"path": "requirements.txt"' in llm.calls[3][-1].content
    assert "fakelib==2.0" in res.steps[1].observation


def test_gate_auto_runs_checks_when_model_refuses(sample_repo):
    _bump_dependency(sample_repo)
    llm = FakeLLM(responder=lambda m: {"final": FINAL})
    res = TriageAgent(llm, RepoTools(sample_repo)).analyze(_pricing_cluster())
    assert res.mode == "llm"
    assert [(s.tool, s.thought) for s in res.steps] == [
        ("git_diff", "required check (auto)"),
        ("read_source", "required check (auto)"),
    ]
    assert "required checks were run for you" in llm.calls[-1][-1].content


def test_gate_auto_runs_checks_when_budget_exhausted(sample_repo):
    _bump_dependency(sample_repo)

    def responder(msgs):
        if "budget exhausted" in msgs[-1].content:
            return {"final": FINAL}
        return {"tool": "list_files", "args": {}}

    llm = FakeLLM(responder=responder)
    res = TriageAgent(llm, RepoTools(sample_repo), max_steps=2).analyze(_pricing_cluster())
    assert [s.tool for s in res.steps] == ["list_files", "list_files", "git_diff", "read_source"]
    assert res.mode == "llm"


def test_gate_counts_unreadable_dependency_file(sample_repo):
    """A deleted dependency file can't be read; the attempt must still satisfy the gate."""
    from tests.conftest import _git

    (sample_repo / "requirements.txt").write_text("x\n", encoding="utf-8")
    _git(sample_repo, "add", "-A")
    _git(sample_repo, "commit", "-q", "-m", "reqs")
    (sample_repo / "notes.txt").write_text("n\n", encoding="utf-8")
    _git(sample_repo, "add", "-A")
    _git(sample_repo, "commit", "-q", "-m", "notes")  # HEAD~1 now has requirements.txt
    (sample_repo / "requirements.txt").unlink()
    llm = FakeLLM(responder=lambda m: {"final": FINAL})
    res = TriageAgent(llm, RepoTools(sample_repo)).analyze(_pricing_cluster())
    assert res.mode == "llm" and res.steps[-1].observation.startswith("ERROR")
