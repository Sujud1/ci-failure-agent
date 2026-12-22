"""Parse raw CI console logs (GitHub Actions style) containing pytest output.

Handles timestamp prefixes, ANSI colours and ``##[group]`` markers. Falls back to
bare Python tracebacks and ``##[error]`` annotations when no pytest output is present.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..models import Failure
from .traceback import extract_error, failing_location

_TS = re.compile(r"^\ufeff?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ?")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SECTION = re.compile(r"^=+ (?P<name>[A-Za-z ]+?) =+$")
_HEADER = re.compile(r"^_{3,} (?P<title>.+?) _{3,}$")
_SUMMARY = re.compile(r"^(?P<kind>FAILED|ERROR) (?P<node>\S+)(?: - (?P<msg>.*))?$")
_GROUP = re.compile(r"^##\[group\](?:Run )?(?P<name>.*)$")
_GH_ERROR = re.compile(r"^##\[error\](?P<msg>.*)$")
_PY_TB_START = "Traceback (most recent call last):"
_PY_TB_END = re.compile(r"^(?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*(?:Error|Exception|Exit)\b.*$")
_NOISE_ERRORS = ("Process completed with exit code",)


def clean_log(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = _ANSI.sub("", _TS.sub("", raw)).rstrip()
        if line.startswith("##[endgroup]"):
            continue
        lines.append(line)
    return lines


def _sections(lines: list[str]) -> dict[str, str]:
    """Map pytest FAILURES/ERRORS block titles -> body text."""
    blocks: dict[str, str] = {}
    in_section = False
    title: str | None = None
    body: list[str] = []

    def flush():
        if title is not None:
            blocks.setdefault(title, "\n".join(body).strip())

    for line in lines:
        sec = _SECTION.match(line)
        if sec:
            flush()
            title, body = None, []
            in_section = sec.group("name").strip().upper() in {"FAILURES", "ERRORS"}
            continue
        if not in_section:
            continue
        if line.startswith("- generated xml file"):
            continue
        hdr = _HEADER.match(line)
        if hdr:
            flush()
            title, body = hdr.group("title").strip(), []
        elif title is not None:
            body.append(line)
    flush()
    return blocks


def _candidate_titles(node: str) -> list[str]:
    parts = node.split("::")
    if len(parts) == 1:
        return [f"ERROR collecting {node}"]
    short = ".".join(parts[1:])
    name = parts[-1]
    return [
        short,
        name,
        f"ERROR at setup of {name}",
        f"ERROR at teardown of {name}",
        f"ERROR at setup of {short}",
        f"ERROR at teardown of {short}",
    ]


def _title_to_node(title: str) -> tuple[str, str]:
    if title.startswith("ERROR collecting "):
        return title[len("ERROR collecting ") :], "collection_error"
    for prefix in ("ERROR at setup of ", "ERROR at teardown of "):
        if title.startswith(prefix):
            return title[len(prefix) :].replace(".", "::"), "error"
    return title.replace(".", "::"), "failure"


def _make(test_id: str, trace: str, msg: str | None, kind: str, source: str) -> Failure:
    err_type, message = extract_error(trace, msg)
    path, line = failing_location(trace)
    return Failure(
        test_id=test_id,
        error_type=err_type,
        message=message,
        stack_trace=trace,
        file=path,
        line=line,
        kind=kind,
        source=source,
    )


def _pytest_failures(lines: list[str], source: str) -> list[Failure]:
    blocks = _sections(lines)
    used: set[str] = set()
    out: list[Failure] = []
    seen: set[str] = set()
    for line in lines:
        m = _SUMMARY.match(line)
        if not m:
            continue
        node = m.group("node")
        if node in seen:
            continue
        seen.add(node)
        trace = ""
        for t in _candidate_titles(node):
            if t in blocks and t not in used:
                trace, _ = blocks[t], used.add(t)
                break
        kind = "failure" if m.group("kind") == "FAILED" else "error"
        if "::" not in node:
            kind = "collection_error"
        out.append(_make(node, trace, m.group("msg"), kind, source))
    # blocks with no summary line (e.g. run without -r / truncated log)
    for title, trace in blocks.items():
        if title in used:
            continue
        node, kind = _title_to_node(title)
        if any(f.test_id.endswith(node) for f in out):
            continue
        out.append(_make(node, trace, None, kind, source))
    return out


def _python_tracebacks(lines: list[str], source: str) -> list[Failure]:
    out: list[Failure] = []
    step = "log"
    i = 0
    while i < len(lines):
        g = _GROUP.match(lines[i])
        if g:
            step = g.group("name").strip() or step
        if lines[i].strip() == _PY_TB_START:
            j = i + 1
            while j < len(lines) and not _PY_TB_END.match(lines[j].strip()):
                j += 1
            trace = "\n".join(lines[i : j + 1])
            out.append(_make(f"step: {step}", trace, None, "error", source))
            i = j
        i += 1
    return out


def _gh_errors(lines: list[str], source: str) -> list[Failure]:
    out: list[Failure] = []
    step = "log"
    for line in lines:
        g = _GROUP.match(line)
        if g:
            step = g.group("name").strip() or step
        m = _GH_ERROR.match(line)
        if m and not m.group("msg").startswith(_NOISE_ERRORS):
            err_type, msg = extract_error("", m.group("msg"))
            out.append(
                Failure(
                    test_id=f"step: {step}",
                    error_type=err_type if err_type != "UnknownError" else "CIError",
                    message=msg,
                    kind="error",
                    source=source,
                )
            )
    return out


def parse_log_string(text: str, source: str = "") -> list[Failure]:
    lines = clean_log(text)
    failures = _pytest_failures(lines, source)
    if failures:
        return failures
    failures = _python_tracebacks(lines, source)
    if failures:
        return failures
    return _gh_errors(lines, source)


def parse_log(path: str | Path) -> list[Failure]:
    p = Path(path)
    return parse_log_string(p.read_text(encoding="utf-8", errors="replace"), source=str(p))
