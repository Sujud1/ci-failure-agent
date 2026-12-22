"""Rule-based analyzer: the no-LLM fallback and the evaluation baseline."""

from __future__ import annotations

import re

from ..models import Category, Cluster, Verdict
from ..parsers.traceback import frames, is_library_path
from .tools import RepoTools, ToolError

_ENV_NAME = re.compile(r"^'?([A-Z][A-Z0-9_]{2,})'?$")
_NO_MODULE = re.compile(r"No module named '([\w.]+)'")
_CANNOT_IMPORT = re.compile(r"cannot import name '(\w+)' from '([\w.]+)'")
_FLAKY_WORDS = re.compile(
    r"\b(timed? ?out|timeout|elapsed|took|sleep|race|intermittent|deadline|flak|random|"
    r"jitter|duration|latency|too slow)\b",
    re.I,
)
_ENV_WORDS = re.compile(
    r"(environment variable|os\.environ|getenv|connection refused|could not connect|"
    r"permission denied|no such host|name or service not known|disk full|"
    r"ECONNREFUSED|not set|missing .*(key|token|secret|credential))",
    re.I,
)
_DEP_WORDS = re.compile(
    r"(unexpected keyword argument|has no attribute|deprecat|version|incompatible|"
    r"requires .*>=|got an unexpected|ERESOLVE|dependency)",
    re.I,
)


def _module_in_repo(module: str, tools: RepoTools | None) -> bool | None:
    if tools is None:
        return None
    top = module.split(".")[0]
    for cand in (top, f"src/{top}", f"{top}.py", f"src/{top}.py"):
        try:
            tools.resolve(cand)
            return True
        except ToolError:
            continue
    return False


def heuristic_verdict(cluster: Cluster, tools: RepoTools | None = None) -> Verdict:
    f = cluster.representative
    msg = " ".join((f.message or "").split())  # single line for display
    etype = f.error_type.rsplit(".", 1)[-1]
    text = f"{msg}\n{f.stack_trace}"
    loc = f"{f.file}:{f.line}" if f.file else "the failing line"
    lib_frames = [p for p, _ in frames(f.stack_trace) if is_library_path(p)]
    deepest_is_lib = bool(frames(f.stack_trace)) and is_library_path(frames(f.stack_trace)[-1][0])

    def v(cat, conf, cause, fix, ev=None):
        return Verdict(
            cause,
            cat,
            conf,
            fix,
            evidence=ev or [f"{etype}: {msg}"[:300]],
            files=[f.file] if f.file else [],
        )

    if etype in {"ModuleNotFoundError", "ImportError"}:
        m = _NO_MODULE.search(msg)
        if m:
            mod = m.group(1)
            inrepo = _module_in_repo(mod, tools)
            if inrepo:
                return v(
                    Category.CODE_BUG,
                    0.6,
                    f"Import of project module '{mod}' fails.",
                    f"Fix the import path for '{mod}' (renamed or moved module) at {loc}.",
                )
            return v(
                Category.DEPENDENCY,
                0.6,
                f"Package '{mod}' is not installed.",
                f"Add '{mod.split('.')[0]}' to the project dependencies / requirements.",
            )
        m = _CANNOT_IMPORT.search(msg)
        if m:
            name, mod = m.groups()
            inrepo = _module_in_repo(mod, tools)
            if inrepo is False:
                return v(
                    Category.DEPENDENCY,
                    0.55,
                    f"'{name}' no longer exists in third-party module '{mod}'.",
                    f"Pin '{mod.split('.')[0]}' to a compatible version or migrate off '{name}'.",
                )
            return v(
                Category.CODE_BUG,
                0.6,
                f"'{name}' was removed or renamed in '{mod}' but is still imported.",
                f"Restore/rename '{name}' in {mod} or update the import at {loc}.",
            )
        return v(Category.CODE_BUG, 0.4, "Import failure.", f"Fix the import at {loc}.")

    if (
        etype == "KeyError"
        and _ENV_NAME.match(msg.strip())
        and ("environ" in text or "getenv" in text)
    ):
        var = _ENV_NAME.match(msg.strip()).group(1)
        return v(
            Category.ENVIRONMENT,
            0.7,
            f"Environment variable {var} is not set in CI.",
            f"Set {var} in the CI job env (or secrets), or give it a default via "
            f"os.environ.get('{var}', ...).",
        )
    if _ENV_WORDS.search(text) or etype in {"ConnectionRefusedError", "PermissionError"}:
        return v(
            Category.ENVIRONMENT,
            0.5,
            f"Environment/configuration problem: {msg[:150]}",
            "Check CI environment variables, services and permissions for this job.",
        )

    if (lib_frames and deepest_is_lib and etype in {"AttributeError", "TypeError"}) or (
        etype in {"AttributeError", "TypeError"} and _DEP_WORDS.search(msg)
    ):
        return v(
            Category.DEPENDENCY,
            0.45,
            f"Library API changed: {etype}: {msg[:150]}",
            "Pin the dependency to the last working version or update the call site "
            "to the new API.",
        )

    if _FLAKY_WORDS.search(text) or etype in {"TimeoutError", "Timeout"}:
        return v(
            Category.FLAKY,
            0.5,
            "Timing-sensitive test fails intermittently.",
            "Avoid wall-clock assertions: mock time, add tolerance, or wait on a condition "
            "instead of fixed sleeps.",
        )

    in_test_only = f.file is not None and re.search(r"(^|/)(tests?/|test_|conftest)", f.file)
    if etype in {"NameError", "SyntaxError", "IndentationError"} and in_test_only:
        return v(
            Category.TEST_BUG,
            0.5,
            f"Broken test code: {etype}: {msg[:150]}",
            f"Fix the test code at {loc}.",
        )
    if f.kind == "error" and in_test_only and etype not in {"AssertionError"}:
        return v(
            Category.TEST_BUG,
            0.35,
            f"Test fixture/setup error: {etype}: {msg[:150]}",
            f"Fix the fixture at {loc}.",
        )

    return v(
        Category.CODE_BUG,
        0.4 if etype == "AssertionError" else 0.45,
        f"{etype} in {'test assertion' if etype == 'AssertionError' else 'code'}: {msg[:200]}",
        f"Inspect the logic exercised at {loc}; the code under test likely returns a "
        "wrong value or raises unexpectedly.",
    )
