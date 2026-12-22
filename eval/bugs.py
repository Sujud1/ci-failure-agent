"""Labeled bug injections for the benchmark.

Each bug is a set of text edits (path, old, new) applied to a sample project and
committed with a neutral message, plus optional environment changes. Ground truth
(category + what a useful fix mentions) lives next to the injection.
"""

from __future__ import annotations

from dataclasses import dataclass, field

FAKELIB_V2 = '''"""Tiny fake HTTP client: returns canned JSON instead of hitting the network."""

_CANNED = {
    "tel-aviv": {"temp_c": 24.0, "humidity": 60, "wind_kmh": 12.0},
    "oslo": {"temp_c": -3.0, "humidity": 80, "wind_kmh": 20.0},
}


def fetch_json(url, *, timeout_s=10, headers=None):
    """2.0: `timeout` was renamed to `timeout_s` and is keyword-only."""
    city = url.rstrip("/").rsplit("/", 1)[-1]
    if city not in _CANNED:
        raise LookupError(f"404 for {url}")
    return dict(_CANNED[city])
'''


@dataclass(frozen=True)
class Bug:
    id: str
    project: str
    category: str
    description: str
    edits: tuple[tuple[str, str, str], ...] = ()
    unset_env: tuple[str, ...] = ()
    fix_files: tuple[str, ...] = ()
    fix_keywords: tuple[str, ...] = ()


BUGS: dict[str, Bug] = {
    b.id: b
    for b in [
        Bug(
            "inv_wrong_logic",
            "inventory",
            "code_bug",
            "subtotal() forgets to multiply by quantity",
            edits=(
                (
                    "src/inventory/pricing.py",
                    "sum(i.price * i.qty for i in items)",
                    "sum(i.price for i in items)",
                ),
            ),
            fix_files=("pricing.py",),
            fix_keywords=("qty", "quantity"),
        ),
        Bug(
            "inv_broken_import",
            "inventory",
            "code_bug",
            "format_sku renamed to normalize_sku but importers not updated",
            edits=(
                ("src/inventory/stock.py", "def format_sku(", "def normalize_sku("),
                ("src/inventory/stock.py", "key = format_sku(sku)", "key = normalize_sku(sku)"),
            ),
            fix_files=("report.py", "stock.py", "test_labels.py"),
            fix_keywords=("normalize_sku",),
        ),
        Bug(
            "wx_missing_env",
            "weather",
            "environment",
            "WEATHER_API_KEY no longer provided to the CI job",
            unset_env=("WEATHER_API_KEY",),
            fix_files=("config.py", "workflow", ".yml", "ci", "environment", "secret"),
            fix_keywords=("WEATHER_API_KEY",),
        ),
        Bug(
            "wx_dependency",
            "weather",
            "dependency",
            "fakelib bumped 1.4.2 -> 2.0.0, which renamed fetch_json(timeout=) to timeout_s",
            edits=(
                ("requirements.txt", "fakelib==1.4.2", "fakelib==2.0.0"),
                ("vendor/site-packages/fakelib/__init__.py", '"1.4.2"', '"2.0.0"'),
                ("vendor/site-packages/fakelib/http.py", None, FAKELIB_V2),
            ),
            fix_files=("client.py", "requirements.txt"),
            fix_keywords=("timeout_s", "1.4.2", "pin", "<2"),
        ),
        Bug(
            "wx_units_logic",
            "weather",
            "code_bug",
            "c_to_f uses 5/9 instead of 9/5",
            edits=(("src/weather/units.py", "celsius * 9 / 5 + 32", "celsius * 5 / 9 + 32"),),
            fix_files=("units.py",),
            fix_keywords=("9 / 5", "9/5", "1.8"),
        ),
        Bug(
            "tasks_flaky",
            "tasks",
            "flaky",
            "worker tests synchronise with time.sleep instead of waiting on the job",
            edits=(
                (
                    "tests/test_worker.py",
                    "from tasks.worker import Worker",
                    "import time\n\nfrom tasks.worker import Worker",
                ),
                (
                    "tests/test_worker.py",
                    "job = w.submit(lambda: 6 * 7)\n    assert job.wait(timeout=5)",
                    "job = w.submit(lambda: 6 * 7)\n    time.sleep(0.05)",
                ),
                (
                    "tests/test_worker.py",
                    "job = w.submit(pow, 2, 10)\n    assert job.wait(timeout=5)",
                    "job = w.submit(pow, 2, 10)\n    time.sleep(0.05)",
                ),
                (
                    "tests/test_worker.py",
                    "assert all(j.wait(timeout=5) for j in jobs)",
                    "time.sleep(0.1)",
                ),
            ),
            fix_files=("test_worker.py",),
            fix_keywords=("wait(", ".wait", "event", "join", "poll"),
        ),
        Bug(
            "tasks_test_bug",
            "tasks",
            "test_bug",
            "test expectations edited to wrong values",
            edits=(
                (
                    "tests/test_schedule.py",
                    "datetime(2026, 1, 2, 0, 10)",
                    "datetime(2026, 1, 2, 0, 20)",
                ),
                ("tests/test_schedule.py", "15) == 4", "15) == 5"),
            ),
            fix_files=("test_schedule.py",),
            fix_keywords=(
                "expectation",
                "expected value",
                "update the test",
                "fix the test",
                "== 4",
                "0, 10",
            ),
        ),
    ]
}


@dataclass(frozen=True)
class Scenario:
    id: str
    project: str
    bugs: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)


BASE_ENV = {"WEATHER_API_KEY": "test-key"}

SCENARIOS = [
    Scenario("inventory-logic", "inventory", ("inv_wrong_logic",)),
    Scenario("inventory-import", "inventory", ("inv_broken_import",)),
    Scenario("inventory-logic+import", "inventory", ("inv_wrong_logic", "inv_broken_import")),
    Scenario("weather-env", "weather", ("wx_missing_env",)),
    Scenario("weather-dependency", "weather", ("wx_dependency",)),
    Scenario("weather-units", "weather", ("wx_units_logic",)),
    Scenario(
        "weather-env+dep+units", "weather", ("wx_missing_env", "wx_dependency", "wx_units_logic")
    ),
    Scenario("tasks-flaky", "tasks", ("tasks_flaky",)),
    Scenario("tasks-test-bug", "tasks", ("tasks_test_bug",)),
    Scenario("tasks-flaky+test-bug", "tasks", ("tasks_flaky", "tasks_test_bug")),
]
