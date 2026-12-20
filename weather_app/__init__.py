"""Daily weather email: fetch a forecast for a lat/lon, render it, send it.

    from weather_app.weather import get_weather        # -> WeatherReport
    from weather_app.charts import chart_pngs          # -> {"temperature": png, ...}
    from weather_app.report import render_report       # -> subject, html, text, inline_images
    from weather_app.emailer import send_email
    from weather_app.job import run_job                # all of the above in one call
"""
