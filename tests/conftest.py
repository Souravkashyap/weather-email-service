"""Small hand-made payloads in the shape of the real APIs, plus a fake HTTP session."""

import pytest

from weather_app.config import load_settings

# 2026-01-05 00:00 UTC. India is UTC+5:30, so local time is 05:30 on the same day.
T0 = 1767571200


def owm_current():
    return {
        "dt": T0, "timezone": 19800, "name": "Bengaluru",
        "weather": [{"description": "scattered clouds"}],
        "main": {"temp": 24.5, "feels_like": 25.1, "humidity": 60},
        "wind": {"speed": 3.2},                      # no gust: OpenWeather often omits it
        "clouds": {"all": 40},
        "rain": {"1h": 0.4},
    }


def owm_forecast():
    def item(i, **extra):
        base = {
            "dt": T0 + 3 * 3600 * i,
            "main": {"temp": 20 + i, "feels_like": 19 + i, "humidity": 70},
            "weather": [{"description": "light rain"}],
            "wind": {"speed": 4.0, "gust": 9.0},
            "clouds": {"all": 90},
            "pop": 0.35,
        }
        base.update(extra)
        return base
    return {
        "city": {"name": "Bengaluru", "timezone": 19800},
        "list": [
            item(1, rain={"3h": 1.5}),
            item(2, rain={"3h": 2.0}, snow={"3h": 0.5}),   # rain + snow add up
            item(3),                                       # no "rain" key = no rain
            item(4, pop=1, wind={"speed": 5.0}),           # no gust
        ],
    }


def open_meteo(hours=48, start=T0 - 19800):
    """Hourly data starting at local midnight (18:30 UTC the day before, for IST).
    precipitation is 1.0 mm in every hour, gusts rise by 1 m/s per hour."""
    times = [start + 3600 * i for i in range(hours)]
    return {
        "utc_offset_seconds": 19800, "timezone": "Asia/Kolkata",
        "current": {
            "time": T0 + 3600 * 3 + 900,  # 08:45 local
            "temperature_2m": 22.0, "apparent_temperature": 23.0, "relative_humidity_2m": 55,
            "precipitation": 0.0, "wind_speed_10m": 2.5, "wind_gusts_10m": 6.0,
            "cloud_cover": 10, "weather_code": 1,
        },
        "hourly": {
            "time": times,
            "temperature_2m": [15.0 + i for i in range(hours)],
            "apparent_temperature": [14.0 + i for i in range(hours)],
            "relative_humidity_2m": [50] * hours,
            "precipitation": [1.0] * hours,
            "precipitation_probability": [i % 100 for i in range(hours)],
            "wind_speed_10m": [3.0] * hours,
            "wind_gusts_10m": [float(i) for i in range(hours)],
            "cloud_cover": [20] * hours,
            "weather_code": [61] * hours,
        },
    }


class FakeResponse:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body if body is not None else {}

    def json(self):
        return self._body


class FakeSession:
    """Plays back scripted responses (or exceptions) and records every call."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def settings(tmp_path):
    return load_settings({"DAILY_TO": "demo@example.com", "STATE_DIR": str(tmp_path), "SEND_TIME": "07:00", "TIMEZONE": "Asia/Kolkata"})
