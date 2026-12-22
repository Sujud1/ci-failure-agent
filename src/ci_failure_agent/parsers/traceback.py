"""Helpers for extracting structure from pytest / Python tracebacks."""

from __future__ import annotations

import re

# pytest long-repr location lines:  "app/calc.py:7: ValueError", "tests/x.py:1: in <module>"
_PYTEST_LOC = re.compile(
    r"^(?P<path>(?:[A-Za-z]:)?[^\s:<>\"][^:\n\"]*?\.py):(?P<line>\d+):"
    r"(?:\s+in\s+(?P<func>\S+)|\s+(?P<exc>[A-Za-z_][\w.]*))?\s*$"
)
# CPython tracebacks:  File "app/calc.py", line 7, in divide
_PY_FRAME = re.compile(r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+)(?:, in (?P<func>\S+))?')
# pytest "E   ValueError: message" lines
_E_LINE = re.compile(r"^E\s+(?P<body>.*)$")
_EXC_HEAD = re.compile(
    r"^(?P<exc>(?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Exit|Interrupt|Warning|Failure|Timeout"
    r"|NotFound|Unavailable))(?::\s*(?P<msg>.*))?$"
)
_SETUP_MSG = re.compile(r'failed on (?:setup|teardown|call) with "(?P<inner>.*)"', re.S)

_LIB_MARKERS = (
    "site-packages",
    "dist-packages",
    "/lib/python",
    "\\lib\\python",
    "importlib",
    "/usr/lib/",
    "\\programs\\python\\",
    "<frozen",
    "_pytest",
    "pluggy",
)


# ANSI colour codes, raw or as escaped by pytest's JUnit writer ("#x1B[33m")
_ANSI = re.compile(r"(?:\x1b|#x1B)\[[0-9;?]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text) if text else text


def normalize_path(path: str) -> str:
    return path.replace("\\", "/")


def is_library_path(path: str) -> bool:
    p = path.lower().replace("\\", "/")
    return any(m.replace("\\", "/") in p for m in _LIB_MARKERS)


def frames(trace: str) -> list[tuple[str, int]]:
    """All (path, line) frame locations in order, outermost first."""
    out: list[tuple[str, int]] = []
    for raw in trace.splitlines():
        line = raw.rstrip()
        m = _PYTEST_LOC.match(line.strip()) or _PY_FRAME.match(line)
        if m:
            out.append((normalize_path(m.group("path")), int(m.group("line"))))
    return out


def failing_location(trace: str) -> tuple[str | None, int | None]:
    """Deepest frame that is project code (not stdlib / site-packages)."""
    fr = frames(trace)
    for path, line in reversed(fr):
        if not is_library_path(path):
            return path, line
    if fr:
        return fr[-1]
    return None, None


def error_lines(trace: str) -> list[str]:
    return [m.group("body").strip() for m in map(_E_LINE.match, trace.splitlines()) if m]


def _from_text(text: str) -> tuple[str | None, str | None]:
    m = _EXC_HEAD.match(text.strip())
    if m:
        return m.group("exc"), (m.group("msg") or "").strip()
    return None, None


def extract_error(
    trace: str, message: str | None = None, type_attr: str | None = None
) -> tuple[str, str]:
    """Best-effort (error_type, message) from a traceback plus report attributes."""
    trace = trace or ""
    message = (message or "").strip()
    setup = _SETUP_MSG.search(message)
    if setup:
        message = setup.group("inner").strip()

    err_type: str | None = (type_attr or "").strip() or None
    err_msg: str | None = None

    # 1. "E   SomeError: msg" lines
    elines = error_lines(trace)
    for body in elines:
        t, msg = _from_text(body)
        if t:
            err_type = err_type or t
            err_msg = msg
            break
    # 2. trailing location "path:7: ValueError"
    if not err_type:
        for raw in reversed(trace.splitlines()):
            m = _PYTEST_LOC.match(raw.strip())
            if m and m.group("exc"):
                err_type = m.group("exc")
                break
    # 3. CPython style last line "ValueError: msg"
    if not err_type or err_msg is None:
        for raw in reversed(trace.splitlines()):
            t, msg = _from_text(raw)
            if t:
                err_type = err_type or t
                err_msg = err_msg if err_msg is not None else msg
                break
    # 4. message attribute "ValueError: msg"
    t, msg = _from_text(message)
    if t:
        err_type = err_type or t
        err_msg = err_msg or msg
    looks_like_assert = message.startswith("assert") or any(b.startswith("assert") for b in elines)
    if not err_type and looks_like_assert:
        err_type = "AssertionError"

    if not err_msg:
        if message and message not in {"collection failure", "failed"} and not t:
            err_msg = message
        elif elines:
            err_msg = elines[0]
        else:
            err_msg = message
    return err_type or "UnknownError", err_msg.strip()
