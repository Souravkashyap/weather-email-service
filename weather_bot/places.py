"""Find where a place is. Open-Meteo's geocoding API needs no key.

The model never gives coordinates: it only names the place, and this module
looks it up. "51.5, -0.12" typed directly is read by code and needs no lookup.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from weather_app.config import ConfigError, validate_coordinates
from weather_app.weather import WeatherError, _get_json  # _get_json: our timeouts and retries, and it never leaks URLs

from .understand import clean_text

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
MAX_OTHERS_LISTED = 3
DOMINANT = 10  # a place 10 times more populous than every other of that name needs no warning

# "lat, lon" with a comma or semicolon between two numbers, not part of a longer word or number.
_COORDS = re.compile(r"(?<![\w.])(-?\d{1,3}(?:\.\d+)?)\s*[,;]\s*(-?\d{1,3}(?:\.\d+)?)(?![\w.])")


class PlaceNotFound(LookupError):
    pass


class GeocodeError(RuntimeError):
    """The geocoding service could not be reached."""


@dataclass(frozen=True)
class Place:
    name: str  # what we show, for example "Paris, Ile-de-France, France"
    lat: float
    lon: float
    note: str = ""  # set when other places share the name


def coordinates_in(text: str) -> Optional[Place]:
    m = _COORDS.search(text)
    if not m:
        return None
    try:
        lat, lon = validate_coordinates(float(m.group(1)), float(m.group(2)))
    except ConfigError:
        return None  # for example "95, 10": not a coordinate, so it is looked up as a name and not found
    return Place(f"{lat:.2f}, {lon:.2f}", lat, lon)


def _population(result: dict) -> float:
    value = result.get("population")
    return float(value) if isinstance(value, (int, float)) else 0.0


def _label(result: dict) -> str:
    parts = [clean_text(str(result.get(k) or "")) for k in ("name", "admin1", "country")]
    unique = []
    for p in parts:
        if p and p not in unique:  # "Singapore, Singapore" reads badly
            unique.append(p)
    return ", ".join(unique)


def geocode(text: str, *, session=None, sleep=None) -> Place:
    """Raises PlaceNotFound, or GeocodeError when the service is down."""
    name, _, hint = text.partition(",")  # "Paris, Texas": search "Paris", prefer results that mention "Texas"
    name, hint = name.strip(), hint.strip().lower()
    if len(name) < 2:
        raise PlaceNotFound(text)
    params = {"name": name, "count": 10, "language": "en", "format": "json"}
    kwargs = {"sleep": sleep} if sleep else {}
    try:
        data = _get_json(GEOCODE_URL, params, provider="Open-Meteo geocoding", session=session, **kwargs)
    except WeatherError:
        raise GeocodeError("the place lookup is not available") from None

    results = [r for r in data.get("results") or [] if isinstance(r, dict) and "latitude" in r and "longitude" in r]
    if hint:
        matching = [r for r in results if any(hint in str(r.get(k, "")).lower() for k in ("admin1", "admin2", "country", "country_code"))]
        results = matching or results  # no match for the hint: still show the best place, and its full name
    if not results:
        raise PlaceNotFound(text)

    # Several places can share a name. Take the most populous one (Open-Meteo gives a population for most towns).
    first_name = str(results[0].get("name", "")).lower()
    same_name = sorted((r for r in results if str(r.get("name", "")).lower() == first_name), key=_population, reverse=True)
    first, rest = same_name[0], same_name[1:]
    others = []
    for r in rest:
        label = _label(r)
        if label != _label(first) and label not in others:
            others.append(label)
    note = ""
    # Mention the others unless the one we chose is far bigger (London, UK vs London, Ontario).
    dominant = _population(first) > 0 and _population(first) >= DOMINANT * max((_population(r) for r in rest), default=0)
    if others and not dominant:
        note = f"Other places with this name: {'; '.join(others[:MAX_OTHERS_LISTED])}. Add the region or country to pick another."
    try:
        lat, lon = validate_coordinates(first["latitude"], first["longitude"])
    except ConfigError:
        raise PlaceNotFound(text) from None
    return Place(_label(first), lat, lon, note)
