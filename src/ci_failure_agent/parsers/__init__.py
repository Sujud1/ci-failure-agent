"""Input parsers: JUnit XML reports and raw CI logs."""

from __future__ import annotations

from pathlib import Path

from ..models import Failure
from .gha_log import parse_log, parse_log_string
from .junit import ParseError, parse_junit, parse_junit_string

REPORT_SUFFIXES = {".xml", ".log", ".txt"}


def detect_format(text: str) -> str:
    head = text.lstrip("\ufeff \t\r\n")[:200]
    return "junit" if head.startswith(("<?xml", "<testsuite")) else "log"


def parse_text(text: str, source: str = "") -> list[Failure]:
    if detect_format(text) == "junit":
        return parse_junit_string(text, source)
    return parse_log_string(text, source)


def parse_file(path: str | Path) -> list[Failure]:
    p = Path(path)
    return parse_text(p.read_text(encoding="utf-8", errors="replace"), source=str(p))


def parse_paths(paths: list[str | Path]) -> list[Failure]:
    """Parse files and directories (recursively, *.xml/*.log/*.txt); dedupe by test id."""
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            files.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in REPORT_SUFFIXES))
        elif p.exists():
            files.append(p)
        else:
            raise FileNotFoundError(str(p))
    seen: dict[str, Failure] = {}
    for f in files:
        for failure in parse_file(f):
            key = f"{failure.test_id}|{failure.kind}"
            # prefer the entry with the richer trace (JUnit and log for same run)
            if key not in seen or len(failure.stack_trace) > len(seen[key].stack_trace):
                seen[key] = failure
    return list(seen.values())


__all__ = [
    "ParseError",
    "detect_format",
    "parse_file",
    "parse_junit",
    "parse_junit_string",
    "parse_log",
    "parse_log_string",
    "parse_paths",
    "parse_text",
]
