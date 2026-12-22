from ci_failure_agent.models import Category, Cluster, Failure, Verdict


def test_category_parse_aliases_and_unknown():
    assert Category.parse("code bug") is Category.CODE_BUG
    assert Category.parse("Flaky") is Category.FLAKY
    assert Category.parse("env") is Category.ENVIRONMENT
    assert Category.parse("deps") is Category.DEPENDENCY
    assert Category.parse("test-bug") is Category.TEST_BUG
    assert Category.parse("nonsense") is Category.UNKNOWN
    assert Category.parse(None) is Category.UNKNOWN


def test_failure_roundtrip():
    f = Failure(test_id="t::a", error_type="AssertionError", file="a.py", line=3)
    assert Failure.from_dict(f.to_dict()) == f


def test_cluster_properties():
    f1, f2 = Failure("a"), Failure("b")
    c = Cluster(id=1, signature="sig", failures=[f1, f2])
    assert c.size == 2
    assert c.representative is f1
    assert c.to_dict()["size"] == 2


def test_verdict_from_dict_clamps_and_defaults():
    v = Verdict.from_dict({"category": "flaky", "confidence": 7, "root_cause": " x "})
    assert v.confidence == 1.0
    assert v.category is Category.FLAKY
    assert v.root_cause == "x"
    v2 = Verdict.from_dict({"confidence": "bad"})
    assert v2.confidence == 0.0 and v2.root_cause == "Unknown"
    assert v2.to_dict()["category"] == "unknown"
