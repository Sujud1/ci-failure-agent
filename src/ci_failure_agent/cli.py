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
    an.add_argument("--no-llm", action="store_true", help="use rule-based analysis only")
    an.add_argument("--max-steps", type=int, default=8, help="tool-call budget per cluster")
    an.add_argument("--max-clusters", type=int, default=10, help="analyze at most N clusters")
    an.add_argument("-v", "--verbose", action="store_true", help="print agent tool calls")
    return p


def _emit(text: str, output: str | None) -> None:
    if output:
        with open(output, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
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


def _analyze(args, clusters) -> int:
    try:
        tools = RepoTools(args.repo)
    except ToolError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    llm = None
    if not args.no_llm:
        llm = get_provider(load_settings())
        if llm is None:
            print(
                "note: GEMINI_API_KEY not set; using rule-based analysis (--no-llm)",
                file=sys.stderr,
            )
    agent = TriageAgent(llm, tools, max_steps=args.max_steps)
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
