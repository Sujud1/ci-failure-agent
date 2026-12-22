from datetime import datetime

import pytest

from tasks.schedule import next_run, runs_between

T0 = datetime(2026, 1, 1, 12, 0)


def test_next_run_quarter_hour():
    assert next_run(T0, 15) == datetime(2026, 1, 1, 12, 15)


def test_next_run_crosses_day():
    assert next_run(datetime(2026, 1, 1, 23, 50), 20) == datetime(2026, 1, 2, 0, 10)


def test_next_run_rejects_zero():
    with pytest.raises(ValueError):
        next_run(T0, 0)


def test_runs_between_hour():
    assert runs_between(T0, datetime(2026, 1, 1, 13, 0), 15) == 4


def test_runs_between_none():
    assert runs_between(T0, datetime(2026, 1, 1, 12, 10), 15) == 0
