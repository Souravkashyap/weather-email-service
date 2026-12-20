"""Choose the facts that answer a question. All numbers come from here.

`build_facts` takes a WeatherReport (from weather_app) and an Intent and returns
a few plain lines, such as "Tue 06 Jan: rain 2.1 mm in total, chance up to 60%".
The model may only reword these lines, and the plain-code fallback prints them as
they are. Dates are worked out in the LOCATION's time zone, never the server's.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Optional, Sequence

from weather_app.report import find_watch_outs
from weather_app.weather import ForecastPoint, WeatherReport, daily_summaries

from .understand import WEEKDAYS, Intent

# Which windows belong to which part of the day. A window belongs to the hour of
# its last second (the window to 09:00 -> 08:59 -> morning), the same rule
# daily_summaries uses for days. "night" is the only part that crosses midnight:
# Friday night runs from Friday 18:00 to Saturday 06:00, so it includes the evening.
PART_HOURS = {"morning": (6, 12), "afternoon": (12, 18), "evening": (18, 24), "night": (18, 30)}


class NoForecast(Exception):
    """We have no forecast for what was asked. The message is for the user."""


@dataclass(frozen=True)
class Facts:
    place: str
    topic: str
    lines: list[str]

    def for_model(self) -> str:
        """Exactly what the model is shown, and what the number check allows."""
        return f"Place: {self.place}\nTopic: {self.topic}\n" + "\n".join(self.lines)

    def plain(self) -> str:
        """The answer when we do not use the model."""
        return f"{self.place}\n" + "\n".join(self.lines)


# ------------------------------------------------------------------- dates

def pick_day(when: str, today: date) -> Optional[date]:
    """The local date a "when" word means, or None for words with no date."""
    if when == "today":
        return today
    if when == "tomorrow":
        return today + timedelta(days=1)
    if when == "day_after_tomorrow":
        return today + timedelta(days=2)
    if when in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS.index(when) - today.weekday()) % 7)  # today if it is that weekday
    return None


def _window_end(p: ForecastPoint) -> datetime:
    return p.time - timedelta(seconds=1)  # same rule as daily_summaries


def points_for(report: WeatherReport, day: date, part: str) -> list[ForecastPoint]:
    low, high = PART_HOURS.get(part, (0, 24))

    def hours_into_day(p: ForecastPoint) -> int:  # 24 to 29 = the early hours of the next day
        end = _window_end(p)
        return (end.date() - day).days * 24 + end.hour

    return [p for p in report.forecast if low <= hours_into_day(p) < high]


def _range_text(report: WeatherReport, place: str) -> str:
    days = [d.date for d in report.daily]
    return f"I only have a forecast for {place} from {days[0]:%a %d %b} to {days[-1]:%a %d %b}."


# ------------------------------------------------------------------ lines

def _gusts(value: Optional[float]) -> str:
    return "gusts not reported" if value is None else f"gusts up to {value:.1f} m/s"


def _num(value: Optional[float], fmt: str) -> str:
    return "n/a" if value is None else fmt.format(value)


def _temperature(low: Optional[float], high: Optional[float]) -> str:
    if low is None or high is None:
        return "temperature not reported"
    return f"{low:.0f} C" if f"{low:.0f}" == f"{high:.0f}" else f"{low:.0f} to {high:.0f} C"  # not "9 to 9 C"


def _day_label(day: date, part: str, today: date) -> str:
    if part == "night":
        # Dates are spelled out because "night" spans two of them.
        first = "Tonight" if day == today else f"{day:%a %d %b} night"
        return f"{first} ({day:%a %d %b} 18:00 to {day + timedelta(days=1):%a %d %b} 06:00)"
    name = {today: "Today", today + timedelta(days=1): "Tomorrow"}.get(day, "")
    text = f"{name} ({day:%a %d %b})" if name else f"{day:%a %d %b}"
    return text + (f" {part}" if part != "any" else "")


def _at(p: ForecastPoint) -> str:
    return f"{p.time:%H:%M}"


def _line(topic: str, label: str, points: Sequence[ForecastPoint], whole_day: bool) -> str:
    # One summary for all the points. A night spans two dates, which daily_summaries
    # would split, so every point gets the same time here; the real times are used below.
    ds = daily_summaries([replace(p, time=points[0].time) for p in points])[0]
    if whole_day and ds.n_points < 8:
        label += " (partial day)"  # today's remainder, or the last forecast day
    clouds = [p.cloud_pct for p in points if p.cloud_pct is not None]
    temp = _temperature(ds.temp_min_c, ds.temp_max_c)

    if topic == "rain":
        text = f"rain {ds.precip_mm:.1f} mm in total, chance up to {_num(ds.precip_prob_max_pct, '{:.0f}')}%"
        if f"{ds.precip_mm:.1f}" == "0.0" and (ds.precip_prob_max_pct or 0) >= 1:
            # "0.0 mm, chance 20%" made the model write "there will be no rain".
            text = f"little or no rain expected (0.0 mm in total), but the chance of some rain is up to {ds.precip_prob_max_pct:.0f}%"
        wettest = max(points, key=lambda p: p.precip_mm or 0)
        if (wettest.precip_mm or 0) > 0:
            # Both ends are stated, so the model has no sum to work out (it once wrote "15:00" from "3 hours to 18:00").
            text += f"; heaviest {wettest.precip_mm:.1f} mm between {wettest.time - timedelta(hours=3):%H:%M} and {_at(wettest)}"
    elif topic == "wind":
        windiest = max(points, key=lambda p: p.gust_ms if p.gust_ms is not None else (p.wind_ms or 0))
        text = f"wind up to {_num(ds.wind_max_ms, '{:.1f}')} m/s, {_gusts(ds.gust_max_ms)}, strongest around {_at(windiest)}"
    elif topic == "temperature":
        warmest = max(points, key=lambda p: p.temp_c if p.temp_c is not None else -999)
        text = f"{temp}, warmest around {_at(warmest)}"
    elif topic == "cloud":
        text = (f"cloud cover {sum(clouds) / len(clouds):.0f}% on average, from {min(clouds):.0f}% to {max(clouds):.0f}%"
                if clouds else "cloud cover not reported")
    else:  # overview
        common = Counter(p.description for p in points if p.description).most_common(1)
        text = (f"{temp}, rain {ds.precip_mm:.1f} mm (chance up to {_num(ds.precip_prob_max_pct, '{:.0f}')}%), "
                f"wind up to {_num(ds.wind_max_ms, '{:.1f}')} m/s ({_gusts(ds.gust_max_ms)})"
                + (f", most common weather: {common[0][0].lower()}" if common else ""))
    return f"{label}: {text}"


def _now_line(report: WeatherReport) -> str:
    c = report.current
    return (f"Now ({c.time:%a %H:%M} local): {(c.description or 'no description').lower()}, {c.temp_c:.1f} C "
            f"(feels like {_num(c.feels_like_c, '{:.1f}')} C), humidity {_num(c.humidity_pct, '{:.0f}')}%, "
            f"wind {_num(c.wind_ms, '{:.1f}')} m/s ({_gusts(c.gust_ms)}), cloud {_num(c.cloud_pct, '{:.0f}')}%, "
            f"precipitation {_num(c.precip_mm, '{:.1f}')} mm")


# ------------------------------------------------------------------ main

def is_plain_overview(intent: Intent) -> bool:
    """A bare place or "weather in X": answered by code alone, like the email's summary."""
    return intent.topic == "overview" and intent.when == "unspecified" and intent.part == "any"


def build_facts(report: WeatherReport, place: str, intent: Intent, now_local: datetime) -> Facts:
    """Raises NoForecast when the forecast does not cover the question."""
    today = now_local.date()
    topic = intent.topic
    if intent.when == "now":
        return Facts(place, topic, [_now_line(report)])
    if not report.daily:
        raise NoForecast(f"I have no forecast data for {place} right now.")
    if intent.when == "later":
        raise NoForecast(_range_text(report, place) + " That is as far as the forecast goes.")

    day = pick_day(intent.when, today)
    if day is None and intent.part != "any":
        day = today  # "will it rain this evening?"
    if intent.part == "night" and day == today and now_local.hour < 6:
        day = today - timedelta(days=1)  # at 02:00, "tonight" is the night that began yesterday evening

    if day is not None:
        points = points_for(report, day, intent.part)
        if not points:
            if day not in [d.date for d in report.daily]:
                raise NoForecast(_range_text(report, place) + f" {day:%A %d %b} is outside that.")
            raise NoForecast(f"No forecast is left for {_day_label(day, intent.part, today)}. {_range_text(report, place)}")
        return Facts(place, topic, [_line(topic, _day_label(day, intent.part, today), points, intent.part == "any")])

    # No day named: one line for every day we have.
    lines = [_now_line(report)] if topic == "overview" else []
    for d in report.daily:
        lines.append(_line(topic, _day_label(d.date, "any", today), points_for(report, d.date, "any"), True))
    if topic == "overview":
        notes = find_watch_outs(report)
        lines.append("Watch-outs for energy assets (illustrative levels): " + (" ".join(notes) if notes else "none in the forecast window."))
    return Facts(place, topic, lines)
