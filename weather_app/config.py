"""Settings, read from environment variables and validated once, up front.

Every default lives here (docker-compose only forwards variables), so the same
code runs the same way in a container, in a notebook and in the tests.
An empty variable counts as "not set".
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigError(ValueError):
    """A setting is missing or invalid. The message names the variable."""


# One plain address: no names, no commas, no whitespace. fullmatch (not match)
# so a trailing "\n" cannot sneak through -- that is the header-injection trick.
_EMAIL_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


def validate_email_address(value: str) -> str:
    value = (value or "").strip()
    if not _EMAIL_RE.fullmatch(value):
        raise ConfigError(f"not a valid email address: {value[:60]!r}")
    return value


def validate_coordinates(lat: float, lon: float) -> tuple[float, float]:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        raise ConfigError("latitude and longitude must be numbers") from None
    # NaN fails both comparisons, so it is rejected too.
    if not -90 <= lat <= 90:
        raise ConfigError(f"latitude must be between -90 and 90, got {lat}")
    if not -180 <= lon <= 180:
        raise ConfigError(f"longitude must be between -180 and 180, got {lon}")
    return lat, lon


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str | None
    password: str | None = field(repr=False)  # never shown in logs or tracebacks
    starttls: bool
    mail_from: str


@dataclass(frozen=True)
class Settings:
    openweather_api_key: str | None = field(repr=False)
    lat: float
    lon: float
    location_name: str | None
    daily_to: str | None  # None: no daily email. Set by `make up`, never stored in .env
    smtp: SmtpConfig
    send_time: time
    timezone: ZoneInfo
    catchup_hours: float
    state_dir: Path


def _text(env: Mapping[str, str], name: str, default: str | None = None) -> str | None:
    value = env.get(name, "").strip()
    return value or default


def _number(env: Mapping[str, str], name: str, default: str, cast):
    raw = _text(env, name, default)
    try:
        return cast(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None


def _bool(env: Mapping[str, str], name: str, default: str) -> bool:
    raw = _text(env, name, default).lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env

    lat, lon = validate_coordinates(
        _number(env, "WEATHER_LAT", "12.97", float),  # Bengaluru, as a demo default
        _number(env, "WEATHER_LON", "77.59", float),
    )

    port = _number(env, "SMTP_PORT", "1025", int)
    if not 1 <= port <= 65535:
        raise ConfigError(f"SMTP_PORT must be 1-65535, got {port}")
    user = _text(env, "SMTP_USER")
    password = _text(env, "SMTP_PASSWORD")
    if bool(user) != bool(password):
        raise ConfigError("set both SMTP_USER and SMTP_PASSWORD, or neither")
    smtp = SmtpConfig(
        host=_text(env, "SMTP_HOST", "mailpit"),  # the compose service name
        port=port,
        user=user,
        password=password,
        starttls=_bool(env, "SMTP_STARTTLS", "false"),
        mail_from=validate_email_address(_text(env, "MAIL_FROM", "weather@example.com")),
    )

    raw_time = _text(env, "SEND_TIME", "07:00")
    try:
        send_time = time.fromisoformat(raw_time)
    except ValueError:
        raise ConfigError(f"SEND_TIME must look like 07:00, got {raw_time!r}") from None

    tz_name = _text(env, "TIMEZONE", "Asia/Kolkata")
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"TIMEZONE is not an IANA zone name: {tz_name!r}") from None

    daily_to = _text(env, "DAILY_TO")

    catchup = _number(env, "CATCHUP_HOURS", "6", float)
    if catchup <= 0:
        raise ConfigError("CATCHUP_HOURS must be greater than 0")

    return Settings(
        openweather_api_key=_text(env, "OPENWEATHER_API_KEY"),
        lat=lat,
        lon=lon,
        location_name=_text(env, "LOCATION_NAME", "Bengaluru" if (lat, lon) == (12.97, 77.59) else None),
        daily_to=validate_email_address(daily_to) if daily_to else None,
        smtp=smtp,
        send_time=send_time,
        timezone=tz,
        catchup_hours=catchup,
        state_dir=Path(_text(env, "STATE_DIR", "/data")),
    )
