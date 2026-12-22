"""Render clusters and verdicts as plain text or Markdown."""

from __future__ import annotations

from .clustering import summary_line
from .models import Cluster, Verdict

MAX_TESTS_SHOWN = 8


def _tests(c: Cluster) -> list[str]:
    names = [f.test_id for f in c.failures[:MAX_TESTS_SHOWN]]
    if c.size > MAX_TESTS_SHOWN:
        names.append(f"... and {c.size - MAX_TESTS_SHOWN} more")
    return names


def render_text(clusters: list[Cluster], verdicts: dict[int, Verdict] | None = None) -> str:
    verdicts = verdicts or {}
    total = sum(c.size for c in clusters)
    out = [summary_line(total, clusters), ""]
    for c in clusters:
        rep = c.representative
        loc = f"{rep.file}:{rep.line}" if rep.file else "unknown location"
        out.append(f"[{c.id}] {c.size} failure(s)  {c.signature}")
        out.append(f"    location: {loc}")
        for t in _tests(c):
            out.append(f"    - {t}")
        v = verdicts.get(c.id)
        if v:
            out.append(f"    category:   {v.category.value} (confidence {v.confidence:.0%})")
            out.append(f"    root cause: {v.root_cause}")
            out.append(f"    fix:        {v.suggested_fix}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


_EMOJI = {
    "code_bug": "🐛",
    "test_bug": "🧪",
    "flaky": "🎲",
    "environment": "⚙️",
    "dependency": "📦",
    "unknown": "❓",
}

COMMENT_MARKER = "<!-- ci-failure-agent -->"


def render_markdown(clusters: list[Cluster], verdicts: dict[int, Verdict] | None = None) -> str:
    verdicts = verdicts or {}
    total = sum(c.size for c in clusters)
    out = [COMMENT_MARKER, "## CI failure analysis", "", f"**{summary_line(total, clusters)}**", ""]
    if verdicts:
        out += ["| # | Failures | Category | Confidence | Root cause |", "|---|---|---|---|---|"]
        for c in clusters:
            v = verdicts.get(c.id)
            if v:
                cat = f"{_EMOJI.get(v.category.value, '')} {v.category.value}"
                rc = v.root_cause.replace("|", "\\|").replace("\n", " ")
                out.append(f"| {c.id} | {c.size} | {cat} | {v.confidence:.0%} | {rc} |")
        out.append("")
    for c in clusters:
        v = verdicts.get(c.id)
        rep = c.representative
        out.append(f"### {c.id}. `{c.signature}`")
        if rep.file:
            out.append(f"Location: `{rep.file}:{rep.line}`")
        if v:
            out += ["", f"**Root cause:** {v.root_cause}"]
            out += ["", f"**Suggested fix:** {v.suggested_fix}"]
            if v.evidence:
                out += ["", "<details><summary>Evidence</summary>", ""]
                out += [f"- {e}" for e in v.evidence]
                out += ["", "</details>"]
        out += ["", f"<details><summary>{c.size} affected test(s)</summary>", ""]
        out += [f"- `{t}`" for t in _tests(c)]
        out += ["", "</details>", ""]
    return "\n".join(out).rstrip() + "\n"
