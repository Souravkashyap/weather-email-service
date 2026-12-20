"""Three matplotlib charts from a WeatherReport: temperature, precipitation, wind.

Figures are built with matplotlib's object API (no pyplot), so there is no
global state to leak and no backend to configure: it works the same in the
scheduler, the tests and a notebook (where the figure displays by itself).
"""

from __future__ import annotations

import io
from datetime import timedelta

import matplotlib.dates as mdates
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from .weather import WeatherReport

# One colour per quantity, readable on white and for most colour-blind readers.
TEMP, FEELS, RAIN, PROB, WIND, GUST, GRID = "#d95f02", "#7a7a7a", "#1f78b4", "#555555", "#1b7f79", "#c0392b", "#dddddd"
SIZE = (8, 3.2)  # inches; 100 dpi gives an 800 px wide PNG, shown at 600 px in the email


def _nan(values):
    """None -> NaN, so matplotlib leaves a gap instead of failing."""
    return [float("nan") if v is None else v for v in values]


def _legend(ax: Axes, handles=None) -> None:
    """Above the plot, on the title line, so it never covers the data."""
    ax.legend(handles=handles, frameon=False, loc="lower right", bbox_to_anchor=(1, 1.0), ncols=2, borderaxespad=0.2)


def _base(report: WeatherReport, title: str, ylabel: str) -> tuple[Figure, Axes]:
    fig = Figure(figsize=SIZE, dpi=100)
    ax = fig.subplots()
    place = report.location_name.replace("$", r"\$")  # "$" would start matplotlib math text
    ax.set_title(f"{title} - {place}", loc="left", fontsize=11)
    ax.set_ylabel(ylabel)
    tz = report.tz
    ax.xaxis.set_major_locator(mdates.DayLocator(tz=tz))  # one labelled tick (and grid line) per local midnight
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%a %d", tz=tz))
    ax.xaxis.set_minor_locator(mdates.HourLocator(byhour=(6, 12, 18), tz=tz))
    ax.tick_params(axis="x", which="minor", length=3)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.set_layout_engine("constrained")
    return fig, ax


def temperature_figure(report: WeatherReport) -> Figure:
    fig, ax = _base(report, "Temperature", "deg C")
    t = [p.time for p in report.forecast]
    ax.plot(t, _nan([p.temp_c for p in report.forecast]), color=TEMP, linewidth=2, marker="o", markersize=3, label="Temperature")
    ax.plot(t, _nan([p.feels_like_c for p in report.forecast]), color=FEELS, linewidth=1.5, linestyle="--", label="Feels like")
    _legend(ax)
    return fig


def precipitation_figure(report: WeatherReport) -> Figure:
    fig, ax = _base(report, "Precipitation", "mm per 3 h")
    # A point's rain is for the 3 h BEFORE its time, so centre each bar 1.5 h earlier.
    centres = [p.time - timedelta(hours=1.5) for p in report.forecast]
    ax.bar(centres, [p.precip_mm or 0 for p in report.forecast], width=3 / 24 * 0.85, color=RAIN, label="Amount (mm)")
    wettest = max([p.precip_mm or 0 for p in report.forecast], default=0)
    ax.set_ylim(0, max(2.0, wettest * 1.25))  # a dry forecast should look dry, not like a 0.05 mm axis
    if wettest == 0:
        ax.text(0.5, 0.5, "No precipitation in the forecast", transform=ax.transAxes, ha="center", va="center", color=PROB)
    right = ax.twinx()
    right.plot([p.time for p in report.forecast], _nan([p.precip_prob_pct for p in report.forecast]),
               color=PROB, linewidth=1.5, label="Probability (%)")
    right.set_ylim(0, 100)
    right.set_ylabel("probability %")
    right.spines["top"].set_visible(False)
    handles = ax.get_legend_handles_labels()[0] + right.get_legend_handles_labels()[0]
    _legend(ax, handles)
    return fig


def wind_figure(report: WeatherReport) -> Figure:
    fig, ax = _base(report, "Wind", "m/s")
    t = [p.time for p in report.forecast]
    ax.plot(t, _nan([p.wind_ms for p in report.forecast]), color=WIND, linewidth=2, marker="o", markersize=3, label="Wind speed")
    # OpenWeather often omits gusts; matplotlib leaves a gap for None.
    ax.plot(t, _nan([p.gust_ms for p in report.forecast]), color=GUST, linewidth=1.5, linestyle="--", label="Gusts")
    ax.set_ylim(bottom=0)
    _legend(ax)
    return fig


def figure_png(fig: Figure) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    return buf.getvalue()


def chart_pngs(report: WeatherReport) -> dict[str, bytes]:
    """{"temperature": png, "precipitation": png, "wind": png}"""
    return {
        "temperature": figure_png(temperature_figure(report)),
        "precipitation": figure_png(precipitation_figure(report)),
        "wind": figure_png(wind_figure(report)),
    }
