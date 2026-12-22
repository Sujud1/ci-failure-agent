import subprocess
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"

FILES_V1 = {
    "src/shop/__init__.py": "",
    "src/shop/pricing.py": (
        "def apply_discount(price, percent):\n"
        '    """Return price after a percentage discount."""\n'
        "    return round(price * (1 - percent / 100), 2)\n"
    ),
    "src/shop/db.py": (
        "import os\n\n\n"
        "def connect():\n"
        '    """Connect to the database configured by DATABASE_URL."""\n'
        "    # read config\n"
        "    # (kept simple for the sample)\n"
        "    # ...\n"
        "    # ...\n"
        "    # ...\n"
        "    # ...\n"
        '    url = os.environ["DATABASE_URL"]\n'
        "    return url\n"
    ),
    "src/shop/catalog.py": "def parse_sku(s):\n    return s.upper()\n",
    "tests/test_pricing.py": (
        "from shop.pricing import apply_discount\n\n\n"
        "def test_ten_percent():\n"
        "    assert apply_discount(100, 10) == 90.0\n\n\n"
        "class TestEdge:\n"
        "    @staticmethod\n"
        "    def test_zero():\n"
        "        assert apply_discount(50, 0) == 50.0\n"
    ),
}


def _git(root, *args):
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "PATH": __import__("os").environ.get("PATH", ""),
            "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", ""),
        },
    )


@pytest.fixture
def sample_repo(tmp_path):
    root = tmp_path / "shop"
    for rel, text in FILES_V1.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial")
    # inject the bug in a second commit
    (root / "src/shop/pricing.py").write_text(
        FILES_V1["src/shop/pricing.py"].replace("1 - percent", "1 + percent"), encoding="utf-8"
    )
    _git(root, "commit", "-q", "-am", "tweak pricing")
    return root
