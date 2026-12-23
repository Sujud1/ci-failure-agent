"""Command line interface: `cfa`."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .agent import RepoTools, ToolError, TriageAgent
from .clustering import DEFAULT_THRESHOLD, cluster_failures
from .config import load_settings
from .llm import get_provider
from .parsers import parse_paths
from .report import render_markdown, render_text


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cfa", description="Triage failing CI runs.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command")

    def common(sp):
        sp.add_argument("paths", nargs="+", help="JUnit XML files, CI logs, or directories")
        sp.add_argument("--format", choices=["text", "markdown", "json"], default="text")
        sp.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
        sp.add_argument("-o", "--output", help="write report to this file instead of stdout")

    common(sub.add_parser("parse", help="extract failures only"))
    common(sub.add_parser("cluster", help="parse + group failures by root cause"))
    an = sub.add_parser("analyze", help="parse, cluster and explain each root cause")
    common(an)
    an.add_argument("--repo", default=".", help="repository root the tests ran against")
    an.add_argument(
        "--mode",
        choices=["hybrid", "llm", "rules"],
        default="hybrid",
        help="hybrid (default): rules pick the category when confident, LLM writes the fix; "
        "llm: LLM only; rules: no LLM",
    )
    an.add_argument("--no-llm", action="store_true", help="shorthand for --mode rules")
    an.add_argument(
        "--rule-threshold",
        type=float,
        default=0.5,
        help="hybrid: minimum rule confidence for the rules to choose the category",
    )
    an.add_argument(
        "--no-require-diff",
        action="store_true",
        help="let the agent answer without first reading git diff / dependency files",
    )
    an.add_argument("--max-steps", type=int, default=8, help="tool-call budget per cluster")
    an.add_argument("--max-clusters", type=int, default=10, help="analyze at most N clusters")
    an.add_argument("-v", "--verbose", action="store_true", help="print agent tool calls")

    cm = sub.add_parser("comment", help="post/update the analysis as a PR comment")
    cm.add_argument("body_file", help="markdown file produced by `cfa analyze --format markdown`")
    cm.add_argument("--repo", required=True, help="owner/name")
    cm.add_argument("--pr", required=True, type=int, help="pull request number")
    cm.add_argument("--token", help="GitHub token (default: $GITHUB_TOKEN)")
    cm.add_argument("--dry-run", action="store_true", help="print instead of posting")
    return p


def _emit(text: str, output: str | None) -> None:
    if output:
        with open(output, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)


def _safe_console() -> None:
    """Never crash on characters the console encoding can't show (e.g. cp1252 + emoji)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):  # pragma: no cover - non-standard streams
            pass


def main(argv: list[str] | None = None) -> int:
    _safe_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    if args.command == "comment":
        return _comment(args)
    try:
        failures = parse_paths(args.paths)
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if args.command == "parse":
        if args.format == "json":
            _emit(json.dumps([f.to_dict() for f in failures], indent=2) + "\n", args.output)
        else:
            lines = [
                f"{f.test_id}  {f.error_type}: {f.message}  ({f.file}:{f.line})" for f in failures
            ]
            _emit("\n".join(lines) + "\n", args.output)
        return 0

    clusters = cluster_failures(failures, threshold=args.threshold)
    if args.command == "analyze":
        return _analyze(args, clusters)
    if args.format == "json":
        _emit(json.dumps([c.to_dict() for c in clusters], indent=2) + "\n", args.output)
    elif args.format == "markdown":
        _emit(render_markdown(clusters), args.output)
    else:
        _emit(render_text(clusters), args.output)
    return 0


def _comment(args) -> int:
    import os

    from .github import GitHubError, upsert_pr_comment

    try:
        with open(args.body_file, encoding="utf-8") as fh:
            body = fh.read()
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.dry_run:
        print(f"[dry-run] would post to {args.repo}#{args.pr} ({len(body)} chars):\n")
        print(body)
        return 0
    token = args.token or os.environ.get("GITHUB_TOKEN")
    if not token:
        print("error: no GitHub token (use --token or set GITHUB_TOKEN)", file=sys.stderr)
        return 2
    try:
        res = upsert_pr_comment(args.repo, args.pr, body, token)
    except GitHubError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"{res['action']} comment {res['id']}: {res['url']}")
    return 0


def _analyze(args, clusters) -> int:
    try:
        tools = RepoTools(args.repo)
    except ToolError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    llm = None
    mode = "rules" if args.no_llm else args.mode
    if mode != "rules":
        llm = get_provider(load_settings())
        if llm is None:
            print(
                "note: GEMINI_API_KEY not set; using rule-based analysis (--no-llm)",
                file=sys.stderr,
            )
    agent = TriageAgent(
        llm,
        tools,
        max_steps=args.max_steps,
        mode=mode if llm is not None else "rules",
        rule_threshold=args.rule_threshold,
        require_diff=not args.no_require_diff,
    )
    results = agent.analyze_all(clusters[: args.max_clusters])
    if args.verbose:
        for r in results:
            print(f"cluster {r.cluster.id}: mode={r.mode}", file=sys.stderr)
            for s in r.steps:
                print(f"  -> {s.tool}({json.dumps(s.args)})", file=sys.stderr)
            if r.error:
                print(f"  ! {r.error}", file=sys.stderr)
    verdicts = {r.cluster.id: r.verdict for r in results}
    if args.format == "json":
        _emit(json.dumps([r.to_dict() for r in results], indent=2) + "\n", args.output)
    elif args.format == "markdown":
        _emit(render_markdown(clusters, verdicts), args.output)
    else:
        _emit(render_text(clusters, verdicts), args.output)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
