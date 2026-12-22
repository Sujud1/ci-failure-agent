from fakelib import http

from . import config


def fetch_forecast(city: str, key: str) -> dict:
    url = f"{config.BASE_URL}/{city.lower().replace(' ', '-')}"
    return http.fetch_json(url, timeout=5, headers={"X-Api-Key": key})


class WeatherClient:
    def __init__(self, key: str | None = None):
        self.key = key or config.api_key()

    def headers(self) -> dict:
        return {"X-Api-Key": self.key}

    def forecast(self, city: str) -> dict:
        return fetch_forecast(city, self.key)
