# ci-failure-agent

[![CI](https://github.com/Sujud1/ci-failure-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Sujud1/ci-failure-agent/actions/workflows/ci.yml)
[![coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Sujud1/ci-failure-agent/badges/coverage.json)](https://github.com/Sujud1/ci-failure-agent/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

**An AI agent that reads failing CI test results and logs, groups failures that share a
root cause, and explains each cause with a category, a confidence and a suggested fix.**

```text
12 failures -> 3 root causes
```

## The problem

A red CI run rarely means *N* separate bugs. One renamed function breaks every module
that imports it; one missing secret fails every test that touches the database. Engineers
still triage these failure by failure: scroll the log, open the trace, find the line,
check what changed, decide whether it is their bug, the test's fault, a flaky test or a
broken environment. That is slow, repetitive work.

`ci-failure-agent` automates the first pass:

1. **Parse** pytest JUnit XML reports and raw CI logs (GitHub Actions style).
2. **Cluster** failures by root cause, so you read 3 explanations instead of 12 traces.
3. **Investigate** each cluster with an LLM agent that can read the failing source, the
   test, search the repo and inspect the recent git diff.
4. **Report** a JSON verdict per cluster: root cause, category (`code_bug`, `test_bug`,
   `flaky`, `environment`, `dependency`), confidence and suggested fix. You get it in the
   terminal, as a PR comment, or through MCP tools for other agents.

## Architecture

```mermaid
flowchart LR
    subgraph Inputs
        X[JUnit XML]
        L[Raw CI log<br/>GitHub Actions]
    end
    subgraph Parsers
        P1[junit.py]
        P2[gha_log.py]
        T[traceback.py<br/>error type, message,<br/>failing file:line]
    end
    X --> P1 --> T
    L --> P2 --> T
    T --> F[(Failure list)]
    F --> C[Clustering<br/>normalize -> fingerprint buckets<br/>-> TF-IDF + frames<br/>average-linkage]
    C --> K[(Clusters<br/>N failures -> K causes)]
    K --> A{TriageAgent}
    A -- JSON tool call --> R[RepoTools<br/>read_source / read_test<br/>search_repo / list_files<br/>git_diff / recent_commits]
    R -- observation --> A
    A <--> LLM[LLMProvider<br/>Gemini / FakeLLM]
    A -. no key or LLM error .-> H[Rule-based heuristics]
    A --> V[(Verdict JSON<br/>root cause, category,<br/>confidence, fix)]
    H --> V
    V --> O1[CLI: text / markdown / json]
    V --> O2[GitHub Action<br/>PR comment + job summary]
    V --> O3[MCP server<br/>for Claude Code & other agents]
```

| Module | Role |
|---|---|
| [`parsers/`](src/ci_failure_agent/parsers) | JUnit XML and CI log parsing; extracts test id, error type, message, stack trace, failing file and line (deepest *project* frame, skipping stdlib and site-packages). Strips timestamps and ANSI codes, including the `#x1B[` escapes pytest writes into XML. |
| [`clustering.py`](src/ci_failure_agent/clustering.py) | Normalizes paths, numbers, hex addresses, UUIDs, timestamps and IPs; buckets identical fingerprints; merges buckets with average-linkage clustering over TF-IDF cosine, project-frame overlap and error-type match. |
| [`agent/`](src/ci_failure_agent/agent) | Provider-agnostic JSON tool loop with a step budget, recovery from invalid JSON or categories, a sandboxed read-only toolset, and a heuristic fallback. |
| [`llm/`](src/ci_failure_agent/llm) | `LLMProvider` protocol, Gemini implementation (`google-genai`, JSON mode, retries), and `FakeLLM` for tests. |
| [`mcp_server.py`](src/ci_failure_agent/mcp_server.py) | MCP tools: `parse_ci_failures`, `cluster_ci_failures`, `analyze_ci_failures`. |
| [`github.py`](src/ci_failure_agent/github.py), [`action.yml`](action.yml) | Posts or updates a single PR comment, found by a hidden marker. |
| [`eval/`](eval) | Labeled bug-injection benchmark. |

The agent protocol is plain JSON rather than a vendor's native function calling, so any
chat model can drive it and tests can script it exactly:

```json
{"thought": "check what changed", "tool": "git_diff", "args": {"path": "src/weather/client.py"}}
{"thought": "kwarg renamed in fakelib 2.0", "final": {
  "root_cause": "fakelib 2.0 renamed fetch_json(timeout=) to timeout_s; client.py still passes timeout.",
  "category": "dependency", "confidence": 0.85,
  "suggested_fix": "In src/weather/client.py call http.fetch_json(url, timeout_s=5, ...) or pin fakelib<2 in requirements.txt.",
  "evidence": ["requirements.txt: fakelib==1.4.2 -> 2.0.0"], "files": ["src/weather/client.py"]}}
```
(The JSON above shows the format. Real outputs come from `cfa analyze --format json`.)

## Quickstart

```bash
git clone https://github.com/Sujud1/ci-failure-agent && cd ci-failure-agent
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[all,dev]"
cp .env.example .env                                     # add GEMINI_API_KEY (never committed)
```

```bash
cfa parse   reports/junit.xml                 # just the failures
cfa cluster reports/ ci.log                   # "N failures -> K root causes"
cfa analyze reports/junit.xml --repo .        # LLM agent verdict per cluster
cfa analyze reports/junit.xml --repo . --no-llm --format markdown -o triage.md
cfa analyze ... --format json -v              # machine-readable, prints tool calls
```

Without `GEMINI_API_KEY`, `analyze` falls back to rule-based analysis and says so.
`CFA_MODEL` selects the Gemini model (default `gemini-3.5-flash-lite`).

## Demo

A benchmark project with **three injected bugs** at once: a missing CI secret, a
dependency upgrade that renamed a keyword argument, and a wrong unit conversion. This is
real output of `cfa analyze junit.xml --repo . --no-llm`, the rule-based mode. The LLM
mode produces the same clusters, with explanations built from the source and the git
diff.

```text
8 failures -> 3 root causes

[1] 3 failure(s)  KeyError: 'WEATHER_API_KEY' @ config.py:api_key
    location: src/weather/config.py:8
    - tests/test_client.py::test_client_reads_key_from_env
    - tests/test_client.py::test_client_headers
    - tests/test_client.py::test_client_forecast_default_key
    category:   environment (confidence 70%)
    root cause: Environment variable WEATHER_API_KEY is not set in CI.
    fix:        Set WEATHER_API_KEY in the CI job env (or secrets), or give it a default via os.environ.get('WEATHER_API_KEY', ...).

[2] 3 failure(s)  TypeError: fetch_json() got an unexpected keyword argument 'timeout'. Did you mean 'timeout_s'? @ client.py:fetch_forecast
    location: src/weather/client.py:8
    - tests/test_fetch.py::test_fetch_known_city
    - tests/test_fetch.py::test_fetch_other_city
    - tests/test_fetch.py::test_fetch_unknown_city
    category:   dependency (confidence 45%)
    root cause: Library API changed: TypeError: fetch_json() got an unexpected keyword argument 'timeout'. Did you mean 'timeout_s'?
    fix:        Pin the dependency to the last working version or update the call site to the new API.

[3] 2 failure(s)  AssertionError: assert <n> == <n> + where <n> = c_to_f(<n>)
    location: tests/test_units.py:5
    - tests/test_units.py::test_c_to_f_boiling
    - tests/test_units.py::test_c_to_f_negative
    category:   code_bug (confidence 40%)
    root cause: AssertionError in test assertion: assert 87.6 == 212.0 + where 87.6 = c_to_f(100)
    fix:        Inspect the logic exercised at tests/test_units.py:5; the code under test likely returns a wrong value or raises unexpectedly.
```

The same report rendered as a PR comment (`--format markdown`) starts with a summary
table, then one collapsible section per root cause.

## MCP server

Expose the toolkit to Claude Code or any other MCP client:

```bash
pip install -e ".[mcp,gemini]"
claude mcp add ci-failure-agent -- cfa-mcp
```

| Tool | What it does |
|---|---|
| `parse_ci_failures(paths?, text?)` | Structured failures from report files, directories or pasted log text. |
| `cluster_ci_failures(paths?, text?, threshold)` | Root-cause groups plus the "N failures -> K root causes" summary. |
| `analyze_ci_failures(paths?, text?, repo, use_llm, max_clusters, max_steps, output)` | Full verdicts as JSON, or a ready-to-post Markdown report. |

The calling agent can use the cheap tools (parse, cluster) and do the reasoning itself,
or delegate the investigation with `analyze_ci_failures`. Works with `mcp` 2.x
(`MCPServer`) and 1.x (`FastMCP`).

## GitHub Action

Add a triage job that runs **only when the test job fails**:

```yaml
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pip install -e . pytest && pytest --junitxml=reports/junit.xml
      - uses: actions/upload-artifact@v4
        if: failure()
        with: { name: test-reports, path: reports/ }

  triage:
    needs: test
    if: failure()
    uses: Sujud1/ci-failure-agent/.github/workflows/analyze-failures.yml@main
    permissions: { contents: read, pull-requests: write }
    with:
      artifact-name: test-reports
      dry-run: false          # default true: job summary only, no PR comment
    secrets:
      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
```

The composite action can also run inside an existing job:
`uses: Sujud1/ci-failure-agent@main` with `reports`, `repo-path`, `dry-run`,
`gemini-api-key` and `max-clusters` (see [`action.yml`](action.yml)). The report
always goes to the job summary. With `dry-run: false` on a pull request, it creates one
comment and updates that same comment on later runs instead of adding new ones.
[`action-selftest.yml`](.github/workflows/action-selftest.yml) exercises the action on
every change, using a project with injected bugs.

## Evaluation

The [benchmark](eval/README.md) injects **7 bug types** into 3 small sample projects,
across 10 scenarios with 1–3 simultaneous bugs each (14 bug instances, 38 failing tests):

- wrong logic
- broken import
- missing env var
- dependency version change
- flaky timing test
- wrong test expectation

Each scenario runs the project's real test suite. Ground truth comes from running every
bug in isolation. The changes are committed with a neutral message, so the agent can
`git diff` but gets no hint from history.

| Metric | Rule-based (no LLM) | LLM agent (`gemini-3.5-flash-lite`) |
|---|---|---|
| Clustering pairwise F1 | **0.88** | same clustering ¹ |
| Clustering ARI | 0.75 | same clustering ¹ |
| Cluster purity (no merged causes) | **1.00** | same clustering ¹ |
| Root-cause count exact | 70% | same clustering ¹ |
| Category accuracy | **86%** (12/14) | 57% (8/14) ² |
| Fix usefulness (rubric 0–1) | 0.64 | **0.86** ² |
| Avg tool calls / cluster | 0 | 1.7 |
| Verdicts that fell back to rules | — | 4/14 ³ |

<details><summary>Per-scenario results (rule-based)</summary>

| Scenario | Failures | Clusters (truth) | Pairwise F1 | Category (pred / truth) | Fix |
|---|---|---|---|---|---|
| inventory-logic | 4 | 2 (1) | 0.67 | code_bug/code_bug | 0.50 |
| inventory-import | 2 | 1 (1) | 1.00 | code_bug/code_bug | 0.50 |
| inventory-logic+import | 5 | 2 (2) | 1.00 | code_bug/code_bug, code_bug/code_bug | 0.50 |
| weather-env | 3 | 1 (1) | 1.00 | environment/environment | 1.00 |
| weather-dependency | 4 | 1 (1) | 1.00 | dependency/dependency | 1.00 |
| weather-units | 2 | 1 (1) | 1.00 | code_bug/code_bug | 0.50 |
| weather-env+dep+units | 8 | 3 (3) | 1.00 | environment/environment, dependency/dependency, code_bug/code_bug | 0.83 |
| tasks-flaky | 3 | 2 (1) | 0.50 | flaky/flaky | 0.50 |
| tasks-test-bug | 2 | 1 (1) | 1.00 | code_bug/test_bug ✗ | 0.50 |
| tasks-flaky+test-bug | 5 | 3 (2) | 0.67 | flaky/flaky, code_bug/test_bug ✗ | 0.50 |

</details>

¹ Clustering runs before the agent and doesn't use the LLM.
² Counted over all 14 bugs, including the 4 fallbacks. Over the 10 verdicts that
Gemini actually produced: category 50% (5/10), fix usefulness 0.90.
³ Gemini returned 503 "high demand" errors or empty responses after 5 retries; the agent
then used the rule-based verdict. Reproduce with
`python eval/run_eval.py --mode llm --delay 4`; full output is in
[`eval/results/llm.md`](eval/results/llm.md) and `llm.json`.

**Rule-based vs LLM.** The two are good at different things. The LLM agent writes far
more useful fixes (0.90 vs 0.64 on the verdicts it produced). It names the exact line and
change, e.g. "in `client.py` change `timeout=5` to `timeout_s=5`", where the rules give
generic advice. But it labels categories worse (57% vs 86%). It treated the dependency
upgrade as a `code_bug` because it fixed the call site after one tool call, without
looking at the `requirements.txt` bump. It called the sleep-based worker tests `test_bug`
rather than `flaky`, a defensible but wrong label. Its one confident miss was the wrong
test expectation, where it proposed "fixing" correct code. Neither approach detects a
test bug yet. The obvious next steps are using both together (rule category plus LLM
fix) and requiring a `git_diff` call before the agent may answer.

**Reading the numbers.**

- **Purity is 1.0:** clustering never merged two different root causes. Its errors all
  come from over-splitting. Assertion failures that call *different* functions broken by
  the *same* change (`subtotal()` vs `total_with_tax()` vs `invoice_summary()`) have no
  common frame or message, so text similarity keeps them apart. Splitting is the cheaper
  mistake: you read one extra explanation instead of missing a cause.
- **Category errors:** the rule-based baseline gets environment, dependency, flaky and
  code-bug cases right, but it cannot tell a wrong test from wrong code. That needs the
  git diff showing that only the test file changed. The agent can call `git_diff`, but
  in this run it didn't use it to catch the test bug (see above).
- **Fix usefulness:** scored on the suggested fix only, never the echoed error message.
  Generic advice like "inspect the logic at tests/x.py:5" earns 0.5.

## Development

```bash
pip install -e ".[all,dev]"
ruff check . && ruff format --check .
pytest --cov                                  # every test uses FakeLLM; no network, no key
python eval/run_eval.py --mode heuristic
```

CI ([`ci.yml`](.github/workflows/ci.yml)) runs lint and tests on Python 3.10–3.13, plus
the heuristic benchmark (results in the job summary). It also publishes the coverage
badge to the `badges` branch.

```text
src/ci_failure_agent/   parsers/  clustering.py  agent/  llm/  report.py  cli.py
                        mcp_server.py  github.py  evaluation.py  models.py  config.py
eval/                   projects/  bugs.py  run_eval.py  results/
tests/                  one test module per source module + fixtures/ (real pytest output)
```

## Limitations

- **Python / pytest first.** Parsers understand pytest's long tracebacks and CPython
  tracebacks. Other JUnit producers (Jest, Go, JUnit 5) parse generically: test name,
  message, type. Their stack traces don't yield file and line yet.
- **Lexical clustering.** Similarity is token-based, not semantic. It doesn't know that
  `total_with_tax` calls `subtotal`, so causes that surface through different functions
  can split (see above). Merging clusters whose verdicts point at the same change is a
  natural next step.
- **No run history.** "Flaky" is inferred from the code and the error (sleeps, timeouts,
  races), not from pass/fail history across reruns, which would be a much stronger signal.
- **Small benchmark.** 14 hand-built bug instances in toy projects. The bugs are
  realistic, but the projects are small and the fix rubric is keyword-based. Treat the
  numbers as a regression check, not a leaderboard.
- **LLM caveats.** Verdicts can be wrong but confident. Confidence is self-reported, not
  calibrated. The agent only reads code (tools are read-only and sandboxed to the repo
  root) and never runs anything. It sends code snippets and logs to the LLM provider, so
  check that this is acceptable for your codebase.
- **Logs are truncated** to keep prompts small (stack traces to ~4k characters, tool
  output to ~8k), so very long traces lose their middle.

## License

[MIT](LICENSE)
