"""Long-running process: send the report once a day at SEND_TIME in TIMEZONE.

Rules (all of them):
  * The recipient is DAILY_TO, which `make up` asks for. Without one, the loop
    runs but sends nothing.
  * One email per local calendar day. After a successful send we write that
    date to STATE_DIR/last_sent (a Docker volume), so a restart the same day
    does not send again.
  * If the container was down at SEND_TIME, it catches up on start: when it
    comes back within CATCHUP_HOURS (default 6) after SEND_TIME and today is
    not yet sent, it sends immediately. After that window the day is skipped
    (a "morning" forecast at night is noise) and the next send is tomorrow.
    Yesterday's missed email is never sent late.
  * A failed attempt (API down, SMTP down) is logged and retried every
    RETRY_MINUTES until the catch-up window closes. The process never exits
    because of a failed day.
  * Delivery is therefore at-least-once: if the connection drops after the mail
    server accepted the message but before it said so, the retry sends a second
    copy. For a daily weather alert, a rare duplicate beats a missing report.
  * Each loop iteration touches STATE_DIR/heartbeat; the Docker healthcheck
    (`python -m weather_app.scheduler --healthcheck`) fails if it goes stale.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time as _time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from .config import ConfigError, Settings, load_settings
from .emailer import EmailError
from .weather import WeatherError

log = logging.getLogger("weather_app.scheduler")

POLL_SECONDS = 30
RETRY_MINUTES = 15
HEARTBEAT_MAX_AGE_S = 120  # four missed polls


# ------------------------------------------------------------ pure decisions

def send_moment(day: date, settings: Settings) -> datetime:
    return datetime.combine(day, settings.send_time, tzinfo=settings.timezone)


def is_due(now: datetime, settings: Settings, last_sent: Optional[date]) -> bool:
    """True when today is unsent and `now` is inside [SEND_TIME, SEND_TIME + catch-up window)."""
    if last_sent == now.date():
        return False
    start = send_moment(now.date(), settings)
    return start <= now < start + timedelta(hours=settings.catchup_hours)


def next_run(now: datetime, settings: Settings) -> datetime:
    """The next SEND_TIME strictly after `now`."""
    today = send_moment(now.date(), settings)
    return today if today > now else send_moment(now.date() + timedelta(days=1), settings)


# ------------------------------------------------------------------- state

def read_last_sent(state_dir: Path) -> Optional[date]:
    try:
        return date.fromisoformat((state_dir / "last_sent").read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def mark_sent(state_dir: Path, day: date) -> None:
    tmp = state_dir / "last_sent.tmp"
    tmp.write_text(day.isoformat() + "\n")
    tmp.replace(state_dir / "last_sent")  # atomic: never a half-written marker


def tick(now: datetime, settings: Settings, last_sent: Optional[date], job: Callable) -> Optional[date]:
    """Send if due. Returns the new last_sent date; raises if the job fails."""
    if settings.daily_to is None or not is_due(now, settings, last_sent):
        return last_sent
    job(settings.lat, settings.lon, settings.daily_to, settings=settings)
    try:
        mark_sent(settings.state_dir, now.date())
    except OSError as exc:
        # The email is out. Keep the date in memory so we do not resend every
        # tick, and shout: after a restart it could be sent again.
        log.error("email sent but the marker could not be saved (%s); a restart today may resend", exc)
    return now.date()


# -------------------------------------------------------------------- loop

def run_forever(settings: Settings, job: Callable, sleep: Callable = _time.sleep) -> None:
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    last_sent = read_last_sent(settings.state_dir)
    now = datetime.now(settings.timezone)
    if settings.daily_to is None:
        log.info("scheduler started: daily email is off (no address given)")
    else:
        log.info("scheduler started: send to %s at %s %s, last sent %s, next run %s",
                 settings.daily_to, settings.send_time.strftime("%H:%M"), settings.timezone.key, last_sent or "never",
                 "now (catching up)" if is_due(now, settings, last_sent) else next_run(now, settings).isoformat(timespec="minutes"))

    retry_not_before: Optional[datetime] = None
    while True:
        now = datetime.now(settings.timezone)
        (settings.state_dir / "heartbeat").touch()
        if retry_not_before is None or now >= retry_not_before:
            try:
                new = tick(now, settings, last_sent, job)
                if new != last_sent:
                    log.info("today's report sent; next run %s", next_run(now, settings).isoformat(timespec="minutes"))
                last_sent, retry_not_before = new, None
            except (ConfigError, WeatherError, EmailError) as exc:
                log.error("send failed, will retry in %d min: %s", RETRY_MINUTES, exc)
                retry_not_before = now + timedelta(minutes=RETRY_MINUTES)
            except Exception:  # one bad day must not kill the process
                log.exception("unexpected error, will retry in %d min", RETRY_MINUTES)
                retry_not_before = now + timedelta(minutes=RETRY_MINUTES)
        sleep(POLL_SECONDS)


def healthy(state_dir: Path, now: Optional[float] = None) -> bool:
    try:
        age = (now or _time.time()) - (state_dir / "heartbeat").stat().st_mtime
    except FileNotFoundError:
        return False
    return age < HEARTBEAT_MAX_AGE_S


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m weather_app.scheduler")
    parser.add_argument("--healthcheck", action="store_true", help="exit 0 if the loop is alive")
    parser.add_argument("--check", action="store_true", help="validate the settings and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings = load_settings()
    except ConfigError as exc:
        log.error("%s", exc)
        return 1
    if args.check:
        return 0
    if args.healthcheck:
        return 0 if healthy(settings.state_dir) else 1

    from .job import run_job  # heavy imports (matplotlib) only for the real loop, not the healthcheck

    run_forever(settings, run_job)
    return 0


if __name__ == "__main__":
    sys.exit(main())
