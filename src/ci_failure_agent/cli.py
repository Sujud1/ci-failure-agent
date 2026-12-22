"""Command line interface: `cfa`."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .clustering import DEFAULT_THRESHOLD, cluster_failures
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
    if args.format == "json":
        _emit(json.dumps([c.to_dict() for c in clusters], indent=2) + "\n", args.output)
    elif args.format == "markdown":
        _emit(render_markdown(clusters), args.output)
    else:
        _emit(render_text(clusters), args.output)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
