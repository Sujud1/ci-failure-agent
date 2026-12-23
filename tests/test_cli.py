import json
from pathlib import Path

import pytest

from ci_failure_agent.cli import main

FIX = Path(__file__).parent / "fixtures"
XML = str(FIX / "shop_report.xml")


def test_help_and_version(capsys):
    assert main([]) == 0
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "cfa" in capsys.readouterr().out


def test_parse_text_and_json(capsys):
    assert main(["parse", XML]) == 0
    assert "tests/test_pricing.py::test_ten_percent" in capsys.readouterr().out
    assert main(["parse", XML, "--format", "json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 12


def test_cluster_formats(capsys, tmp_path):
    assert main(["cluster", XML]) == 0
    assert "12 failures -> 3 root causes" in capsys.readouterr().out
    assert main(["cluster", XML, "--format", "json"]) == 0
    assert [c["size"] for c in json.loads(capsys.readouterr().out)] == [5, 4, 3]
    out = tmp_path / "r.md"
    assert main(["cluster", XML, "--format", "markdown", "-o", str(out)]) == 0
    assert "## CI failure analysis" in out.read_text(encoding="utf-8")


def test_missing_file(capsys):
    assert main(["cluster", "nope.xml"]) == 2
    assert "error" in capsys.readouterr().err


def test_analyze_no_llm(capsys, sample_repo):
    assert main(["analyze", XML, "--repo", str(sample_repo), "--no-llm", "-v"]) == 0
    cap = capsys.readouterr()
    assert "category:   environment" in cap.out
    assert "mode=heuristic" in cap.err
    assert main(["analyze", XML, "--repo", str(sample_repo), "--no-llm", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["verdict"]["category"] == "code_bug"
    assert (
        main(["analyze", XML, "--repo", str(sample_repo), "--no-llm", "--format", "markdown"]) == 0
    )
    assert "| Category |" in capsys.readouterr().out


def test_analyze_without_key_notes_fallback(capsys, sample_repo, monkeypatch):
    monkeypatch.setattr("ci_failure_agent.cli.get_provider", lambda s: None)
    assert main(["analyze", XML, "--repo", str(sample_repo)]) == 0
    assert "GEMINI_API_KEY not set" in capsys.readouterr().err


def test_analyze_with_fake_llm(capsys, sample_repo, monkeypatch):
    from ci_failure_agent.llm import FakeLLM

    final = {
        "final": {
            "root_cause": "rc",
            "category": "flaky",
            "confidence": 0.5,
            "suggested_fix": "retry",
        }
    }
    monkeypatch.setattr(
        "ci_failure_agent.cli.get_provider", lambda s: FakeLLM(responder=lambda m: final)
    )
    assert main(["analyze", XML, "--repo", str(sample_repo), "--mode", "llm", "-v"]) == 0
    assert capsys.readouterr().out.count("category:   flaky") == 3
    # hybrid (default): confident rules keep env/import categories, LLM fix everywhere
    assert main(["analyze", XML, "--repo", str(sample_repo), "--no-require-diff"]) == 0
    out = capsys.readouterr().out
    assert out.count("category:   flaky") == 1 and "category:   environment" in out
    assert out.count("fix:        retry") == 3


def test_analyze_bad_repo(capsys):
    assert main(["analyze", XML, "--repo", "does/not/exist", "--no-llm"]) == 2


def test_comment_dry_run_and_errors(capsys, tmp_path, monkeypatch):
    body = tmp_path / "r.md"
    body.write_text("report", encoding="utf-8")
    assert main(["comment", str(body), "--repo", "o/r", "--pr", "3", "--dry-run"]) == 0
    assert "[dry-run] would post to o/r#3" in capsys.readouterr().out
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert main(["comment", str(body), "--repo", "o/r", "--pr", "3"]) == 2
    assert main(["comment", str(tmp_path / "missing.md"), "--repo", "o/r", "--pr", "3"]) == 2


def test_comment_posts(capsys, tmp_path, monkeypatch):
    from ci_failure_agent import github

    body = tmp_path / "r.md"
    body.write_text("report", encoding="utf-8")
    calls = {}

    def fake(repo, pr, text, token):
        calls.update(repo=repo, pr=pr, token=token)
        return {"action": "created", "id": 1, "url": "u"}

    monkeypatch.setattr(github, "upsert_pr_comment", fake)
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    assert main(["comment", str(body), "--repo", "o/r", "--pr", "3"]) == 0
    assert calls == {"repo": "o/r", "pr": 3, "token": "tok"}

    def boom(*a):
        raise github.GitHubError("nope")

    monkeypatch.setattr(github, "upsert_pr_comment", boom)
    assert main(["comment", str(body), "--repo", "o/r", "--pr", "3"]) == 1
