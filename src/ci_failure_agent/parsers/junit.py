"""Parse JUnit XML reports (as produced by pytest --junitxml, and most CI tools)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from ..models import Failure
from .traceback import extract_error, failing_location, normalize_path, strip_ansi


class ParseError(ValueError):
    pass


def _node_id(classname: str, name: str, file_attr: str | None) -> str:
    """Rebuild a pytest-style node id from JUnit classname/name."""
    if not classname:
        # pytest collection errors: classname="" name="tests.test_mod"
        return name.replace(".", "/") + ".py" if "." in name and "/" not in name else name
    parts = classname.split(".")
    mod_parts, cls_parts = [], []
    for p in parts:
        (cls_parts if (cls_parts or p[:1].isupper()) else mod_parts).append(p)
    if file_attr:
        module = normalize_path(file_attr)
    elif mod_parts:
        module = "/".join(mod_parts) + ".py"
    else:
        return f"{classname}::{name}"
    return "::".join([module, *cls_parts, name])


def parse_junit_string(xml_text: str, source: str = "") -> list[Failure]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise ParseError(f"invalid JUnit XML in {source or '<string>'}: {e}") from e

    failures: list[Failure] = []
    for case in root.iter("testcase"):
        for tag in ("failure", "error"):
            for el in case.findall(tag):
                trace = strip_ansi((el.text or "").strip())
                message = strip_ansi(el.get("message") or "")
                err_type, msg = extract_error(trace, message, el.get("type"))
                path, line = failing_location(trace)
                if path is None and case.get("file"):
                    path = normalize_path(case.get("file"))
                    line = int(case.get("line")) + 1 if case.get("line", "").isdigit() else None
                classname = case.get("classname", "")
                kind = "error" if tag == "error" else "failure"
                if tag == "error" and not classname:
                    kind = "collection_error"
                failures.append(
                    Failure(
                        test_id=_node_id(classname, case.get("name", "?"), case.get("file")),
                        error_type=err_type,
                        message=msg,
                        stack_trace=trace,
                        file=path,
                        line=line,
                        kind=kind,
                        source=source,
                    )
                )
    return failures


def parse_junit(path: str | Path) -> list[Failure]:
    p = Path(path)
    return parse_junit_string(p.read_text(encoding="utf-8", errors="replace"), source=str(p))
