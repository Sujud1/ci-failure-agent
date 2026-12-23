import pytest

from ci_failure_agent.agent.tools import RepoTools, ToolError


def test_resolve_ci_absolute_paths(sample_repo):
    t = RepoTools(sample_repo)
    assert t.rel(t.resolve("/home/runner/work/shop/shop/src/shop/db.py")) == "src/shop/db.py"
    assert t.rel(t.resolve(r"C:\a\b\src\shop\db.py")) == "src/shop/db.py"
    assert t.rel(t.resolve("src/shop/db.py")) == "src/shop/db.py"
    with pytest.raises(ToolError):
        t.resolve("../../etc/passwd")
    with pytest.raises(ToolError):
        t.resolve("")
    with pytest.raises(ToolError):
        RepoTools(sample_repo / "nope")


def test_read_source_marks_line(sample_repo):
    t = RepoTools(sample_repo)
    out = t.read_source("src/shop/db.py", 12, context=2)
    assert ">>   12 |     url = os.environ" in out
    assert "lines 10-13" in out
    assert "lines 1-" in t.read_source("src/shop/db.py", None)
    assert "ERROR" in t.call("read_source", {"path": "src/shop"})


def test_read_test_function_and_class_method(sample_repo):
    t = RepoTools(sample_repo)
    out = t.read_test("tests/test_pricing.py::test_ten_percent")
    assert "from shop.pricing import apply_discount" in out
    assert "apply_discount(100, 10) == 90.0" in out
    out = t.read_test("tests/test_pricing.py::TestEdge::test_zero[case1]")
    assert "@staticmethod" in out and "test_zero" in out
    assert "test_pricing.py" in t.read_test("tests/test_pricing.py")
    assert "not found" in t.call("read_test", {"test_id": "tests/test_pricing.py::nope"})


def test_read_test_syntax_error(sample_repo):
    (sample_repo / "tests/test_bad.py").write_text("def test_x(:\n    pass\n")
    out = RepoTools(sample_repo).read_test("tests/test_bad.py::test_x")
    assert "syntax error" in out


def test_search_and_list(sample_repo):
    t = RepoTools(sample_repo)
    assert "src/shop/db.py:12:" in t.search_repo("DATABASE_URL")
    assert "no matches" in t.search_repo("zzz_nothing")
    assert "src/shop/pricing.py" in t.search_repo("apply_discount(", glob="*.py")  # invalid regex
    assert len(t.search_repo("e", glob="*", max_results=2).splitlines()) == 3
    files = t.list_files()
    assert "src/shop/db.py" in files and ".git" not in files
    assert "tests/test_pricing.py" in t.list_files("tests")


def test_git_diff_and_commits(sample_repo):
    t = RepoTools(sample_repo)
    diff = t.git_diff()
    assert "-    return round(price * (1 - percent / 100), 2)" in diff
    assert "+    return round(price * (1 + percent / 100), 2)" in diff
    assert "pricing.py" in t.git_diff(path="src/shop/pricing.py")
    assert "no changes" in t.git_diff(path="src/shop/db.py")
    assert "tweak pricing" in t.recent_commits(2)
    assert t.changed_paths() == ["src/shop/pricing.py"]
    assert t.changed_paths("bad ref;") == []
    assert "invalid git ref" in t.call("git_diff", {"base": "HEAD; rm -rf /"})


def test_git_diff_single_commit_and_no_git(tmp_path, sample_repo):
    import subprocess

    one = tmp_path / "one"
    one.mkdir()
    (one / "a.py").write_text("x = 1\n")
    t = RepoTools(one)
    assert "not a git repository" in t.git_diff()
    assert t.recent_commits() == "no git history"
    subprocess.run(["git", "-C", str(one), "init", "-q"], check=True)
    assert "not a git repository" in t.git_diff() or "no changes" in t.git_diff()


def test_call_unknown_and_bad_args(sample_repo):
    t = RepoTools(sample_repo)
    assert "unknown tool" in t.call("rm", {})
    assert "bad arguments" in t.call("read_source", {"nope": 1})
