import re
from dataclasses import replace

from tests.conftest import FakeResponse, FakeSession, open_meteo
from weather_app import report as report_mod
from weather_app.charts import chart_pngs
from weather_app.report import find_watch_outs, render_report
from weather_app.weather import get_weather


def make_report(**changes):
    r = get_weather(12.97, 77.59, provider="open-meteo", session=FakeSession(FakeResponse(200, open_meteo())))
    return replace(r, **changes)


def test_html_escapes_api_supplied_text():
    r = make_report(location_name='<script>alert("x")</script> $Town')
    rendered = render_report(r)
    assert "<script>" not in rendered.html
    assert "&lt;script&gt;" in rendered.html


def test_every_cid_in_html_has_an_image_and_vice_versa():
    rendered = render_report(make_report())
    used = set(re.findall(r'src="cid:([^"]+)"', rendered.html))
    assert used == set(rendered.inline_images) and len(used) == 3
    assert "data:image" not in rendered.html
    assert all(png.startswith(b"\x89PNG") for png in rendered.inline_images.values())


def test_subject_is_one_line_and_text_part_is_plain():
    rendered = render_report(make_report(location_name="Line\r\nBreak"), charts={})
    assert "\n" not in rendered.subject and "\r" not in rendered.subject
    assert "<" not in rendered.text
    assert "Watch-outs" in rendered.text


def test_watch_outs_use_documented_thresholds():
    r = make_report()
    notes = " ".join(find_watch_outs(r))
    # fixture gusts reach 40+ m/s and every window has 3 mm of rain (< 10 mm), temps reach 60 C
    assert "High wind" in notes and "Heat" in notes and "Heavy rain" not in notes

    calm = replace(r, forecast=[replace(p, gust_ms=5, wind_ms=3, temp_c=20, precip_mm=0) for p in r.forecast])
    assert find_watch_outs(calm) == []
    assert report_mod.GUST_WATCH_MS == 15.0


def test_charts_render_even_with_missing_gusts():
    r = make_report()
    r = replace(r, forecast=[replace(p, gust_ms=None, precip_prob_pct=None) for p in r.forecast])
    pngs = chart_pngs(r)
    assert set(pngs) == {"temperature", "precipitation", "wind"}
