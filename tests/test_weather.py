from datetime import timedelta

import pytest
import requests

from tests.conftest import FakeResponse, FakeSession, T0, open_meteo, owm_current, owm_forecast
from weather_app import weather
from weather_app.config import ConfigError
from weather_app.weather import WeatherError, get_weather

KEY = "SECRETKEY123"


def no_sleep(_):
    pass


# ---- OpenWeather -----------------------------------------------------------

def test_openweather_normalisation():
    session = FakeSession(FakeResponse(200, owm_current()), FakeResponse(200, owm_forecast()))
    r = get_weather(12.97, 77.59, api_key=KEY, session=session)

    assert r.provider == "OpenWeather" and r.location_name == "Bengaluru"
    assert r.utc_offset_seconds == 19800
    assert r.current.time.utcoffset() == timedelta(hours=5, minutes=30)
    assert r.current.time.hour == 5 and r.current.time.minute == 30  # local, not UTC
    assert r.current.gust_ms is None and r.current.precip_mm == 0.4

    first, second, third, fourth = r.forecast
    assert first.precip_mm == 1.5
    assert second.precip_mm == 2.5            # rain.3h + snow.3h
    assert third.precip_mm == 0.0             # missing block = none
    assert first.precip_prob_pct == 35.0 and fourth.precip_prob_pct == 100.0   # pop 0..1 -> %
    assert fourth.gust_ms is None
    # metric units are requested, and the key is sent as appid
    assert all(p["units"] == "metric" and p["appid"] == KEY for _, p in session.calls)


def test_get_weather_uses_openweather_only_when_key_is_set(monkeypatch):
    monkeypatch.delenv("OPENWEATHER_API_KEY", raising=False)
    s1 = FakeSession(FakeResponse(200, open_meteo()))
    get_weather(12.97, 77.59, session=s1)
    assert s1.calls[0][0] == weather.OPEN_METEO_URL

    monkeypatch.setenv("OPENWEATHER_API_KEY", KEY)
    s2 = FakeSession(FakeResponse(200, owm_current()), FakeResponse(200, owm_forecast()))
    get_weather(12.97, 77.59, session=s2)
    assert s2.calls[0][0].startswith(weather.OWM_URL)


# ---- Open-Meteo ------------------------------------------------------------

def test_open_meteo_requests_ms_and_local_time():
    session = FakeSession(FakeResponse(200, open_meteo()))
    get_weather(12.97, 77.59, provider="open-meteo", session=session)
    params = session.calls[0][1]
    assert params["wind_speed_unit"] == "ms" and params["timezone"] == "auto"


def test_open_meteo_three_hour_windows_sum_precipitation():
    r = get_weather(12.97, 77.59, provider="open-meteo", session=FakeSession(FakeResponse(200, open_meteo())))
    assert r.provider == "Open-Meteo"
    # current time is 08:45 local; windows end on local hours 09, 12, 15 ...
    assert [p.time.hour for p in r.forecast[:3]] == [9, 12, 15]
    assert all(p.time > r.current.time for p in r.forecast)
    first = r.forecast[0]
    assert first.precip_mm == 3.0          # three hours of 1.0 mm, summed (not one sample)
    assert first.temp_c == 15.0 + 9        # value AT the window end (index 9)
    assert first.gust_ms == 9.0            # max over hours 7, 8, 9
    assert first.precip_prob_pct == 9.0    # max over the window
    assert first.description == "Light rain"


def test_open_meteo_skips_window_with_missing_hour():
    data = open_meteo()
    for key, values in data["hourly"].items():
        if key != "time":
            del values[10]                 # drop hour 10 from every series...
    del data["hourly"]["time"][10]         # ...so the 12:00 window has a hole and must be skipped
    hours = [p.time.hour for p in get_weather(1, 1, provider="open-meteo", session=FakeSession(FakeResponse(200, data))).forecast]
    assert 12 not in hours[:2] and hours[0] == 9


def test_missing_precipitation_values_stay_none():
    data = open_meteo()
    data["hourly"]["precipitation"] = [None] * 48
    r = get_weather(1, 1, provider="open-meteo", session=FakeSession(FakeResponse(200, data)))
    assert r.forecast[0].precip_mm is None


def test_daily_summaries_group_by_local_day():
    r = get_weather(1, 1, provider="open-meteo", session=FakeSession(FakeResponse(200, open_meteo())))
    today, tomorrow = r.daily[0], r.daily[1]
    assert today.date.isoformat() == "2026-01-05"
    assert today.n_points == 6             # windows ending 09, 12, 15, 18, 21 and 00:00 (= 21:00-24:00 of today)
    assert today.precip_mm == 18.0         # 6 windows x 3 mm
    assert tomorrow.date.isoformat() == "2026-01-06" and tomorrow.n_points == 7  # 03..21 plus 00:00; the fixture ends at 23:00 so the last 00:00 is missing


# ---- retries and errors ----------------------------------------------------

def test_retries_5xx_then_succeeds_with_backoff():
    sleeps = []
    session = FakeSession(FakeResponse(503), FakeResponse(500), FakeResponse(200, open_meteo()))
    get_weather(1, 1, provider="open-meteo", session=session, sleep=sleeps.append)
    assert len(session.calls) == 3 and sleeps == [1.0, 2.0]


def test_retries_429_and_network_errors_then_gives_up():
    session = FakeSession(FakeResponse(429), requests.ConnectionError("boom"), requests.Timeout("slow"))
    with pytest.raises(WeatherError, match="after 3 attempts"):
        get_weather(1, 1, provider="open-meteo", session=session, sleep=no_sleep)
    assert len(session.calls) == 3


@pytest.mark.parametrize("status", [400, 401, 404])
def test_client_errors_are_not_retried(status):
    session = FakeSession(FakeResponse(status, {"message": "nope"}))
    with pytest.raises(WeatherError):
        get_weather(1, 1, api_key=KEY, session=session, sleep=no_sleep)
    assert len(session.calls) == 1


def test_401_message_is_clear_and_does_not_leak_the_key():
    session = FakeSession(FakeResponse(401, {"cod": 401, "message": "Invalid API key. Please see the OpenWeather FAQ."}))
    with pytest.raises(WeatherError) as err:
        get_weather(1, 1, api_key=KEY, session=session)
    assert "401" in str(err.value) and "activate" in str(err.value)
    assert KEY not in str(err.value)


def test_network_error_message_does_not_leak_the_key():
    exc = requests.ConnectionError(f"HTTPSConnectionPool: /data/2.5/weather?appid={KEY}")
    session = FakeSession(exc, exc, exc)
    with pytest.raises(WeatherError) as err:
        get_weather(1, 1, api_key=KEY, session=session, sleep=no_sleep)
    assert KEY not in str(err.value) and err.value.__cause__ is None and err.value.__context__ is None


def test_bad_coordinates_fail_before_any_request():
    session = FakeSession()
    for lat, lon in [(91, 0), (0, 181), (float("nan"), 0)]:
        with pytest.raises(ConfigError):
            get_weather(lat, lon, session=session)
    assert session.calls == []
