from weather.client import WeatherClient


def test_client_reads_key_from_env():
    assert WeatherClient().key


def test_client_headers():
    assert "X-Api-Key" in WeatherClient().headers()


def test_client_explicit_key():
    assert WeatherClient(key="abc").headers() == {"X-Api-Key": "abc"}


def test_client_forecast_default_key():
    assert WeatherClient().forecast("oslo")["temp_c"] == -3.0
