"""Metrics for the labeled benchmark (see eval/run_eval.py)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Sequence
from itertools import combinations
from math import comb


def pairwise_scores(truth: Sequence[Hashable], pred: Sequence[Hashable]) -> dict[str, float]:
    """Pairwise precision / recall / F1: a pair is positive if both items share a cluster."""
    if len(truth) != len(pred):
        raise ValueError("truth and pred must have the same length")
    tp = fp = fn = 0
    for i, j in combinations(range(len(truth)), 2):
        same_t, same_p = truth[i] == truth[j], pred[i] == pred[j]
        tp += same_t and same_p
        fp += same_p and not same_t
        fn += same_t and not same_p
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def adjusted_rand_index(truth: Sequence[Hashable], pred: Sequence[Hashable]) -> float:
    """Adjusted Rand Index (1.0 = identical partitions, ~0 = random)."""
    if len(truth) != len(pred):
        raise ValueError("truth and pred must have the same length")
    n = len(truth)
    if n < 2:
        return 1.0
    contingency = Counter(zip(truth, pred, strict=True))
    sum_comb = sum(comb(v, 2) for v in contingency.values())
    a = sum(comb(v, 2) for v in Counter(truth).values())
    b = sum(comb(v, 2) for v in Counter(pred).values())
    expected = a * b / comb(n, 2)
    max_index = (a + b) / 2
    if max_index == expected:  # both partitions trivial (all-singletons or one block)
        return 1.0 if sum_comb == a == b else 0.0
    return (sum_comb - expected) / (max_index - expected)


def purity(truth: Sequence[Hashable], pred: Sequence[Hashable]) -> float:
    """Fraction of items whose cluster's majority label equals their own label."""
    if not truth:
        return 1.0
    by_cluster: dict[Hashable, Counter] = {}
    for t, p in zip(truth, pred, strict=True):
        by_cluster.setdefault(p, Counter())[t] += 1
    return sum(c.most_common(1)[0][1] for c in by_cluster.values()) / len(truth)


def fix_usefulness(
    fix_text: str,
    expected_files: Sequence[str],
    expected_keywords: Sequence[str],
) -> float:
    """Rubric score in [0, 1]: half for naming a file to change, half for the key change.

    Both lists are any-of matches, case-insensitive, against the root cause + fix text.
    """
    text = fix_text.lower()
    file_hit = any(f.lower() in text for f in expected_files) if expected_files else True
    kw_hit = any(k.lower() in text for k in expected_keywords) if expected_keywords else True
    return 0.5 * file_hit + 0.5 * kw_hit
