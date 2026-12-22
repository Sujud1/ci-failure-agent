"""Write a shields.io endpoint JSON badge from a coverage.xml (Cobertura) report.

python scripts/coverage_badge.py coverage.xml coverage.json
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET


def color(pct: float) -> str:
    if pct >= 90:
        return "brightgreen"
    if pct >= 80:
        return "green"
    if pct >= 70:
        return "yellowgreen"
    if pct >= 60:
        return "yellow"
    return "red"


def badge(coverage_xml: str) -> dict:
    rate = float(ET.parse(coverage_xml).getroot().get("line-rate", 0))
    pct = round(rate * 100)
    return {"schemaVersion": 1, "label": "coverage", "message": f"{pct}%", "color": color(pct)}


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(badge(src), fh)
    print(open(dst, encoding="utf-8").read())
