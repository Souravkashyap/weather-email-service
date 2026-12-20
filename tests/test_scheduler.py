import dataclasses
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from weather_app import job, scheduler
from weather_app.config import load_settings
from weather_app.scheduler import is_due, mark_sent, next_run, read_last_sent, tick

IST = ZoneInfo("Asia/Kolkata")


def at(day, hh, mm=0):
    return datetime(2026, 1, day, hh, mm, tzinfo=IST)


def test_next_run_is_today_before_send_time_and_tomorrow_after(settings):
    assert next_run(at(5, 6, 59), settings) == at(5, 7)
    assert next_run(at(5, 7), settings) == at(6, 7)   # strictly after "now"
    assert next_run(at(5, 23), settings) == at(6, 7)


def test_is_due_window_and_already_sent(settings):  # SEND_TIME 07:00, catch-up 6 h
    assert not is_due(at(5, 6, 59), settings, None)
    assert is_due(at(5, 7), settings, None)
    assert is_due(at(5, 12, 59), settings, None)       # container was down at 07:00, back by 13:00: catch up
    assert not is_due(at(5, 13), settings, None)       # too late: skip today
    assert not is_due(at(5, 8), settings, date(2026, 1, 5))   # already sent today
    assert is_due(at(5, 8), settings, date(2026, 1, 4))       # yesterday's marker does not block today


def test_marker_roundtrip_and_missing_or_corrupt_file(tmp_path):
    assert read_last_sent(tmp_path) is None
    mark_sent(tmp_path, date(2026, 1, 5))
    assert read_last_sent(tmp_path) == date(2026, 1, 5)
    (tmp_path / "last_sent").write_text("garbage")
    assert read_last_sent(tmp_path) is None


def test_sends_once_per_day_even_after_a_restart(settings):
    sent = []
    send = lambda lat, lon, to, settings: sent.append((lat, lon, to))  # noqa: E731

    last = tick(at(5, 7, 1), settings, read_last_sent(settings.state_dir), send)
    assert len(sent) == 1 and last == date(2026, 1, 5)
    assert tick(at(5, 7, 2), settings, last, send) == last and len(sent) == 1       # same process, next tick

    # "restart": a new process knows only what is on disk
    restarted = read_last_sent(settings.state_dir)
    tick(at(5, 7, 5), settings, restarted, send)
    assert len(sent) == 1

    tick(at(6, 7, 0), settings, restarted, send)                                    # next day: sends again
    assert len(sent) == 2


def test_no_daily_address_means_nothing_is_sent(settings):
    def must_not_run(*args, **kwargs):
        raise AssertionError("sent without an address")

    off = dataclasses.replace(settings, daily_to=None)
    assert tick(at(5, 7, 1), off, None, must_not_run) is None
    assert read_last_sent(off.state_dir) is None


def test_job_needs_a_recipient():
    with pytest.raises(SystemExit) as exc:
        job.main(["--lat", "1", "--lon", "2"])
    assert exc.value.code == 2


def test_failed_job_leaves_the_day_unsent(settings):
    def broken(lat, lon, to, settings):
        raise RuntimeError("api down")

    with pytest.raises(RuntimeError):
        tick(at(5, 7, 1), settings, None, broken)
    assert read_last_sent(settings.state_dir) is None


def test_healthcheck_follows_heartbeat_age(tmp_path):
    assert not scheduler.healthy(tmp_path)
    (tmp_path / "heartbeat").touch()
    assert scheduler.healthy(tmp_path)
    assert not scheduler.healthy(tmp_path, now=(tmp_path / "heartbeat").stat().st_mtime + 500)
