"""Turn a WeatherReport into an email: subject, HTML, plain text and chart images.

The HTML is deliberately old-fashioned (tables, inline CSS, fixed 640 px width)
because email clients ignore <style> blocks and modern layout. Charts are
referenced by Content-ID (src="cid:...") and travel inside the message: Gmail
does not render data: URIs.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Optional

from .charts import chart_pngs
from .weather import WeatherReport

# Illustrative defaults for the "watch-outs" box. Real thresholds depend on the
# asset (turbine model, crane limits, panel type) and would come from the customer.
GUST_WATCH_MS = 15.0  # m/s, gusts at or above this
RAIN_WATCH_MM_3H = 10.0  # mm in one 3-hour window
HEAT_WATCH_C = 35.0  # deg C, temperature at or above this

CHART_TITLES = {"temperature": "Temperature", "precipitation": "Precipitation", "wind": "Wind"}


@dataclass(frozen=True)
class RenderedReport:
    subject: str
    html: str
    text: str
    inline_images: dict[str, bytes]  # Content-ID (no angle brackets) -> PNG bytes


def _num(value: Optional[float], fmt: str = "{:.1f}") -> str:
    return "-" if value is None else fmt.format(value)


def _gusts(value: Optional[float]) -> str:
    return "gusts not reported" if value is None else f"gusts {value:.1f} m/s"  # OpenWeather often omits them


def _nowrap(text: str) -> str:
    return text.replace(" ", "&nbsp;")  # for short table cells; works in every mail client


def _one_line(text: str) -> str:
    return " ".join(text.split())  # API text must not add line breaks to a header


def find_watch_outs(report: WeatherReport) -> list[str]:
    """Plain-text messages for every illustrative threshold that is crossed."""
    notes = []
    gusts = [(p.gust_ms if p.gust_ms is not None else p.wind_ms, p) for p in report.forecast]
    gusts = [(g, p) for g, p in gusts if g is not None]
    if gusts:
        g, p = max(gusts, key=lambda x: x[0])
        if g >= GUST_WATCH_MS:
            notes.append(f"High wind: gusts up to {g:.1f} m/s around {p.time:%a %H:%M} (watch level {GUST_WATCH_MS:.0f} m/s).")
    rain = [p for p in report.forecast if p.precip_mm is not None]
    if rain:
        p = max(rain, key=lambda x: x.precip_mm)
        if p.precip_mm >= RAIN_WATCH_MM_3H:
            notes.append(f"Heavy rain: {p.precip_mm:.1f} mm in the 3 hours to {p.time:%a %H:%M} (watch level {RAIN_WATCH_MM_3H:.0f} mm).")
    temps = [p for p in report.forecast if p.temp_c is not None]
    if temps:
        p = max(temps, key=lambda x: x.temp_c)
        if p.temp_c >= HEAT_WATCH_C:
            notes.append(f"Heat: up to {p.temp_c:.1f} C around {p.time:%a %H:%M} (watch level {HEAT_WATCH_C:.0f} C).")
    return notes


def render_report(report: WeatherReport, charts: Optional[dict[str, bytes]] = None) -> RenderedReport:
    """charts: {"temperature"|"precipitation"|"wind": PNG bytes}; drawn if omitted."""
    charts = chart_pngs(report) if charts is None else charts
    cids = {name: f"{name}@weather.local" for name in charts}
    watch_outs = find_watch_outs(report)
    return RenderedReport(
        subject=_subject(report),
        html=_html(report, cids, watch_outs),
        text=_text(report, watch_outs),
        inline_images={cids[name]: png for name, png in charts.items()},
    )


def _subject(report: WeatherReport) -> str:
    cur = report.current
    today = report.daily[0] if report.daily else None
    rng = f", {today.temp_min_c:.0f} to {today.temp_max_c:.0f} C" if today and today.temp_min_c is not None else ""
    return _one_line(f"Weather for {report.location_name} - {cur.time:%a %d %b}: {cur.temp_c:.0f} C now{rng}")


def _footer_lines(report: WeatherReport) -> list[str]:
    return [
        f"Data: {report.provider}. Fetched {report.generated_at:%Y-%m-%d %H:%M} UTC. Times are local to the location (UTC{report.utc_offset_seconds / 3600:+g}).",
        "Rain is the total for each 3-hour window ending at the time shown. Watch-out levels are illustrative defaults, not customer thresholds.",
    ]


# ---------------------------------------------------------------- plain text

def _text(report: WeatherReport, watch_outs: list[str]) -> str:
    c = report.current
    lines = [
        f"Weather for {_one_line(report.location_name)} ({report.latitude:.2f}, {report.longitude:.2f})",
        f"Now ({c.time:%a %H:%M}): {c.description or 'n/a'}, {c.temp_c:.1f} C (feels {_num(c.feels_like_c)} C), "
        f"humidity {_num(c.humidity_pct, '{:.0f}')}%, wind {_num(c.wind_ms)} m/s ({_gusts(c.gust_ms)}), "
        f"cloud {_num(c.cloud_pct, '{:.0f}')}%",
        "",
        "Watch-outs for energy assets (illustrative levels):",
    ]
    lines += [f"  - {n}" for n in watch_outs] or ["  - none in the forecast window"]
    lines += ["", "Daily summary:"]
    for d in report.daily:
        lines.append(
            f"  {d.date:%a %d %b}: {_num(d.temp_min_c, '{:.0f}')} to {_num(d.temp_max_c, '{:.0f}')} C, "
            f"rain {d.precip_mm:.1f} mm, max gust {_num(d.gust_max_ms or d.wind_max_ms)} m/s"
            + ("" if d.n_points == 8 else " (partial day)")
        )
    lines += ["", "Next 24 hours (3-hour windows):"]
    for p in report.forecast[:8]:
        lines.append(
            f"  {p.time:%a %H:%M}  {p.temp_c:>5.1f} C  rain {_num(p.precip_mm)} mm ({_num(p.precip_prob_pct, '{:.0f}')}%)  "
            f"wind {_num(p.wind_ms)} m/s (gusts {_num(p.gust_ms)})  cloud {_num(p.cloud_pct, '{:.0f}')}%  {p.description}"
        )
    return "\n".join(lines + [""] + _footer_lines(report)) + "\n"


# ---------------------------------------------------------------------- HTML

_FONT = "font-family:Arial,Helvetica,sans-serif;"
_TH = f"{_FONT}font-size:12px;color:#555555;text-align:left;padding:6px 8px;border-bottom:2px solid #dddddd;"
_TD = f"{_FONT}font-size:13px;color:#222222;padding:6px 8px;border-bottom:1px solid #eeeeee;"
_H2 = f"{_FONT}font-size:16px;color:#1a3a5c;margin:24px 0 8px 0;"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f'<th style="{_TH}">{h}</th>' for h in headers)
    body = "".join("<tr>" + "".join(f'<td style="{_TD}">{cell}</td>' for cell in row) + "</tr>" for row in rows)
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;"><tr>{head}</tr>{body}</table>'


def _html(report: WeatherReport, cids: dict[str, str], watch_outs: list[str]) -> str:
    e, c = escape, report.current  # escape everything that came from an API
    facts = [
        ("Temperature", f"{c.temp_c:.1f} &deg;C (feels like {_num(c.feels_like_c)} &deg;C)"),
        ("Humidity", f"{_num(c.humidity_pct, '{:.0f}')}%"),
        ("Wind", f"{_num(c.wind_ms)} m/s, {_gusts(c.gust_ms)}"),
        ("Cloud cover", f"{_num(c.cloud_pct, '{:.0f}')}%"),
        ("Precipitation", f"{_num(c.precip_mm)} mm"),
    ]
    now_rows = [[f"<b>{k}</b>", v] for k, v in facts]

    daily_rows = [
        [
            e(f"{d.date:%a %d %b}") + ("" if d.n_points == 8 else " <i>(partial)</i>"),
            f"{_num(d.temp_min_c, '{:.0f}')} / {_num(d.temp_max_c, '{:.0f}')}",
            f"{d.precip_mm:.1f}",
            f"{_num(d.precip_prob_max_pct, '{:.0f}')}%",
            f"{_num(d.wind_max_ms)} / {_num(d.gust_max_ms)}",
        ]
        for d in report.daily
    ]
    hourly_rows = [
        [
            _nowrap(f"{p.time:%a %H:%M}"),
            e(p.description),
            _nowrap(f"{_num(p.temp_c)} ({_num(p.feels_like_c)})"),
            f"{_num(p.precip_mm)} / {_num(p.precip_prob_pct, '{:.0f}')}%",
            f"{_num(p.wind_ms)} ({_num(p.gust_ms)})",
            f"{_num(p.cloud_pct, '{:.0f}')}% / {_num(p.humidity_pct, '{:.0f}')}%",
        ]
        for p in report.forecast[:8]
    ]

    if watch_outs:
        items = "".join(f'<li style="margin-bottom:4px;">{e(n)}</li>' for n in watch_outs)
    else:
        items = '<li style="margin-bottom:4px;">No watch level is crossed in the forecast window.</li>'
    watch_box = (
        f'<table role="presentation" width="100%" cellpadding="12" cellspacing="0" style="background:#fff6e5;border:1px solid #f0c36d;">'
        f'<tr><td style="{_FONT}font-size:13px;color:#222222;"><b>Watch-outs for energy assets</b> '
        f'<span style="color:#777777;">(illustrative levels: gusts &ge; {GUST_WATCH_MS:.0f} m/s, rain &ge; {RAIN_WATCH_MM_3H:.0f} mm per 3 h, '
        f"heat &ge; {HEAT_WATCH_C:.0f} &deg;C)</span>"
        f'<ul style="margin:8px 0 0 18px;padding:0;">{items}</ul></td></tr></table>'
    )

    images = "".join(
        f'<img src="cid:{cids[name]}" width="600" alt="{CHART_TITLES[name]} chart" '
        f'style="display:block;width:100%;max-width:600px;height:auto;margin:0 0 12px 0;border:0;">'
        for name in CHART_TITLES
        if name in cids
    )
    footer = "<br>".join(e(line) for line in _footer_lines(report))

    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(_subject(report))}</title></head>
<body style="margin:0;padding:0;background:#f4f6f8;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f6f8;"><tr><td align="center" style="padding:16px 8px;">
<table role="presentation" width="640" cellpadding="0" cellspacing="0" style="width:640px;max-width:100%;background:#ffffff;"><tr><td style="padding:24px;">
  <div style="{_FONT}font-size:22px;color:#1a3a5c;font-weight:bold;">{e(_one_line(report.location_name))}</div>
  <div style="{_FONT}font-size:13px;color:#555555;margin-top:4px;">{report.latitude:.2f}, {report.longitude:.2f} &middot; {e(c.time.strftime("%A %d %B, %H:%M"))} local &middot; {e(c.description or "")}</div>
  <h2 style="{_H2}">Now</h2>
  {_table(["Measure", "Value"], now_rows)}
  <h2 style="{_H2}">Watch-outs</h2>
  {watch_box}
  <h2 style="{_H2}">Charts</h2>
  {images}
  <h2 style="{_H2}">Daily summary</h2>
  {_table(["Day", "Min / max &deg;C", "Rain mm", "Rain chance", "Wind / gust m/s"], daily_rows)}
  <h2 style="{_H2}">Next 24 hours</h2>
  {_table(["Time", "Conditions", "&deg;C (feels)", "Rain mm / chance", "Wind (gust) m/s", "Cloud / humidity"], hourly_rows)}
  <p style="{_FONT}font-size:11px;color:#777777;margin-top:24px;">{footer}</p>
</td></tr></table>
</td></tr></table>
</body>
</html>
"""
