"""Run the labeled benchmark.

For every scenario: copy a sample project, commit a clean baseline, inject the
scenario's bugs in a second commit, run pytest -> JUnit XML, then cluster and
analyze with ci-failure-agent. Ground truth for each failing test comes from
running every bug in isolation.

    python eval/run_eval.py --mode heuristic
    python eval/run_eval.py --mode llm --delay 4      # LLM only; needs GEMINI_API_KEY in .env
    python eval/run_eval.py --mode hybrid             # derived from llm.json: no LLM calls
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

from bugs import BASE_ENV, BUGS, SCENARIOS, Bug, Scenario  # noqa: E402

from ci_failure_agent.agent import RepoTools, TriageAgent, heuristic_verdict  # noqa: E402
from ci_failure_agent.agent.agent import DEFAULT_RULE_THRESHOLD, merge_verdicts  # noqa: E402
from ci_failure_agent.clustering import cluster_failures, normalize_text  # noqa: E402
from ci_failure_agent.config import load_settings  # noqa: E402
from ci_failure_agent.evaluation import (  # noqa: E402
    adjusted_rand_index,
    fix_usefulness,
    pairwise_scores,
    purity,
)
from ci_failure_agent.llm import LLMFatalError, get_provider  # noqa: E402
from ci_failure_agent.models import Failure, Verdict  # noqa: E402
from ci_failure_agent.parsers import parse_junit  # noqa: E402

WORK = HERE / ".work"
PROJECTS = HERE / "projects"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "bench",
    "GIT_AUTHOR_EMAIL": "bench@example.com",
    "GIT_COMMITTER_NAME": "bench",
    "GIT_COMMITTER_EMAIL": "bench@example.com",
}


def git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        env={**os.environ, **GIT_ENV},
    )


def apply_bug(root: Path, bug: Bug) -> None:
    for rel, old, new in bug.edits:
        p = root / rel
        text = p.read_text(encoding="utf-8")
        if old is None:
            text = new
        else:
            if old not in text:
                raise RuntimeError(f"{bug.id}: {old!r} not found in {rel}")
            text = text.replace(old, new)
        p.write_text(text, encoding="utf-8", newline="\n")


def prepare(name: str, project: str, bugs: list[Bug]) -> Path:
    root = WORK / name
    if root.exists():
        shutil.rmtree(root, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
    shutil.copytree(PROJECTS / project, root, ignore=shutil.ignore_patterns("__pycache__"))
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Initial import")
    for b in bugs:
        apply_bug(root, b)
    if any(b.edits for b in bugs):
        git(root, "commit", "-q", "-am", "Update project")  # neutral: no hint in history
    else:
        git(root, "commit", "-q", "--allow-empty", "-m", "Update project")
    return root


def run_pytest(root: Path, bugs: list[Bug]) -> list[Failure]:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH"}}
    env.update(BASE_ENV)
    for b in bugs:
        for var in b.unset_env:
            env.pop(var, None)
    report = root / "report.xml"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--continue-on-collection-errors",
            f"--junitxml={report}",
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    failures = parse_junit(report)
    report.unlink()
    return failures


def ground_truth(scenario: Scenario) -> dict[str, list[tuple[str, str]]]:
    """test_id -> [(bug_id, error_type), ...] from isolated runs of each bug."""
    labels: dict[str, list[tuple[str, str]]] = {}
    for bug_id in scenario.bugs:
        root = prepare(f"{scenario.id}__only__{bug_id}", scenario.project, [BUGS[bug_id]])
        for f in run_pytest(root, [BUGS[bug_id]]):
            labels.setdefault(f.test_id, []).append((bug_id, f.error_type))
    return labels


def label_for(f: Failure, labels: dict[str, list[tuple[str, str]]]) -> str | None:
    cands = labels.get(f.test_id, [])
    if len(cands) == 1:
        return cands[0][0]
    same_type = [b for b, t in cands if t == f.error_type]
    return same_type[0] if len(same_type) == 1 else None


class Throttled:
    """Wrap a provider to space out calls and enforce a hard request budget."""

    def __init__(self, inner, delay: float, budget: int | None = None):
        self.inner, self.delay, self.name, self.calls = inner, delay, inner.name, 0
        self.budget = budget
        self._last = 0.0

    @property
    def requests(self) -> int:
        """API requests actually sent (the provider's own retries included)."""
        return getattr(self.inner, "requests", self.calls)

    def complete(self, messages, *, json_mode=False):
        if self.budget is not None and self.requests >= self.budget:
            raise LLMFatalError(f"request budget of {self.budget} reached")
        wait = self.delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        self.calls += 1
        return self.inner.complete(messages, json_mode=json_mode)


def analyze_with_retries(agent: TriageAgent, cluster, retries: int, wait: float):
    """Re-run a cluster whose verdict fell back to rules (503s, empty replies, no final)."""
    a = agent.analyze(cluster)
    attempt = 0
    while agent.llm is not None and a.mode == "heuristic-fallback" and attempt < retries:
        if a.fatal:
            sys.exit(f"aborting: {a.error}")
        attempt += 1
        print(f"    retry {attempt}/{retries} for cluster {cluster.id}: {a.error}", flush=True)
        time.sleep(wait * attempt)
        a = agent.analyze(cluster)
    return a, attempt


def run_scenario(
    scenario: Scenario,
    llm,
    max_steps: int,
    agent_mode: str = "rules",
    retries: int = 0,
    retry_wait: float = 30.0,
) -> dict:
    bugs = [BUGS[b] for b in scenario.bugs]
    labels = ground_truth(scenario)
    root = prepare(scenario.id, scenario.project, bugs)
    failures = run_pytest(root, bugs)
    clusters = cluster_failures(failures)
    cluster_of = {id(f): c.id for c in clusters for f in c.failures}

    truth, pred, unlabeled = [], [], 0
    for f in failures:
        lab = label_for(f, labels)
        if lab is None:
            unlabeled += 1
            continue
        truth.append(lab)
        pred.append(cluster_of[id(f)])

    tools = RepoTools(root)
    rule_verdicts = {c.id: heuristic_verdict(c, tools) for c in clusters}
    agent = TriageAgent(llm, tools, max_steps=max_steps, mode=agent_mode)
    analyses, retried = {}, {}
    for c in clusters:
        analyses[c.id], retried[c.id] = analyze_with_retries(agent, c, retries, retry_wait)

    per_bug = []
    for bug in bugs:
        members = Counter(p for t, p in zip(truth, pred, strict=True) if t == bug.id)
        if not members:
            per_bug.append({"bug": bug.id, "detected": False})
            continue
        cid = members.most_common(1)[0][0]
        a = analyses[cid]
        v = a.verdict
        record = score_bug(bug, v)
        if a.mode == "llm":
            # saved so hybrid can be computed from these exact LLM answers later
            record["llm_verdict"] = v.to_dict()
            record["rule_verdict"] = rule_verdicts[cid].to_dict()
        per_bug.append(
            {
                **record,
                "cluster_id": cid,
                "mode": a.mode,
                "error": a.error,
                "retries": retried[cid],
                "category_source": a.category_source,
                "llm_category": a.llm_category,
                "rule_category": a.rule_category,
                "tool_calls": len(a.steps),
                "tools": [st.tool for st in a.steps],
                "root_cause": v.root_cause,
                "suggested_fix": v.suggested_fix,
            }
        )
    # every analyzed cluster, scored or not: extra clusters from over-splitting are
    # analyzed by the agent too, and a rule-based fallback there must not go unnoticed
    scored = {}
    for b in per_bug:
        if b.get("detected"):
            scored.setdefault(b["cluster_id"], []).append(b["bug"])
    cluster_verdicts = [
        {
            "cluster_id": c.id,
            "size": c.size,
            "scored_for": scored.get(c.id, []),
            "mode": analyses[c.id].mode,
            "category": analyses[c.id].verdict.category.value,
            "error": analyses[c.id].error,
            "retries": retried[c.id],
            "tools": [st.tool for st in analyses[c.id].steps],
        }
        for c in clusters
    ]
    pw = pairwise_scores(truth, pred)
    return {
        "cluster_verdicts": cluster_verdicts,
        "scenario": scenario.id,
        "bugs": list(scenario.bugs),
        "failures": len(failures),
        "unlabeled": unlabeled,
        "clusters": len(clusters),
        "cluster_sizes": [c.size for c in clusters],
        "signatures": [normalize_text(c.signature)[:100] for c in clusters],
        "pairwise": pw,
        "ari": adjusted_rand_index(truth, pred),
        "purity": purity(truth, pred),
        "count_exact": len(clusters) == len(bugs),
        "per_bug": per_bug,
    }


def score_bug(bug: Bug, v: Verdict) -> dict:
    # score only the fix + files: the root cause often just echoes the error message
    text = f"{v.suggested_fix}\n{' '.join(v.files)}"
    return {
        "bug": bug.id,
        "detected": True,
        "expected_category": bug.category,
        "predicted_category": v.category.value,
        "category_correct": v.category.value == bug.category,
        "fix_score": fix_usefulness(text, bug.fix_files, bug.fix_keywords),
        "confidence": v.confidence,
    }


def derive_hybrid(llm_doc: dict, threshold: float = DEFAULT_RULE_THRESHOLD) -> dict:
    """Hybrid results from a saved LLM-only run, without calling the LLM again.

    LLM-only and hybrid send identical prompts; hybrid only post-processes the LLM verdict
    with merge_verdicts(). Clustering is identical, so only per-bug verdicts change."""
    scenarios = []
    for r in llm_doc["scenarios"]:
        per_bug = []
        for b in r["per_bug"]:
            if not b.get("detected"):
                per_bug.append(b)
                continue
            if "llm_verdict" not in b:
                raise SystemExit(f"{r['scenario']}/{b['bug']}: no saved LLM verdict (fallback?)")
            llm_v = Verdict.from_dict(b["llm_verdict"])
            rule_v = Verdict.from_dict(b["rule_verdict"])
            merged, source = merge_verdicts(llm_v, rule_v, threshold)
            per_bug.append(
                {
                    **b,
                    **score_bug(BUGS[b["bug"]], merged),
                    "mode": "hybrid",
                    "category_source": source,
                    "llm_category": llm_v.category.value,
                    "rule_category": rule_v.category.value,
                    "suggested_fix": merged.suggested_fix,
                }
            )
        scenarios.append({**r, "per_bug": per_bug})
    return {"scenarios": scenarios}


def summarize(results: list[dict]) -> dict:
    bugs = [b for r in results for b in r["per_bug"] if b["detected"]]
    by_cat: dict[str, list[bool]] = {}
    for b in bugs:
        by_cat.setdefault(b["expected_category"], []).append(b["category_correct"])
    return {
        "scenarios": len(results),
        "bugs": sum(len(r["bugs"]) for r in results),
        "failures": sum(r["failures"] for r in results),
        "pairwise_f1": statistics.mean(r["pairwise"]["f1"] for r in results),
        "ari": statistics.mean(r["ari"] for r in results),
        "purity": statistics.mean(r["purity"] for r in results),
        "cluster_count_exact": sum(r["count_exact"] for r in results) / len(results),
        "category_accuracy": sum(b["category_correct"] for b in bugs) / len(bugs),
        "category_accuracy_by_type": {k: sum(v) / len(v) for k, v in sorted(by_cat.items())},
        "fix_usefulness": statistics.mean(b["fix_score"] for b in bugs),
        "avg_tool_calls": statistics.mean(b["tool_calls"] for b in bugs),
        "fallbacks": sum(b["mode"] == "heuristic-fallback" for b in bugs),
        "category_from_rules": sum(
            b["mode"] == "hybrid" and b.get("category_source") == "rules" for b in bugs
        ),
        "retries": sum(cv["retries"] for r in results for cv in r.get("cluster_verdicts", [])),
        "clusters_analyzed": sum(len(r.get("cluster_verdicts", [])) for r in results),
        "clusters_scored": sum(
            bool(cv["scored_for"]) for r in results for cv in r.get("cluster_verdicts", [])
        ),
        "cluster_fallbacks": sum(
            cv["mode"] == "heuristic-fallback"
            for r in results
            for cv in r.get("cluster_verdicts", [])
        ),
    }


def markdown(mode: str, results: list[dict], s: dict) -> str:
    out = [
        f"## Mode: `{mode}`",
        "",
        f"{s['scenarios']} scenarios, {s['bugs']} injected bugs, {s['failures']} failing tests, "
        f"{s['clusters_analyzed']} clusters analyzed "
        f"({s['clusters_scored']} scored against a bug).",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Clustering pairwise F1 | {s['pairwise_f1']:.2f} |",
        f"| Clustering ARI | {s['ari']:.2f} |",
        f"| Cluster purity | {s['purity']:.2f} |",
        f"| Root-cause count exact | {s['cluster_count_exact']:.0%} |",
        f"| Category accuracy | {s['category_accuracy']:.0%} |",
        f"| Fix usefulness (rubric 0-1) | {s['fix_usefulness']:.2f} |",
        f"| Avg tool calls / cluster | {s['avg_tool_calls']:.1f} |",
        f"| Rule-based fallbacks (all analyzed clusters) | "
        f"{s['cluster_fallbacks']} / {s['clusters_analyzed']} |",
        f"| Hybrid: category taken from rules | {s['category_from_rules']} / {s['bugs']} |",
        f"| Cluster re-runs after transient LLM errors | {s['retries']} |",
        "",
        "| Scenario | Failures | Clusters (truth) | Pairwise F1 "
        "| Categories (pred / truth) | Fix |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        cats = ", ".join(
            f"{b.get('predicted_category', '-')}/{b.get('expected_category', '-')}"
            + ("" if b.get("category_correct") else " ✗")
            for b in r["per_bug"]
        )
        fix = statistics.mean(b.get("fix_score", 0) for b in r["per_bug"])
        out.append(
            f"| {r['scenario']} | {r['failures']} | {r['clusters']} ({len(r['bugs'])}) | "
            f"{r['pairwise']['f1']:.2f} | {cats} | {fix:.2f} |"
        )
    return "\n".join(out) + "\n"


def scrub_paths(text: str, root: Path | None = None) -> str:
    """Make absolute paths under the repo relative, so results don't leak local paths.

    LLM verdicts quote error messages verbatim, and those contain the checkout path.
    Handles native, forward-slash and JSON-escaped spellings, case-insensitively.
    """
    root = root or HERE.parent
    spellings = {str(root), root.as_posix(), json.dumps(str(root))[1:-1]}
    for prefix in sorted(spellings, key=len, reverse=True):
        text = re.sub(re.escape(prefix) + r"(\\\\|\\|/)?", "", text, flags=re.IGNORECASE)
    return text


def write_results(tag: str, mode_name: str, results: list[dict], extra: dict | None = None):
    s = summarize(results)
    s.update(extra or {})
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    doc = json.dumps({"mode": mode_name, "summary": s, "scenarios": results}, indent=2)
    (out_dir / f"{tag}.json").write_text(scrub_paths(doc) + "\n", encoding="utf-8")
    (out_dir / f"{tag}.md").write_text(
        scrub_paths(markdown(mode_name, results, s)), encoding="utf-8"
    )
    print(json.dumps(s, indent=2))
    return s


def write_derived_hybrid(source: Path) -> int:
    if not source.exists():
        print(f"{source} not found: run --mode llm first", file=sys.stderr)
        return 2
    llm_doc = json.loads(source.read_text(encoding="utf-8"))
    summary = llm_doc["summary"]
    if "cluster_fallbacks" not in summary or summary["cluster_fallbacks"] or summary["fallbacks"]:
        print(
            f"{source}: not every analyzed cluster has a real LLM verdict; rerun --mode llm",
            file=sys.stderr,
        )
        return 1
    derived = derive_hybrid(llm_doc)
    base = llm_doc["mode"].split("(", 1)[-1].rstrip(")")
    write_results(
        "hybrid", f"hybrid ({base}; derived from the llm run, no extra LLM calls)",
        derived["scenarios"], {"derived_from": source.name, "api_requests": 0},
    )  # fmt: skip
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["heuristic", "llm", "hybrid"], default="heuristic")
    ap.add_argument("--retries", type=int, default=6, help="re-runs per cluster on fallback")
    ap.add_argument("--retry-wait", type=float, default=30.0, help="seconds, grows linearly")
    ap.add_argument(
        "--budget", type=int, default=450, help="hard cap on API requests (free tier: 500/day)"
    )
    ap.add_argument(
        "--from",
        dest="source",
        default=str(HERE / "results" / "llm.json"),
        help="hybrid: LLM-only results to derive from",
    )
    ap.add_argument(
        "--live", action="store_true", help="hybrid: call the LLM instead of deriving from --from"
    )
    ap.add_argument("--delay", type=float, default=0.0, help="min seconds between LLM calls")
    ap.add_argument("--max-steps", type=int, default=6)
    ap.add_argument("--only", nargs="*", help="scenario ids to run")
    args = ap.parse_args(argv)

    if args.mode == "hybrid" and not args.live:
        return write_derived_hybrid(Path(args.source))

    llm = None
    if args.mode in ("llm", "hybrid"):
        settings = load_settings(HERE.parent / ".env")
        llm = get_provider(settings)
        if llm is None:
            print(f"GEMINI_API_KEY not set (.env); cannot run --mode {args.mode}", file=sys.stderr)
            return 2
        llm = Throttled(llm, args.delay, args.budget)
        mode_name = f"{args.mode} ({settings.model})"
    else:
        mode_name = "heuristic (no LLM)"

    WORK.mkdir(exist_ok=True)
    results = []
    for sc in SCENARIOS:
        if args.only and sc.id not in args.only:
            continue
        t0 = time.time()
        agent_mode = "rules" if args.mode == "heuristic" else args.mode
        r = run_scenario(sc, llm, args.max_steps, agent_mode, args.retries, args.retry_wait)
        results.append(r)
        cats = [b.get("predicted_category") for b in r["per_bug"]]
        print(
            f"{sc.id:28s} failures={r['failures']:2d} clusters={r['clusters']} "
            f"(truth {len(sc.bugs)}) f1={r['pairwise']['f1']:.2f} cats={cats} "
            f"[{time.time() - t0:.0f}s]",
            flush=True,
        )
    extra = {"llm_calls": llm.calls, "api_requests": llm.requests} if llm is not None else {}
    s = write_results(args.mode, mode_name, results, extra)
    if llm is not None:
        not_llm = [
            (r["scenario"], cv["cluster_id"], cv["mode"], cv["error"])
            for r in results
            for cv in r["cluster_verdicts"]
            if cv["mode"] != args.mode
        ]
        if not_llm:
            print(f"WARNING: {len(not_llm)} of {s['clusters_analyzed']} cluster verdicts are not "
                  f"real {args.mode} answers: {not_llm}", file=sys.stderr)  # fmt: skip
            return 1  # results are written, but they are not all real LLM verdicts
        print(f"all {s['clusters_analyzed']} cluster verdicts are real {args.mode} answers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
