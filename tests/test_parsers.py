from pathlib import Path

import pytest

from ci_failure_agent.parsers import (
    ParseError,
    detect_format,
    parse_file,
    parse_junit,
    parse_log,
    parse_log_string,
    parse_paths,
    parse_text,
)
from ci_failure_agent.parsers.traceback import extract_error, failing_location, is_library_path

FIX = Path(__file__).parent / "fixtures"


def by_id(failures):
    return {f.test_id: f for f in failures}


def test_junit_shop_report_extracts_all_failures():
    fs = parse_junit(FIX / "shop_report.xml")
    assert len(fs) == 12  # skipped + passing cases ignored
    d = by_id(fs)
    f = d["tests/test_pricing.py::test_ten_percent"]
    assert f.error_type == "AssertionError"
    assert f.message.startswith("assert 110.0 == 90.0")
    assert (f.file, f.line) == ("tests/test_pricing.py", 8)
    assert f.kind == "failure"

    imp = d["tests/test_catalog.py"]
    assert imp.kind == "collection_error"
    assert imp.error_type == "ImportError"
    assert "parse_sku" in imp.message
    assert (imp.file, imp.line) == ("tests/test_catalog.py", 3)  # importlib frame skipped

    env = d["tests/test_orders.py::test_save_order"]
    assert env.error_type == "KeyError"
    assert env.message == "'DATABASE_URL'"
    assert (env.file, env.line) == ("src/shop/db.py", 12)
    assert env.kind == "error"


def test_junit_windows_report_real_pytest_output():
    d = by_id(parse_junit(FIX / "windows_report.xml"))
    assert set(d) == {
        "tests/test_broken_import.py",
        "tests/test_calc.py::test_add",
        "tests/test_calc.py::test_divide_zero",
        "tests/test_calc.py::TestThing::test_method",
        "tests/test_calc.py::test_uses_fixture",
    }
    assert d["tests/test_broken_import.py"].error_type == "ModuleNotFoundError"
    div = d["tests/test_calc.py::test_divide_zero"]
    assert div.error_type == "ValueError"
    assert (div.file, div.line) == ("app/calc.py", 7)
    fx = d["tests/test_calc.py::test_uses_fixture"]
    assert fx.error_type == "RuntimeError" and "db not reachable" in fx.message


def test_junit_invalid_xml():
    with pytest.raises(ParseError):
        parse_text("<?xml version='1.0'?><testsuite><broken", "x.xml")


def test_junit_file_attr_and_type_attr():
    xml = (
        '<testsuite><testcase classname="pkg.test_a" name="t" file="pkg/test_a.py" line="4">'
        '<failure type="TimeoutError" message="took too long"></failure></testcase></testsuite>'
    )
    (f,) = parse_text(xml)
    assert f.test_id == "pkg/test_a.py::t"
    assert f.error_type == "TimeoutError" and f.message == "took too long"
    assert (f.file, f.line) == ("pkg/test_a.py", 5)


def test_gha_log_matches_junit():
    log = by_id(parse_log(FIX / "shop_gha.log"))
    xml = by_id(parse_junit(FIX / "shop_report.xml"))
    assert set(log) == set(xml)
    for tid, f in log.items():
        assert f.error_type == xml[tid].error_type, tid
        assert (f.file, f.line) == (xml[tid].file, xml[tid].line), tid
        assert f.kind == xml[tid].kind
    # summary message was not truncated away: we used the full E-line
    assert log["tests/test_orders.py::test_load_order"].message == "'DATABASE_URL'"
    assert "\x1b" not in log["tests/test_pricing.py::test_quarter"].stack_trace


def test_windows_console_log():
    d = by_id(parse_log(FIX / "windows_console.log"))
    assert len(d) == 5
    m = d["tests/test_calc.py::TestThing::test_method"]
    # summary line is truncated ("cannot divide...") but the trace has the full message
    assert m.message == "cannot divide 10 by zero"
    assert d["tests/test_calc.py::test_uses_fixture"].kind == "error"


def test_log_without_summary_uses_sections():
    text = "\n".join(
        [
            "=================== FAILURES ===================",
            "____________ TestA.test_b ____________",
            "    def test_b(self):",
            ">       assert 1 == 2",
            "E       assert 1 == 2",
            "",
            "tests/test_a.py:5: AssertionError",
            "____________ ERROR at setup of test_c ____________",
            "E       OSError: disk full",
            "tests/test_a.py:9: OSError",
            "=================== 1 failed in 0.1s ===================",
        ]
    )
    d = by_id(parse_log_string(text))
    assert d["TestA::test_b"].error_type == "AssertionError"
    assert d["test_c"].kind == "error" and d["test_c"].error_type == "OSError"


def test_script_traceback_fallback():
    (f,) = parse_log(FIX / "script_traceback.log")
    assert f.test_id == "step: python scripts/migrate.py"
    assert f.error_type == "KeyError"
    assert f.file == "/home/runner/work/shop/shop/scripts/migrate.py" and f.line == 22


def test_annotation_fallback_ignores_exit_code_noise():
    (f,) = parse_log(FIX / "annotations_only.log")
    assert f.test_id == "step: npm ci"
    assert "ERESOLVE" in f.message and f.error_type == "CIError"


def test_detect_and_parse_paths_dedupes(tmp_path):
    assert detect_format("<?xml ...") == "junit"
    assert detect_format("\ufeff<testsuites>") == "junit"
    assert detect_format("hello") == "log"
    assert len(parse_file(FIX / "shop_gha.log")) == 12
    d = tmp_path / "reports"
    d.mkdir()
    (d / "a.xml").write_text((FIX / "shop_report.xml").read_text())
    (d / "b.log").write_text((FIX / "shop_gha.log").read_text())
    (d / "ignore.json").write_text("{}")
    assert len(parse_paths([d])) == 12
    with pytest.raises(FileNotFoundError):
        parse_paths([tmp_path / "nope.xml"])


def test_traceback_helpers():
    assert is_library_path("/usr/lib/python3.12/os.py")
    assert not is_library_path("src/app.py")
    assert failing_location("") == (None, None)
    assert failing_location("/usr/lib/python3.12/os.py:3: in x") == ("/usr/lib/python3.12/os.py", 3)
    assert extract_error("", "assert x") == ("AssertionError", "assert x")
    assert extract_error("", "requests.exceptions.ConnectionError: refused") == (
        "requests.exceptions.ConnectionError",
        "refused",
    )
    assert extract_error("", "") == ("UnknownError", "")
