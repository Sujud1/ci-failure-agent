import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("coverage_badge", ROOT / "scripts/coverage_badge.py")
cb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cb)


def test_badge_from_xml(tmp_path):
    x = tmp_path / "coverage.xml"
    x.write_text('<?xml version="1.0" ?><coverage line-rate="0.934"></coverage>')
    assert cb.badge(str(x)) == {
        "schemaVersion": 1,
        "label": "coverage",
        "message": "93%",
        "color": "brightgreen",
    }
    assert [cb.color(p) for p in (85, 75, 65, 10)] == ["green", "yellowgreen", "yellow", "red"]
