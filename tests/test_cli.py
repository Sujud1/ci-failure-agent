import json
from pathlib import Path

import pytest

from ci_failure_agent.cli import main

FIX = Path(__file__).parent / "fixtures"
XML = str(FIX / "shop_report.xml")


def test_help_and_version(capsys):
    assert main([]) == 0
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "cfa" in capsys.readouterr().out


def test_parse_text_and_json(capsys):
    assert main(["parse", XML]) == 0
    assert "tests/test_pricing.py::test_ten_percent" in capsys.readouterr().out
    assert main(["parse", XML, "--format", "json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 12


def test_cluster_formats(capsys, tmp_path):
    assert main(["cluster", XML]) == 0
    assert "12 failures -> 3 root causes" in capsys.readouterr().out
    assert main(["cluster", XML, "--format", "json"]) == 0
    assert [c["size"] for c in json.loads(capsys.readouterr().out)] == [5, 4, 3]
    out = tmp_path / "r.md"
    assert main(["cluster", XML, "--format", "markdown", "-o", str(out)]) == 0
    assert "## CI failure analysis" in out.read_text(encoding="utf-8")


def test_missing_file(capsys):
    assert main(["cluster", "nope.xml"]) == 2
    assert "error" in capsys.readouterr().err
