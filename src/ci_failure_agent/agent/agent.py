"""LLM agent loop: inspects the repo with tools and returns a JSON verdict per cluster."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from ..llm.base import LLMError, LLMProvider, Message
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
Typical plan: read the failing source line, read the test, check the recent git diff, answer.
Use at most {{max_steps}} tool calls."""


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
    mode: str  # "llm" | "heuristic" | "heuristic-fallback"
    steps: list[Step] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "cluster": self.cluster.to_dict(),
            "verdict": self.verdict.to_dict(),
            "mode": self.mode,
            "steps": [s.__dict__ for s in self.steps],
            "error": self.error,
        }


class TriageAgent:
    def __init__(self, llm: LLMProvider | None, tools: RepoTools, max_steps: int = 8) -> None:
        self.llm = llm
        self.tools = tools
        self.max_steps = max_steps

    def analyze(self, cluster: Cluster) -> ClusterAnalysis:
        if self.llm is None:
            return ClusterAnalysis(cluster, heuristic_verdict(cluster, self.tools), "heuristic")
        try:
            return self._run(cluster)
        except LLMError as e:
            return ClusterAnalysis(
                cluster, heuristic_verdict(cluster, self.tools), "heuristic-fallback", error=str(e)
            )

    def _run(self, cluster: Cluster) -> ClusterAnalysis:
        system = SYSTEM_PROMPT.format(tools=_tools_doc(self.tools), max_steps=self.max_steps)
        messages = [Message("system", system), Message("user", describe_cluster(cluster))]
        steps: list[Step] = []
        bad_replies = 0
        for turn in range(self.max_steps + 2):
            force = turn >= self.max_steps
            if force:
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
            observation = self.tools.call(str(tool), args)
            steps.append(Step(str(tool), args, observation, str(obj.get("thought", ""))))
            messages.append(Message("user", f"Observation from {tool}:\n{observation}"))
        return ClusterAnalysis(
            cluster,
            heuristic_verdict(cluster, self.tools),
            "heuristic-fallback",
            steps,
            error="agent did not produce a valid final answer",
        )

    def analyze_all(self, clusters: Iterable[Cluster]) -> list[ClusterAnalysis]:
        return [self.analyze(c) for c in clusters]
