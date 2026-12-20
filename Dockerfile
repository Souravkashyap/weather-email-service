# One image for everything: scheduler, one-off job, tests, JupyterLab and the weather bot.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Non-root user. /data is where the scheduler keeps its "already sent today" marker
# (a named volume copies this ownership on first use).
RUN useradd --create-home --uid 1000 app \
    && mkdir /app /data \
    && chown app:app /app /data

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt

COPY --chown=app:app weather_app ./weather_app
COPY --chown=app:app weather_bot ./weather_bot
COPY --chown=app:app tests ./tests
COPY --chown=app:app pytest.ini ./

USER app
CMD ["python", "-m", "weather_app.scheduler"]
