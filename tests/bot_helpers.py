"""Fakes for the bot tests: a model that follows a script, canned places and canned weather."""

import json
from datetime import datetime, timezone

from tests.conftest import FakeResponse, FakeSession, T0, open_meteo
from weather_app.weather import get_weather
from weather_bot.chat import Bot
from weather_bot.llm import LLMError
from weather_bot.places import Place, PlaceNotFound
from weather_bot.settings import BotSettings

SETTINGS = BotSettings(model="test-model", ollama_url="http://ollama.invalid", llm_timeout_s=5, cache_minutes=5)
PARIS = Place("Paris, Ile-de-France, France", 48.85, 2.35)
TOKYO = Place("Tokyo, Japan", 35.68, 139.69)

# 2026-01-05 20:00 UTC: already Tuesday 01:30 in India, still Monday 12:00 in Los Angeles.
NOW_UTC = datetime(2026, 1, 5, 20, 0, tzinfo=timezone.utc)


def form(place="", topic="overview", when="unspecified", part="any", weather=True):
    """What the model's form looks like as JSON."""
    return json.dumps({"is_weather_question": weather, "place": place, "topic": topic, "when": when, "part": part})


class FakeLLM:
    """understand: message -> JSON string (or an exception). phrase: facts -> sentence (or an exception)."""

    model = "fake"

    def __init__(self, understand=None, phrase=None, spelling=None):
        self.understand = understand or (lambda message: form())
        self.phrase = phrase or (lambda facts: "Fine.")
        self.spelling = spelling or (lambda text: text)
        self.phrase_calls = 0
        self.last_facts = ""

    def ask(self, system, user, *, schema=None, max_tokens=150):
        if schema:
            result = self.understand(user.removeprefix("Message: "))
        elif "misspelled" in system:
            result = self.spelling(user)
        else:
            self.phrase_calls += 1
            self.last_facts = user
            result = self.phrase(user)
        if isinstance(result, Exception):
            raise result
        return result

    def is_up(self):
        return True


def down(*_):
    return LLMError("the model did not answer (ConnectionError)")


def make_report(tz_name="Asia/Kolkata", offset=19800, midnight=T0 - 19800, hours=96):
    """An Open-Meteo style report whose first hour is local midnight of 2026-01-05, `now` 09:00 local."""
    data = open_meteo(hours=hours, start=midnight)
    data["utc_offset_seconds"], data["timezone"] = offset, tz_name
    data["current"]["time"] = midnight + 9 * 3600
    return get_weather(1, 1, provider="open-meteo", session=FakeSession(FakeResponse(200, data)))


class Recorder:
    """Counts lookups and weather fetches so tests can say 'it was not called'."""

    def __init__(self, places=None, report=None):
        self.places = places if places is not None else {"paris": PARIS, "tokyo": TOKYO}
        self.report = report or make_report()
        self.lookups, self.fetches = [], 0

    def lookup(self, name):
        self.lookups.append(name)
        try:
            return self.places[name.lower()]
        except KeyError:
            raise PlaceNotFound(name) from None

    def fetch(self, lat, lon):
        self.fetches += 1
        return self.report


def make_bot(llm=None, rec=None, now=NOW_UTC):
    rec = rec or Recorder()
    bot = Bot(llm or FakeLLM(), SETTINGS, lookup=rec.lookup, fetch=rec.fetch, clock=lambda: now)
    return bot, rec
