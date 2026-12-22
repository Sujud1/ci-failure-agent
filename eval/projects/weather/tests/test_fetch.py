import pytest

from weather.client import fetch_forecast


def test_fetch_known_city():
    assert fetch_forecast("Tel Aviv", key="k")["temp_c"] == 24.0


def test_fetch_other_city():
    assert fetch_forecast("Oslo", key="k")["humidity"] == 80


def test_fetch_unknown_city():
    with pytest.raises(LookupError):
        fetch_forecast("Atlantis", key="k")
