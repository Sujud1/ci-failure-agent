## Mode: `llm (gemini-3.5-flash-lite)`

10 scenarios, 14 injected bugs, 38 failing tests.

| Metric | Value |
|---|---|
| Clustering pairwise F1 | 0.88 |
| Clustering ARI | 0.75 |
| Cluster purity | 1.00 |
| Root-cause count exact | 70% |
| Category accuracy | 57% |
| Fix usefulness (rubric 0-1) | 0.86 |
| Avg tool calls / cluster | 1.7 |
| Rule-based fallbacks | 4 / 14 |

| Scenario | Failures | Clusters (truth) | Pairwise F1 | Categories (pred / truth) | Fix |
|---|---|---|---|---|---|
| inventory-logic | 4 | 2 (1) | 0.67 | code_bug/code_bug | 1.00 |
| inventory-import | 2 | 1 (1) | 1.00 | code_bug/code_bug | 1.00 |
| inventory-logic+import | 5 | 2 (2) | 1.00 | code_bug/code_bug, code_bug/code_bug | 1.00 |
| weather-env | 3 | 1 (1) | 1.00 | environment/environment | 1.00 |
| weather-dependency | 4 | 1 (1) | 1.00 | code_bug/dependency ✗ | 1.00 |
| weather-units | 2 | 1 (1) | 1.00 | code_bug/code_bug | 1.00 |
| weather-env+dep+units | 8 | 3 (3) | 1.00 | environment/environment, code_bug/dependency ✗, code_bug/code_bug | 0.83 |
| tasks-flaky | 3 | 2 (1) | 0.50 | test_bug/flaky ✗ | 1.00 |
| tasks-test-bug | 2 | 1 (1) | 1.00 | code_bug/test_bug ✗ | 0.50 |
| tasks-flaky+test-bug | 5 | 3 (2) | 0.67 | test_bug/flaky ✗, code_bug/test_bug ✗ | 0.50 |
