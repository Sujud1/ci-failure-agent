"""LLM agent loop: inspects the repo with tools and returns a JSON verdict per cluster."""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from ..llm.base import LLMError, LLMFatalError, LLMProvider, Message
from ..models import Category, Cluster, Verdict
from .heuristics import heuristic_verdict
from .tools import RepoTools

CATEGORY_HELP = """\
- code_bug: the code under test is wrong (logic error, removed/renamed symbol, bad import in src)
- test_bug: the test itself is wrong (bad expectation, broken fixture, typo in test code)
- flaky: nondeterministic (timing, ordering, randomness, network races); would pass on retry
- environment: CI configuration (missing env var / secret, service not running, permissions, OS)
- dependency: third-party package problem (not installed, version bump changed an API)"""

SYSTEM_PROMPT = f"""You are a senior engineer triaging a failing CI run.
You are given ONE cluster of test failures that share a root cause. Investigate with the
tools, then answer. Be concrete: name files, functions and the exact change to make.

Categories:
{CATEGORY_HELP}

Tools (call one per turn):
{{tools}}

Reply with exactly ONE JSON object and nothing else, either a tool call:
  {{{{"thought": "<short reasoning>", "tool": "<name>", "args": {{{{...}}}}}}}}
or the final answer:
  {{{{"thought": "<short reasoning>", "final": {{{{
     "root_cause": "<one or two sentences>",
     "category": "code_bug|test_bug|flaky|environment|dependency",
     "confidence": <0.0-1.0>,
     "suggested_fix": "<specific fix, ideally with file and code>",
     "evidence": ["<fact you observed>", ...],
     "files": ["<path to change>", ...]}}}}}}}}
Required before the final answer: call git_diff, and read_source every changed
dependency file it reveals (requirements*.txt, pyproject.toml, lock files, vendored
packages). A final answer sent before that is rejected.
Typical plan: git_diff, read changed dependency files, read the failing source and the
test, answer. Use at most {{max_steps}} tool calls."""

DEPENDENCY_FILE_PATTERNS = (
    "requirements*.txt", "constraints*.txt", "pyproject.toml", "setup.py", "setup.cfg",
    "Pipfile", "Pipfile.lock", "poetry.lock", "uv.lock", "environment.yml", "environment.yaml",
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "go.mod", "go.sum",
    "Cargo.toml", "Cargo.lock", "Gemfile", "Gemfile.lock",
)  # fmt: skip
MAX_REQUIRED_READS = 3


def is_dependency_file(path: str) -> bool:
    p = path.replace("\\", "/")
    name = p.rsplit("/", 1)[-1]
    if any(fnmatch.fnmatch(name, pat) for pat in DEPENDENCY_FILE_PATTERNS):
        return True
    return "site-packages/" in p or p.startswith("vendor/") or "/vendor/" in p


def _tools_doc(tools: RepoTools) -> str:
    return "\n".join(
        f"- {t.name}({', '.join(f'{k}: {v}' for k, v in t.params.items())}): {t.description}"
        for t in tools.registry().values()
    )


def describe_cluster(cluster: Cluster, max_trace: int = 4000) -> str:
    rep = cluster.representative
    tests = [f.test_id for f in cluster.failures[:15]]
    more = f" (+{cluster.size - 15} more)" if cluster.size > 15 else ""
    parts = [
        f"Cluster #{cluster.id}: {cluster.size} failing test(s) with signature:",
        f"  {cluster.signature}",
        "Tests: " + ", ".join(tests) + more,
        "",
        "Representative failure:",
        f"  test: {rep.test_id}",
        f"  kind: {rep.kind}",
        f"  error: {rep.error_type}: {rep.message}",
        f"  location: {rep.file}:{rep.line}",
        "  stack trace:",
        rep.stack_trace[-max_trace:] or "(none)",
    ]
    others = {(f.error_type, f.message) for f in cluster.failures[1:]} - {
        (rep.error_type, rep.message)
    }
    if others:
        parts += ["", "Other messages in this cluster:"]
        parts += [f"  - {t}: {m[:200]}" for t, m in list(others)[:5]]
    return "\n".join(parts)


_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


def parse_json_reply(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
    for candidate in (text, *(m.group(0) for m in [_JSON_BLOCK.search(text)] if m)):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


@dataclass
class Step:
    tool: str
    args: dict[str, Any]
    observation: str
    thought: str = ""


@dataclass
class ClusterAnalysis:
    cluster: Cluster
    verdict: Verdict
    mode: str  # "llm" | "hybrid" | "heuristic" | "heuristic-fallback"
    steps: list[Step] = field(default_factory=list)
    error: str | None = None
    fatal: bool = False  # the LLM error cannot be fixed by retrying
    category_source: str = ""  # "rules" | "llm" (hybrid: which side chose the category)
    llm_category: str | None = None
    rule_category: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "cluster": self.cluster.to_dict(),
            "verdict": self.verdict.to_dict(),
            "mode": self.mode,
            "category_source": self.category_source,
            "llm_category": self.llm_category,
            "rule_category": self.rule_category,
            "steps": [s.__dict__ for s in self.steps],
            "error": self.error,
        }


MODES = ("hybrid", "llm", "rules")
DEFAULT_RULE_THRESHOLD = 0.5


def merge_verdicts(llm_v: Verdict, rule_v: Verdict, threshold: float) -> tuple[Verdict, str]:
    """Hybrid verdict: the rules' category when they are confident, else the LLM's.

    Root cause, fix, evidence and files always come from the LLM."""
    if rule_v.confidence >= threshold:
        category, source = rule_v.category, "rules"
        if rule_v.category is llm_v.category:
            confidence = max(rule_v.confidence, llm_v.confidence)
        else:
            confidence = rule_v.confidence
    else:
        category, source, confidence = llm_v.category, "llm", llm_v.confidence
    evidence = list(llm_v.evidence)
    if source == "rules" and rule_v.category is not llm_v.category:
        evidence.append(
            f"category from rules ({rule_v.category.value}, {rule_v.confidence:.0%}); "
            f"LLM said {llm_v.category.value}"
        )
    merged = Verdict(
        root_cause=llm_v.root_cause,
        category=category,
        confidence=confidence,
        suggested_fix=llm_v.suggested_fix,
        evidence=evidence,
        files=list(llm_v.files),
    )
    return merged, source


class TriageAgent:
    def __init__(
        self,
        llm: LLMProvider | None,
        tools: RepoTools,
        max_steps: int = 8,
        *,
        mode: str = "hybrid",
        rule_threshold: float = DEFAULT_RULE_THRESHOLD,
        require_diff: bool = True,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.llm = llm
        self.tools = tools
        self.max_steps = max_steps
        self.mode = mode
        self.rule_threshold = rule_threshold
        self.require_diff = require_diff

    def analyze(self, cluster: Cluster) -> ClusterAnalysis:
        rules = heuristic_verdict(cluster, self.tools)
        if self.llm is None or self.mode == "rules":
            return ClusterAnalysis(
                cluster, rules, "heuristic", category_source="rules",
                rule_category=rules.category.value,
            )  # fmt: skip
        try:
            res = self._run(cluster)
        except LLMError as e:
            return ClusterAnalysis(
                cluster, rules, "heuristic-fallback", error=str(e), category_source="rules",
                rule_category=rules.category.value, fatal=isinstance(e, LLMFatalError),
            )  # fmt: skip
        res.rule_category = rules.category.value
        if res.mode != "llm":
            return res
        res.llm_category = res.verdict.category.value
        res.category_source = "llm"
        if self.mode == "hybrid":
            res.verdict, res.category_source = merge_verdicts(
                res.verdict, rules, self.rule_threshold
            )
            res.mode = "hybrid"
        return res

    # ---------- requirement gate ----------
    def _missing(self, steps: list[Step]) -> list[tuple[str, dict[str, Any]]]:
        """Tool calls still required before a final answer is accepted."""
        if not self.require_diff:
            return []
        if not any(s.tool == "git_diff" for s in steps):
            return [("git_diff", {})]
        base = next((s.args.get("base") for s in steps if s.tool == "git_diff" and
                     s.args.get("base")), "HEAD~1")  # fmt: skip
        required = [p for p in self.tools.changed_paths(base) if is_dependency_file(p)]
        read = set()
        for s in steps:
            path = s.args.get("path") if s.tool in ("read_source", "git_diff") else None
            if path:  # an attempt counts even if it errored (e.g. the file was deleted)
                read.add(str(path).replace("\\", "/"))
                try:
                    read.add(self.tools.rel(self.tools.resolve(str(path))))
                except Exception:  # noqa: BLE001 - unresolvable path: raw form is enough
                    pass
        return [
            ("read_source", {"path": p, "line": None})
            for p in required[:MAX_REQUIRED_READS]
            if p not in read
        ]

    def _do(self, tool: str, args: dict, thought: str, steps: list[Step], messages) -> None:
        observation = self.tools.call(tool, args)
        steps.append(Step(tool, args, observation, thought))
        messages.append(Message("user", f"Observation from {tool}:\n{observation}"))

    def _run(self, cluster: Cluster) -> ClusterAnalysis:
        system = SYSTEM_PROMPT.format(tools=_tools_doc(self.tools), max_steps=self.max_steps)
        messages = [Message("system", system), Message("user", describe_cluster(cluster))]
        steps: list[Step] = []
        bad_replies = 0
        gate_rejections = 0
        for turn in range(self.max_steps + 4):
            force = turn >= self.max_steps
            if force:
                # budget exhausted: run the required checks ourselves, then demand an answer
                while missing := self._missing(steps):  # git_diff first, then the reads
                    for tool, args in missing:
                        self._do(tool, args, "required check (auto)", steps, messages)
                messages.append(
                    Message("user", "Tool budget exhausted. Give the final answer now.")
                )
            reply = self.llm.complete(messages, json_mode=True)
            messages.append(Message("assistant", reply))
            obj = parse_json_reply(reply)
            if obj is None:
                bad_replies += 1
                if bad_replies > 2:
                    break
                messages.append(Message("user", "Not valid JSON. Reply with ONE JSON object."))
                continue
            if "final" in obj and isinstance(obj["final"], dict):
                missing = self._missing(steps)
                if missing and not force:
                    gate_rejections += 1
                    if gate_rejections > 2:  # model keeps skipping them: run the checks for it
                        while missing := self._missing(steps):
                            for tool, args in missing:
                                self._do(tool, args, "required check (auto)", steps, messages)
                        messages.append(
                            Message(
                                "user",
                                "The required checks were run for you (observations above). "
                                "Take them into account and send the final answer.",
                            )
                        )
                        continue
                    todo = ", ".join(f"{t}({json.dumps(a)})" if a else f"{t}()" for t, a in missing)
                    messages.append(
                        Message(
                            "user",
                            f"Rejected: before answering you must call {todo}. "
                            "Check whether a dependency or config change explains the failure.",
                        )
                    )
                    continue
                verdict = Verdict.from_dict(obj["final"])
                if verdict.category is Category.UNKNOWN and bad_replies < 2:
                    bad_replies += 1
                    messages.append(
                        Message(
                            "user",
                            "category must be one of code_bug, test_bug, flaky, environment, "
                            "dependency. Send the final answer again.",
                        )
                    )
                    continue
                return ClusterAnalysis(cluster, verdict, "llm", steps)
            tool = obj.get("tool")
            if not tool or force:
                messages.append(Message("user", "Reply with a tool call or a 'final' answer."))
                continue
            args = obj.get("args") if isinstance(obj.get("args"), dict) else {}
            self._do(str(tool), args, str(obj.get("thought", "")), steps, messages)
        return ClusterAnalysis(
            cluster,
            heuristic_verdict(cluster, self.tools),
            "heuristic-fallback",
            steps,
            error="agent did not produce a valid final answer",
        )

    def analyze_all(self, clusters: Iterable[Cluster]) -> list[ClusterAnalysis]:
        return [self.analyze(c) for c in clusters]
