from pathlib import Path

from ci_failure_agent.clustering import (
    cluster_failures,
    fingerprint,
    normalize_text,
    summary_line,
)
from ci_failure_agent.models import Failure
from ci_failure_agent.parsers import parse_junit, parse_log

FIX = Path(__file__).parent / "fixtures"


def test_normalize_removes_volatile_parts():
    a = normalize_text(
        "Timeout after 30.5s at 2026-12-20T10:00:00Z connecting to 10.0.0.5:5432 "
        "obj 0x7f3a2b1c id 123e4567-e89b-12d3-a456-426614174000 in /home/runner/work/x/src/db.py"
    )
    assert a == (
        "Timeout after <n>s at <ts> connecting to <ip> obj <hex> id <uuid> in db.py"
    )
    assert normalize_text(r"C:\work\proj\app\calc.py:7") == "calc.py:<n>"
    assert normalize_text("src/shop/db.py line 12") == "db.py line <n>"
    assert normalize_text("commit deadbeefcafe1234") == "commit <hash>"
    assert normalize_text("") == ""


def test_identifiers_with_digits_survive():
    assert normalize_text("utf8 py312 v2") == "utf8 py312 v2"


def test_shop_report_three_root_causes():
    fs = parse_junit(FIX / "shop_report.xml")
    clusters = cluster_failures(fs)
    assert summary_line(len(fs), clusters) == "12 failures -> 3 root causes"
    assert [c.size for c in clusters] == [5, 4, 3]
    assert [c.id for c in clusters] == [1, 2, 3]
    assert {f.error_type for f in clusters[0].failures} == {"AssertionError"}
    assert "DATABASE_URL" in clusters[1].signature
    assert "parse_sku" in clusters[2].signature


def test_log_and_xml_cluster_the_same():
    a = cluster_failures(parse_junit(FIX / "shop_report.xml"))
    b = cluster_failures(parse_log(FIX / "shop_gha.log"))
    as_sets = lambda cs: sorted(sorted(f.test_id for f in c.failures) for c in cs)  # noqa: E731
    assert as_sets(a) == as_sets(b)


def test_different_functions_do_not_merge():
    fs = parse_junit(FIX / "windows_report.xml")
    clusters = cluster_failures(fs)
    assert len(clusters) == 4
    big = clusters[0]
    assert {f.test_id for f in big.failures} == {
        "tests/test_calc.py::test_divide_zero",
        "tests/test_calc.py::TestThing::test_method",
    }


def test_threshold_extremes():
    fs = parse_junit(FIX / "shop_report.xml")
    assert len(cluster_failures(fs, threshold=0.0)) == 1
    assert len(cluster_failures(fs, threshold=1.01)) == len({fingerprint(f) for f in fs})


def test_fingerprint_ignores_numbers_and_paths():
    a = Failure("t1", "TimeoutError", "timed out after 5.01s", "src/net.py:10: TimeoutError")
    b = Failure("t2", "TimeoutError", "timed out after 7.3s", "/abs/src/net.py:11: TimeoutError")
    assert fingerprint(a) == fingerprint(b)
    assert len(cluster_failures([a, b])) == 1


def test_empty_and_summary_plurals():
    assert cluster_failures([]) == []
    one = cluster_failures([Failure("x", "E", "m")])
    assert summary_line(1, one) == "1 failure -> 1 root cause"


def test_long_signature_truncated():
    f = Failure("x", "ValueError", "word " * 100)
    (c,) = cluster_failures([f])
    assert c.signature.endswith("...") and len(c.signature) <= 140
