"""Read-only repository tools the agent can call. All paths are sandboxed to the repo root."""

from __future__ import annotations

import ast
import fnmatch
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

MAX_OUTPUT = 8000
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".tox",
    "build",
    "dist",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
}


class ToolError(Exception):
    pass


def _truncate(text: str, limit: int = MAX_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str]
    fn: Callable[..., str]


class RepoTools:
    def __init__(self, repo_root: str | Path) -> None:
        self.root = Path(repo_root).resolve()
        if not self.root.is_dir():
            raise ToolError(f"repo root does not exist: {self.root}")

    # ---------- path handling ----------
    def resolve(self, path: str) -> Path:
        """Map a (possibly absolute CI) path onto a file inside the repo."""
        if not path:
            raise ToolError("empty path")
        norm = path.replace("\\", "/")
        parts = [p for p in PurePosixPath(norm).parts if p not in ("/", "")]
        if parts and re.fullmatch(r"[A-Za-z]:", parts[0]):
            parts = parts[1:]
        # try the path as given, then progressively strip leading components
        for i in range(len(parts)):
            cand = (self.root.joinpath(*parts[i:])).resolve()
            if self._inside(cand) and cand.exists():
                return cand
        raise ToolError(f"file not found in repo: {path}")

    def _inside(self, p: Path) -> bool:
        try:
            p.relative_to(self.root)
            return True
        except ValueError:
            return False

    def rel(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    # ---------- tools ----------
    def read_source(self, path: str, line: int | None = None, context: int = 15) -> str:
        f = self.resolve(path)
        if f.is_dir():
            raise ToolError(f"{path} is a directory")
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        context = max(1, min(int(context), 80))
        if line is None:
            lo, hi = 1, min(len(lines), 2 * context + 40)
        else:
            line = int(line)
            lo, hi = max(1, line - context), min(len(lines), line + context)
        out = [f"# {self.rel(f)} (lines {lo}-{hi} of {len(lines)})"]
        for n in range(lo, hi + 1):
            mark = ">>" if line is not None and n == line else "  "
            out.append(f"{mark}{n:5d} | {lines[n - 1]}")
        return _truncate("\n".join(out))

    def read_test(self, test_id: str) -> str:
        """Source of a test function (node id like tests/test_x.py::TestC::test_y)."""
        file_part, *names = test_id.split("::")
        f = self.resolve(file_part)
        src = f.read_text(encoding="utf-8", errors="replace")
        if not names:
            return self.read_source(file_part, None, 40)
        func = re.sub(r"\[.*\]$", "", names[-1])  # strip parametrize id
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            header = f"# {self.rel(f)} has a syntax error: {e}\n"
            return header + self.read_source(file_part, e.lineno)
        lines = src.splitlines()
        imports = [
            lines[n.lineno - 1]
            for n in tree.body
            if isinstance(n, (ast.Import, ast.ImportFrom)) and n.lineno <= len(lines)
        ]
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func:
                start = min([d.lineno for d in node.decorator_list] + [node.lineno])
                body = "\n".join(
                    f"{n:5d} | {lines[n - 1]}" for n in range(start, (node.end_lineno or start) + 1)
                )
                head = "\n".join(imports)
                return _truncate(f"# {self.rel(f)}\n# imports:\n{head}\n\n{body}")
        raise ToolError(f"test function {func!r} not found in {self.rel(f)}")

    def _iter_files(self, glob: str):
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in filenames:
                if fnmatch.fnmatch(fn, glob):
                    yield Path(dirpath) / fn

    def search_repo(self, pattern: str, glob: str = "*.py", max_results: int = 30) -> str:
        try:
            rx = re.compile(pattern)
        except re.error:
            rx = re.compile(re.escape(pattern))
        hits = []
        for f in self._iter_files(glob or "*"):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{self.rel(f)}:{n}: {line.strip()[:200]}")
                    if len(hits) >= int(max_results):
                        return "\n".join(hits) + "\n... [more results omitted]"
        return "\n".join(hits) if hits else f"no matches for {pattern!r}"

    def list_files(self, directory: str = ".", glob: str = "*") -> str:
        base = self.root if directory in ("", ".", "/") else self.resolve(directory)
        out = []
        for f in sorted(base.rglob(glob)):
            if f.is_file() and not any(
                p in SKIP_DIRS or p.startswith(".") for p in f.relative_to(self.root).parts[:-1]
            ):
                out.append(self.rel(f))
            if len(out) >= 200:
                out.append("... [truncated]")
                break
        return "\n".join(out) or "no files"

    def git_diff(self, base: str = "HEAD~1", path: str | None = None) -> str:
        """Diff of the working tree against `base` (default: the previous commit)."""
        if not re.fullmatch(r"[\w./~^@-]{1,80}", base or ""):
            raise ToolError(f"invalid git ref: {base!r}")
        args = ["git", "-C", str(self.root), "diff", "--no-color", base]
        if path:
            args += ["--", self.rel(self.resolve(path))]
        out = self._git(args)
        if out is None:  # e.g. only one commit
            args[args.index(base)] = "HEAD"
            out = self._git(args)
        if out is None:
            return "git is not available or this is not a git repository"
        return _truncate(out) if out.strip() else f"no changes relative to {base}"

    def changed_paths(self, base: str = "HEAD~1") -> list[str]:
        """Repo-relative paths changed in the working tree vs `base` (falls back to HEAD)."""
        if not re.fullmatch(r"[\w./~^@-]{1,80}", base or ""):
            return []
        for ref in (base, "HEAD"):
            out = self._git(["git", "-C", str(self.root), "diff", "--name-only", ref])
            if out is not None:
                return [line.strip() for line in out.splitlines() if line.strip()]
        return []

    def recent_commits(self, n: int = 5) -> str:
        out = self._git(["git", "-C", str(self.root), "log", f"-n{int(n)}", "--oneline", "--stat"])
        return _truncate(out) if out else "no git history"

    @staticmethod
    def _git(args: list[str]) -> str | None:
        try:
            r = subprocess.run(
                args, capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace"
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout if r.returncode == 0 else None

    # ---------- registry ----------
    def registry(self) -> dict[str, Tool]:
        return {
            t.name: t
            for t in [
                Tool(
                    "read_source",
                    "Read a source file around a line (numbered, line marked >>).",
                    {"path": "str", "line": "int|null", "context": "int=15"},
                    self.read_source,
                ),
                Tool(
                    "read_test",
                    "Read a test function's code by pytest node id.",
                    {"test_id": "str"},
                    self.read_test,
                ),
                Tool(
                    "search_repo",
                    "Regex search over repo files; returns path:line: text.",
                    {"pattern": "str", "glob": "str='*.py'"},
                    self.search_repo,
                ),
                Tool(
                    "list_files",
                    "List files in a repo directory.",
                    {"directory": "str='.'", "glob": "str='*'"},
                    self.list_files,
                ),
                Tool(
                    "git_diff",
                    "Diff of working tree vs a git ref (default HEAD~1).",
                    {"base": "str='HEAD~1'", "path": "str|null"},
                    self.git_diff,
                ),
                Tool(
                    "recent_commits",
                    "Recent commit messages with changed files.",
                    {"n": "int=5"},
                    self.recent_commits,
                ),
            ]
        }

    def call(self, name: str, args: dict[str, Any] | None) -> str:
        reg = self.registry()
        if name not in reg:
            return f"ERROR: unknown tool {name!r}. Available: {', '.join(reg)}"
        try:
            return reg[name].fn(**(args or {}))
        except ToolError as e:
            return f"ERROR: {e}"
        except TypeError as e:
            return f"ERROR: bad arguments for {name}: {e}"
