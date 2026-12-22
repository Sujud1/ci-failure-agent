from ci_failure_agent.models import Category, Cluster, Failure, Verdict
from ci_failure_agent.report import COMMENT_MARKER, render_markdown, render_text


def _cluster(n=10):
    fs = [Failure(f"t{i}", "E", "m", file="a.py", line=3) for i in range(n)]
    return Cluster(1, "E: m", fs)


def _verdict():
    return Verdict("bad | pipe", Category.CODE_BUG, 0.82, "fix it", evidence=["saw x"])


def test_text_report_with_and_without_verdict():
    c = _cluster()
    txt = render_text([c])
    assert txt.startswith("10 failures -> 1 root cause")
    assert "... and 2 more" in txt and "a.py:3" in txt
    txt = render_text([c], {1: _verdict()})
    assert "code_bug (confidence 82%)" in txt and "fix it" in txt


def test_markdown_report():
    c = _cluster(2)
    c.failures[0].file = None
    c.failures[1].file = None
    md = render_markdown([c], {1: _verdict()})
    assert md.startswith(COMMENT_MARKER)
    assert "| 1 | 2 | 🐛 code_bug | 82% | bad \\| pipe |" in md
    assert "<summary>Evidence</summary>" in md
    assert "Location" not in md
    assert "Root cause" not in render_markdown([_cluster(1)])
