"""Bot settings from environment variables. Every value has a default, so no
.env is needed. An empty variable counts as "not set"."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


class BotConfigError(ValueError):
    """A BOT_* setting is invalid. The message names the variable."""


@dataclass(frozen=True)
class BotSettings:
    model: str  # an Ollama model tag
    ollama_url: str
    llm_timeout_s: float  # per model call
    cache_minutes: float  # how long a forecast is reused


def _number(env: Mapping[str, str], name: str, default: str, low: float, high: float) -> float:
    raw = env.get(name, "").strip() or default
    try:
        value = float(raw)
    except ValueError:
        raise BotConfigError(f"{name} must be a number, got {raw!r}") from None
    if not low <= value <= high:
        raise BotConfigError(f"{name} must be between {low:g} and {high:g}, got {value:g}")
    return value


def load_bot_settings(env: Mapping[str, str] | None = None) -> BotSettings:
    env = os.environ if env is None else env
    return BotSettings(
        model=env.get("BOT_MODEL", "").strip() or "granite4.1:3b",
        ollama_url=(env.get("OLLAMA_URL", "").strip() or "http://ollama:11434").rstrip("/"),
        llm_timeout_s=_number(env, "BOT_LLM_TIMEOUT", "60", 1, 600),
        cache_minutes=_number(env, "BOT_CACHE_MINUTES", "5", 0, 60),
    )
