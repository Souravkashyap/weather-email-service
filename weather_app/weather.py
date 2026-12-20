"""Fetch a forecast for a lat/lon and normalise it to one model.

Two providers, same output:
  * OpenWeather  -- /data/2.5/weather + /data/2.5/forecast (needs an API key)
  * Open-Meteo   -- /v1/forecast (no key)
OpenWeather is used when OPENWEATHER_API_KEY is set, otherwise Open-Meteo.

Units: Celsius, mm, m/s, percent. Times are timezone-aware, in the location's
local time.

The grain is a 3-hour *window*. For every ForecastPoint:
  * temperature, feels-like, humidity, wind speed, cloud cover and the weather
    description are the values AT `time`;
  * precip_mm is the total over the 3 hours ENDING at `time`;
  * precip_prob_pct and gust_ms are the highest value inside that window.
"""

from __future__ import annotations

import os
import time as _time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Callable, Optional, Sequence
from zoneinfo import ZoneInfo

import requests

from .config import validate_coordinates

OPENWEATHER = "openweather"
OPEN_METEO = "open-meteo"

OWM_URL = "https://api.openweathermap.org/data/2.5"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

TIMEOUT_S = (5, 15)  # (connect, read) seconds; never wait forever
MAX_ATTEMPTS = 3  # first try + 2 retries
BACKOFF_S = 1.0  # waits 1 s, then 2 s
MAX_POINTS = 40  # 5 days x 8 windows: what OpenWeather's free forecast gives


class WeatherError(RuntimeError):
    """The forecast could not be fetched. Messages never contain the API key."""


@dataclass(frozen=True)
class Conditions:
    """Current conditions."""

    time: datetime
    temp_c: float
    feels_like_c: Optional[float]
    humidity_pct: Optional[float]
    # OpenWeather: rain+snow of the last hour (absent = 0). Open-Meteo: its
    # `current.precipitation`. Windows differ slightly; do not compare them.
    precip_mm: Optional[float]
    wind_ms: Optional[float]
    gust_ms: Optional[float]  # often missing from OpenWeather
    cloud_pct: Optional[float]
    description: str


@dataclass(frozen=True)
class ForecastPoint:
    """One 3-hour window; see the module docstring for what each field means."""

    time: datetime  # END of the window, local time
    temp_c: Optional[float]
    feels_like_c: Optional[float]
    humidity_pct: Optional[float]
    precip_mm: Optional[float]
    precip_prob_pct: Optional[float]
    wind_ms: Optional[float]
    gust_ms: Optional[float]
    cloud_pct: Optional[float]
    description: str


@dataclass(frozen=True)
class DailySummary:
    """Built from the 3-hourly points, so min/max are of the sampled points.
    n_points < 8 means a partial day (today's remainder, or the last day)."""

    date: date
    temp_min_c: Optional[float]
    temp_max_c: Optional[float]
    precip_mm: float
    precip_prob_max_pct: Optional[float]
    wind_max_ms: Optional[float]
    gust_max_ms: Optional[float]
    n_points: int


@dataclass(frozen=True)
class WeatherReport:
    location_name: str
    latitude: float
    longitude: float
    utc_offset_seconds: int
    timezone_name: Optional[str]  # IANA name when the provider gives one
    provider: str  # "OpenWeather" or "Open-Meteo"
    generated_at: datetime  # UTC, when we fetched it
    current: Conditions
    forecast: list[ForecastPoint]
    daily: list[DailySummary]

    @property
    def tz(self) -> tzinfo:
        if self.timezone_name:
            return ZoneInfo(self.timezone_name)
        return timezone(timedelta(seconds=self.utc_offset_seconds))


# --------------------------------------------------------------------------
# HTTP with timeouts and limited retries
# --------------------------------------------------------------------------

def _get_json(url: str, params: dict, *, provider: str, session=None, sleep: Callable = _time.sleep) -> dict:
    """GET and parse JSON. Retries network errors, 429 and 5xx; nothing else.

    A 401/404/400 will give the same answer next time, so retrying only wastes
    quota. We never put the URL or the requests exception text in a message:
    the OpenWeather key travels in the query string and would leak.
    """
    session = session or requests
    last = "no response"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = session.get(url, params=params, timeout=TIMEOUT_S)
        except (requests.ConnectionError, requests.Timeout) as exc:
            last = f"network error ({type(exc).__name__})"
        else:
            if resp.status_code == 200:
                try:
                    return resp.json()
                except ValueError:
                    raise WeatherError(f"{provider} returned something that is not JSON") from None
            if resp.status_code == 429 or resp.status_code >= 500:
                last = f"HTTP {resp.status_code}"
            else:
                raise WeatherError(_client_error(provider, resp))
        if attempt < MAX_ATTEMPTS:
            sleep(BACKOFF_S * 2 ** (attempt - 1))
    raise WeatherError(f"{provider} unavailable after {MAX_ATTEMPTS} attempts: {last}")


def _client_error(provider: str, resp) -> str:
    if resp.status_code == 401:
        return (
            f"{provider} rejected the API key (HTTP 401). Check OPENWEATHER_API_KEY; "
            "keys on new accounts can take up to two hours to activate."
        )
    try:
        body = resp.json()
        detail = str(body.get("message") or body.get("reason") or "")[:200]
    except (ValueError, AttributeError):
        detail = ""
    return f"{provider} returned HTTP {resp.status_code}" + (f": {detail}" if detail else "")


# --------------------------------------------------------------------------
# OpenWeather
# --------------------------------------------------------------------------

def _owm_precip(entry: dict, window: str) -> float:
    # A missing "rain"/"snow" block means none fell, not "unknown".
    return float(entry.get("rain", {}).get(window, 0.0)) + float(entry.get("snow", {}).get(window, 0.0))


def _owm_description(entry: dict) -> str:
    weather = entry.get("weather") or [{}]
    return str(weather[0].get("description", "")).capitalize()


def _owm_to_report(lat: float, lon: float, current: dict, forecast: dict) -> WeatherReport:
    offset = int(current.get("timezone", forecast.get("city", {}).get("timezone", 0)))
    tz = timezone(timedelta(seconds=offset))

    cur = Conditions(
        time=datetime.fromtimestamp(current["dt"], tz),
        temp_c=current["main"]["temp"],
        feels_like_c=current["main"].get("feels_like"),
        humidity_pct=current["main"].get("humidity"),
        precip_mm=_owm_precip(current, "1h"),
        wind_ms=current.get("wind", {}).get("speed"),
        gust_ms=current.get("wind", {}).get("gust"),
        cloud_pct=current.get("clouds", {}).get("all"),
        description=_owm_description(current),
    )

    points = []
    for item in forecast["list"]:
        # The docs call rain.3h "rain volume for last 3 hours" and do not say
        # more, so we read it as the 3 hours ending at dt -- the same meaning we
        # give Open-Meteo points. This cannot be checked without a key.
        # `pop` is 0..1; wind.gust is optional.
        points.append(
            ForecastPoint(
                time=datetime.fromtimestamp(item["dt"], tz),
                temp_c=item["main"]["temp"],
                feels_like_c=item["main"].get("feels_like"),
                humidity_pct=item["main"].get("humidity"),
                precip_mm=_owm_precip(item, "3h"),
                precip_prob_pct=round(item["pop"] * 100, 1) if "pop" in item else None,
                wind_ms=item.get("wind", {}).get("speed"),
                gust_ms=item.get("wind", {}).get("gust"),
                cloud_pct=item.get("clouds", {}).get("all"),
                description=_owm_description(item),
            )
        )

    name = forecast.get("city", {}).get("name") or current.get("name") or _coords_label(lat, lon)
    return WeatherReport(
        location_name=name,
        latitude=lat,
        longitude=lon,
        utc_offset_seconds=offset,
        timezone_name=None,
        provider="OpenWeather",
        generated_at=datetime.now(timezone.utc),
        current=cur,
        forecast=points,
        daily=daily_summaries(points),
    )


def _fetch_openweather(lat, lon, api_key, session, sleep) -> WeatherReport:
    params = {"lat": lat, "lon": lon, "appid": api_key, "units": "metric"}
    current = _get_json(f"{OWM_URL}/weather", params, provider="OpenWeather", session=session, sleep=sleep)
    forecast = _get_json(f"{OWM_URL}/forecast", params, provider="OpenWeather", session=session, sleep=sleep)
    return _owm_to_report(lat, lon, current, forecast)


# --------------------------------------------------------------------------
# Open-Meteo
# --------------------------------------------------------------------------

# WMO weather codes, as listed in the Open-Meteo docs.
WMO = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle", 56: "Freezing drizzle", 57: "Dense freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Heavy freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Light showers", 81: "Showers", 82: "Violent showers", 85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Severe thunderstorm with hail",
}

_OM_VARS = "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,wind_speed_10m,wind_gusts_10m,cloud_cover,weather_code"
_OM_HOURLY = _OM_VARS + ",precipitation_probability"


def _present(values: Sequence[Optional[float]]) -> list[float]:
    return [v for v in values if v is not None]


def _sum(values):
    v = _present(values)
    return round(sum(v), 2) if v else None


def _max(values):
    v = _present(values)
    return max(v) if v else None


def _om_points(hourly: dict, tz: tzinfo) -> list[ForecastPoint]:
    """Turn Open-Meteo's hourly arrays into 3-hour windows.

    Open-Meteo's hourly `precipitation`, `precipitation_probability` and
    `wind_gusts_10m` describe the PRECEDING hour. So the window ending at hour
    t uses hours t-2, t-1 and t: precipitation is SUMMED (taking one hour's
    value would undercount by about two thirds), probability and gust take the
    MAX. Windows end on local hours 00, 03, 06 ... and need all three hours.
    """
    times = hourly["time"]
    col = lambda name: hourly.get(name) or [None] * len(times)  # noqa: E731
    points = []
    for i in range(2, len(times)):
        end = datetime.fromtimestamp(times[i], tz)
        if end.hour % 3 or end.minute or times[i] - times[i - 2] != 7200:
            continue
        window = slice(i - 2, i + 1)
        code = col("weather_code")[i]
        points.append(
            ForecastPoint(
                time=end,
                temp_c=col("temperature_2m")[i],
                feels_like_c=col("apparent_temperature")[i],
                humidity_pct=col("relative_humidity_2m")[i],
                precip_mm=_sum(col("precipitation")[window]),
                precip_prob_pct=_max(col("precipitation_probability")[window]),
                wind_ms=col("wind_speed_10m")[i],
                gust_ms=_max(col("wind_gusts_10m")[window]),
                cloud_pct=col("cloud_cover")[i],
                description=WMO.get(code, "") if code is not None else "",
            )
        )
    return points


def _om_to_report(lat: float, lon: float, data: dict) -> WeatherReport:
    offset = int(data["utc_offset_seconds"])
    tz_name = data.get("timezone")
    tz: tzinfo = ZoneInfo(tz_name) if tz_name else timezone(timedelta(seconds=offset))

    c = data["current"]
    now = datetime.fromtimestamp(c["time"], tz)
    cur = Conditions(
        time=now,
        temp_c=c["temperature_2m"],
        feels_like_c=c.get("apparent_temperature"),
        humidity_pct=c.get("relative_humidity_2m"),
        precip_mm=c.get("precipitation"),
        wind_ms=c.get("wind_speed_10m"),
        gust_ms=c.get("wind_gusts_10m"),
        cloud_pct=c.get("cloud_cover"),
        description=WMO.get(c.get("weather_code"), ""),
    )
    points = [p for p in _om_points(data["hourly"], tz) if p.time > now][:MAX_POINTS]
    return WeatherReport(
        location_name=_coords_label(lat, lon),  # Open-Meteo returns no place name
        latitude=lat,
        longitude=lon,
        utc_offset_seconds=offset,
        timezone_name=tz_name,
        provider="Open-Meteo",
        generated_at=datetime.now(timezone.utc),
        current=cur,
        forecast=points,
        daily=daily_summaries(points),
    )


def _fetch_open_meteo(lat, lon, session, sleep) -> WeatherReport:
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": _OM_VARS,
        "hourly": _OM_HOURLY,
        "wind_speed_unit": "ms",  # default is km/h
        "timezone": "auto",
        "timeformat": "unixtime",
        "forecast_days": 6,  # 5 days after now, plus the rest of today
    }
    data = _get_json(OPEN_METEO_URL, params, provider="Open-Meteo", session=session, sleep=sleep)
    return _om_to_report(lat, lon, data)


# --------------------------------------------------------------------------
# Shared
# --------------------------------------------------------------------------

def _coords_label(lat: float, lon: float) -> str:
    return f"{lat:.2f}, {lon:.2f}"


def daily_summaries(points: Sequence[ForecastPoint]) -> list[DailySummary]:
    """Group points by local day. A window belongs to the day it mostly covers,
    so the 00:00 point (21:00-24:00) counts towards the day before."""
    days: dict[date, list[ForecastPoint]] = {}
    for p in points:
        days.setdefault((p.time - timedelta(seconds=1)).date(), []).append(p)
    out = []
    for day, pts in days.items():
        temps = _present([p.temp_c for p in pts])
        out.append(
            DailySummary(
                date=day,
                temp_min_c=min(temps) if temps else None,
                temp_max_c=max(temps) if temps else None,
                precip_mm=_sum([p.precip_mm for p in pts]) or 0.0,
                precip_prob_max_pct=_max([p.precip_prob_pct for p in pts]),
                wind_max_ms=_max([p.wind_ms for p in pts]),
                gust_max_ms=_max([p.gust_ms for p in pts]),
                n_points=len(pts),
            )
        )
    return out


def get_weather(
    lat: float,
    lon: float,
    *,
    provider: Optional[str] = None,
    api_key: Optional[str] = None,
    session=None,
    sleep: Callable = _time.sleep,
) -> WeatherReport:
    """Current conditions + 5-day forecast for a coordinate.

    provider: "openweather" or "open-meteo". Default: OpenWeather if an API key
    is given (argument, else OPENWEATHER_API_KEY), otherwise Open-Meteo.
    session/sleep exist so tests can run without network or waiting.
    """
    lat, lon = validate_coordinates(lat, lon)
    api_key = api_key or os.environ.get("OPENWEATHER_API_KEY", "").strip() or None
    provider = provider or (OPENWEATHER if api_key else OPEN_METEO)
    if provider == OPENWEATHER:
        if not api_key:
            raise WeatherError("provider 'openweather' needs an API key (OPENWEATHER_API_KEY)")
        return _fetch_openweather(lat, lon, api_key, session, sleep)
    if provider == OPEN_METEO:
        return _fetch_open_meteo(lat, lon, session, sleep)
    raise WeatherError(f"unknown provider {provider!r}; use 'openweather' or 'open-meteo'")
