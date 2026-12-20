"""One run of the pipeline: fetch -> render -> send.

    python -m weather_app.job --lat 12.97 --lon 77.59 --to demo@example.com

--to is required: no recipient is ever assumed. Without --lat and --lon it uses
WEATHER_LAT and WEATHER_LON. The exit code is 0 on success and 1 on any expected
failure (bad input, weather API, SMTP).
"""

from __future__ import annotations

import argparse
import dataclasses
import logging
import sys
from typing import Optional, Sequence

from .config import ConfigError, Settings, load_settings, validate_coordinates, validate_email_address
from .emailer import EmailError, send_email
from .report import render_report
from .weather import WeatherError, get_weather

log = logging.getLogger("weather_app.job")


def run_job(lat: float, lon: float, to: str, *, settings: Optional[Settings] = None) -> None:
    """Raises ConfigError, WeatherError or EmailError; sends nothing unless all steps before it worked."""
    settings = settings or load_settings()
    lat, lon = validate_coordinates(lat, lon)
    to = validate_email_address(to)  # fail before spending an API call

    report = get_weather(lat, lon, api_key=settings.openweather_api_key)
    # Open-Meteo has no place names, so LOCATION_NAME labels the configured
    # coordinates (not ones passed on the command line).
    if settings.location_name and (lat, lon) == (settings.lat, settings.lon):
        report = dataclasses.replace(report, location_name=settings.location_name)
    log.info("fetched %s forecast for %s: %d points", report.provider, report.location_name, len(report.forecast))

    rendered = render_report(report)
    send_email(to, rendered.subject, rendered.html, rendered.text, rendered.inline_images, smtp=settings.smtp)
    log.info("sent weather report for %s to %s", report.location_name, to)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m weather_app.job", description=__doc__.split("\n\n")[0])
    parser.add_argument("--lat", type=float, help="latitude (default: WEATHER_LAT)")
    parser.add_argument("--lon", type=float, help="longitude (default: WEATHER_LON)")
    parser.add_argument("--to", required=True, help="recipient")
    args = parser.parse_args(argv)
    if (args.lat is None) != (args.lon is None):
        parser.error("give --lat and --lon together, or neither")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings = load_settings()
        run_job(
            settings.lat if args.lat is None else args.lat,
            settings.lon if args.lon is None else args.lon,
            args.to,
            settings=settings,
        )
    except (ConfigError, WeatherError, EmailError) as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
