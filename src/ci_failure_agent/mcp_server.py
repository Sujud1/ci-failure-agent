"""MCP server exposing the parser, clustering and analysis as tools.

Run with ``cfa-mcp`` (stdio transport). Register with Claude Code::

    claude mcp add ci-failure-agent -- cfa-mcp
"""

from __future__ import annotations

from typing import Any

from .agent import RepoTools, TriageAgent
from .clustering import DEFAULT_THRESHOLD, cluster_failures, summary_line
from .config import load_settings
from .llm import get_provider
from .models import Failure
from .parsers import parse_paths, parse_text
from .report import render_markdown

INSTRUCTIONS = (
    "Tools for triaging failing CI runs. Typical flow: call analyze_ci_failures with the "
    "JUnit XML / CI log paths (or pasted log text) and the repository root. Use "
    "parse_ci_failures or cluster_ci_failures for cheaper, LLM-free inspection."
)


def _load(paths: list[str] | None, text: str | None) -> list[Failure]:
    if not paths and not text:
        raise ValueError("provide `paths` (report/log files or directories) or `text`")
    failures = parse_paths(list(paths)) if paths else []
    if text:
        failures += parse_text(text, source="<text>")
    return failures


def parse_ci_failures(paths: list[str] | None = None, text: str | None = None) -> dict[str, Any]:
    """Extract failing tests from JUnit XML reports and/or raw CI logs.

    Args:
        paths: report/log files or directories (searched for *.xml, *.log, *.txt).
        text: raw JUnit XML or console log content, as an alternative to paths.
    """
    failures = _load(paths, text)
    return {"count": len(failures), "failures": [f.to_dict() for f in failures]}


def cluster_ci_failures(
    paths: list[str] | None = None,
    text: str | None = None,
    threshold: float = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    """Group failures that share a root cause (e.g. "12 failures -> 3 root causes").

    Args:
        paths: report/log files or directories.
        text: raw report/log content, as an alternative to paths.
        threshold: similarity needed to merge groups (0-1, higher = more clusters).
    """
    failures = _load(paths, text)
    clusters = cluster_failures(failures, threshold=threshold)
    return {
        "summary": summary_line(len(failures), clusters),
        "clusters": [
            {
                "id": c.id,
                "signature": c.signature,
                "size": c.size,
                "tests": [f.test_id for f in c.failures],
                "representative": c.representative.to_dict(),
            }
            for c in clusters
        ],
    }


def analyze_ci_failures(
    paths: list[str] | None = None,
    text: str | None = None,
    repo: str = ".",
    use_llm: bool = True,
    max_clusters: int = 5,
    max_steps: int = 8,
    output: str = "json",
    mode: str = "hybrid",
    _llm: Any = None,
) -> dict[str, Any] | str:
    """Parse, cluster and explain each root cause with a category and suggested fix.

    Args:
        paths: report/log files or directories.
        text: raw report/log content, as an alternative to paths.
        repo: repository root that the tests ran against (used to read code and git diff).
        use_llm: use the configured LLM agent (Gemini); false = rule-based analysis.
        mode: "hybrid" (rules pick the category when confident, LLM writes the fix),
            "llm" (LLM only) or "rules".
        max_clusters: analyze at most this many clusters (largest first).
        max_steps: tool-call budget per cluster for the agent.
        output: "json" for structured results or "markdown" for a ready-to-post report.
    """
    failures = _load(paths, text)
    clusters = cluster_failures(failures)
    llm = _llm if _llm is not None else (get_provider(load_settings()) if use_llm else None)
    if not use_llm:
        mode = "rules"
    agent = TriageAgent(
        llm, RepoTools(repo), max_steps=max_steps, mode=mode if llm is not None else "rules"
    )
    results = agent.analyze_all(clusters[:max_clusters])
    if output == "markdown":
        return render_markdown(clusters, {r.cluster.id: r.verdict for r in results})
    return {
        "summary": summary_line(len(failures), clusters),
        "llm": getattr(llm, "name", None),
        "analyses": [
            {
                "cluster_id": r.cluster.id,
                "signature": r.cluster.signature,
                "size": r.cluster.size,
                "tests": [f.test_id for f in r.cluster.failures],
                "mode": r.mode,
                "category_source": r.category_source,
                "tool_calls": [{"tool": s.tool, "args": s.args} for s in r.steps],
                **r.verdict.to_dict(),
            }
            for r in results
        ],
        "unanalyzed_clusters": max(0, len(clusters) - max_clusters),
    }


TOOLS = [parse_ci_failures, cluster_ci_failures, analyze_ci_failures]


def _server_class():
    try:  # mcp >= 2
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP

        return FastMCP


def build_server():
    server = _server_class()("ci-failure-agent", instructions=INSTRUCTIONS)
    for fn in TOOLS:
        if fn is analyze_ci_failures:
            # hide the private test hook from the published schema
            def analyze(
                paths: list[str] | None = None,
                text: str | None = None,
                repo: str = ".",
                use_llm: bool = True,
                max_clusters: int = 5,
                max_steps: int = 8,
                output: str = "json",
                mode: str = "hybrid",
            ) -> dict[str, Any] | str:
                return analyze_ci_failures(
                    paths, text, repo, use_llm, max_clusters, max_steps, output, mode
                )

            analyze.__doc__ = analyze_ci_failures.__doc__
            server.tool(name="analyze_ci_failures")(analyze)
        else:
            server.tool(name=fn.__name__)(fn)
    return server


def main() -> None:  # pragma: no cover - blocking stdio loop
    build_server().run()


if __name__ == "__main__":  # pragma: no cover
    main()
