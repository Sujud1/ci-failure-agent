import os

BASE_URL = "https://api.example-weather.test/v1/forecast"


def api_key() -> str:
    """API key for the weather service; provided by the CI/deploy environment."""
    return os.environ["WEATHER_API_KEY"]
