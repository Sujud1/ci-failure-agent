import pytest

from ci_failure_agent.evaluation import (
    adjusted_rand_index,
    fix_usefulness,
    pairwise_scores,
    purity,
)


def test_pairwise_perfect_and_merged():
    assert pairwise_scores("aabb", [1, 1, 2, 2]) == {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    s = pairwise_scores("aabb", [1, 1, 1, 1])
    assert s["recall"] == 1.0 and s["precision"] == pytest.approx(2 / 6)
    s = pairwise_scores("aa", [1, 2])
    assert s["recall"] == 0.0 and s["f1"] == 0.0
    assert pairwise_scores("ab", [1, 2])["f1"] == 1.0
    with pytest.raises(ValueError):
        pairwise_scores("a", [1, 2])


def test_ari():
    assert adjusted_rand_index("aabb", [5, 5, 7, 7]) == pytest.approx(1.0)
    assert adjusted_rand_index("aaaa", [1, 1, 1, 1]) == 1.0
    assert adjusted_rand_index("abcd", [1, 2, 3, 4]) == 1.0
    assert adjusted_rand_index("aaaa", [1, 2, 3, 4]) == 0.0
    assert adjusted_rand_index("a", [1]) == 1.0
    assert adjusted_rand_index("aabbcc", [1, 2, 1, 2, 1, 2]) < 0.1
    with pytest.raises(ValueError):
        adjusted_rand_index("a", [])


def test_purity():
    assert purity("aab", [1, 1, 1]) == pytest.approx(2 / 3)
    assert purity("", []) == 1.0


def test_fix_usefulness():
    assert fix_usefulness("Edit pricing.py: multiply by qty", ["pricing.py"], ["qty"]) == 1.0
    assert fix_usefulness("Edit pricing.py", ["pricing.py"], ["qty"]) == 0.5
    assert fix_usefulness("nothing", ["pricing.py"], ["qty"]) == 0.0
    assert fix_usefulness("x", [], []) == 1.0
