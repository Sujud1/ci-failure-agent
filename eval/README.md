# Benchmark

A small labeled benchmark I built myself for this project, by **injecting known bugs into
sample projects** and running their real test suites. It is not an established dataset:
10 scenarios, 14 bugs, 38 failing tests, 17 analyzed clusters.

| Bug id | Project | Type | Category | What changes |
|---|---|---|---|---|
| `inv_wrong_logic` | inventory | wrong logic | code_bug | `subtotal()` drops `* qty` |
| `inv_broken_import` | inventory | broken import | code_bug | `format_sku` renamed, importers not updated |
| `wx_missing_env` | weather | missing env var | environment | `WEATHER_API_KEY` not provided to the job |
| `wx_dependency` | weather | dependency version change | dependency | `fakelib` 1.4.2 -> 2.0.0 renames `timeout` kwarg |
| `wx_units_logic` | weather | wrong logic | code_bug | `c_to_f` uses 5/9 instead of 9/5 |
| `tasks_flaky` | tasks | flaky timing test | flaky | tests sync with `time.sleep` instead of `job.wait()` |
| `tasks_test_bug` | tasks | wrong test expectation | test_bug | assertions edited to wrong values |

The 10 scenarios (`bugs.py`) combine 1-3 bugs per run so clustering has to separate
root causes. `fakelib` is vendored under `vendor/site-packages` so it looks like a real
third-party package in stack traces.

## Protocol

1. Copy the project, commit a clean baseline, apply the scenario's edits and commit them
   as `"Update project"` (no hint in history; the agent can still `git diff`).
2. Run `pytest --junitxml` (with `WEATHER_API_KEY` set unless the scenario removes it).
3. **Ground truth**: run every bug *in isolation*; each failing test is labeled with the
   bug that makes it fail (ties broken by error type).
4. Cluster + analyze the combined run with `ci-failure-agent`.

## Metrics

- **Clustering**: pairwise F1 and Adjusted Rand Index between predicted clusters and
  true bugs (averaged over scenarios), purity, and how often the number of clusters
  equals the number of injected bugs.
- **Category accuracy**: for each bug, take the cluster holding most of its failures and
  compare the verdict's category to the label.
- **Fix usefulness**: rubric in [0, 1] on the *suggested fix + files* (not the root
  cause, which tends to echo the error): 0.5 for naming a file that must change, 0.5 for
  mentioning the key change (e.g. `qty`, `normalize_sku`, `WEATHER_API_KEY`,
  `timeout_s`/pin, `9/5`, `job.wait`, corrected expectation).

## Run

```bash
python eval/run_eval.py --mode heuristic          # rule-based baseline, no API key needed
python eval/run_eval.py --mode llm --delay 4      # Gemini agent; GEMINI_API_KEY in .env
python eval/run_eval.py --mode hybrid             # derived from results/llm.json, no API calls
```

Results are written to `eval/results/<mode>.{md,json}`.

- **Hybrid is derived, not re-run.** LLM-only and hybrid send identical prompts; hybrid
  only replaces the LLM's category with the rules' when the rules are ≥ 0.5 confident.
  The LLM-only run stores each LLM verdict with the rule verdict, and `--mode hybrid`
  merges them (`--live` calls Gemini instead).
- **17 clusters, 14 scored.** Over-splitting yields 3 more clusters than bugs. Metrics
  are scored per bug, on the cluster holding most of its failures, but every one of the
  17 cluster verdicts is recorded (`cluster_verdicts` in the JSON) and checked.
- **Fallbacks are retried.** A cluster whose verdict fell back to rules (503s, empty
  replies) is re-run up to `--retries` times. The LLM run exits non-zero and hybrid refuses
  to derive if *any* of the 17 clusters, scored or not, still has a fallback.
- **Quota.** `--budget` (default 450) caps the real API requests, retries included,
  under the 500/day free tier. Errors that can't be fixed by retrying (daily quota
  exhausted, retired model, bad key) stop the run.
