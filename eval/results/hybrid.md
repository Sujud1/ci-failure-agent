## Mode: `hybrid (gemini-3.5-flash-lite; derived from the llm run, no extra LLM calls)`

10 scenarios, 14 injected bugs, 38 failing tests, 17 clusters analyzed (14 scored against a bug).

| Metric | Value |
|---|---|
| Clustering pairwise F1 | 0.88 |
| Clustering ARI | 0.75 |
| Cluster purity | 1.00 |
| Root-cause count exact | 70% |
| Category accuracy | 100% |
| Fix usefulness (rubric 0-1) | 0.93 |
| Avg tool calls / cluster | 3.4 |
| Rule-based fallbacks (all analyzed clusters) | 0 / 17 |
| Hybrid: category taken from rules | 6 / 14 |
| Cluster re-runs after transient LLM errors | 9 |

| Scenario | Failures | Clusters (truth) | Pairwise F1 | Categories (pred / truth) | Fix |
|---|---|---|---|---|---|
| inventory-logic | 4 | 2 (1) | 0.67 | code_bug/code_bug | 1.00 |
| inventory-import | 2 | 1 (1) | 1.00 | code_bug/code_bug | 1.00 |
| inventory-logic+import | 5 | 2 (2) | 1.00 | code_bug/code_bug, code_bug/code_bug | 1.00 |
| weather-env | 3 | 1 (1) | 1.00 | environment/environment | 1.00 |
| weather-dependency | 4 | 1 (1) | 1.00 | dependency/dependency | 1.00 |
| weather-units | 2 | 1 (1) | 1.00 | code_bug/code_bug | 1.00 |
| weather-env+dep+units | 8 | 3 (3) | 1.00 | environment/environment, dependency/dependency, code_bug/code_bug | 0.67 |
| tasks-flaky | 3 | 2 (1) | 0.50 | flaky/flaky | 1.00 |
| tasks-test-bug | 2 | 1 (1) | 1.00 | test_bug/test_bug | 1.00 |
| tasks-flaky+test-bug | 5 | 3 (2) | 0.67 | flaky/flaky, test_bug/test_bug | 1.00 |
