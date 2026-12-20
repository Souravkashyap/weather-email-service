"""Check that the model's answer contains no number we did not give it.

Every number in the answer must also appear in the facts text the model was
shown (24.0 and 24 count as the same). This catches invented values, rounding
("24.6" -> "25") and arithmetic ("3 degrees warmer"). Any failure means the bot
shows the plain answer built by code instead.

Limit: it checks numbers, not meaning. A wrong word ("heavy" for light rain) or
a number put on the wrong day passes. Numbers written as words are rejected, so
the model is told to use digits.
"""

from __future__ import annotations

import re

# A number is not preceded by a letter, digit or dot, so "3-hour" is 3 and "-3" is minus three.
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?")
_NUMBER_WORDS = re.compile(
    r"\b(zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)\b",
    re.IGNORECASE,
)


def numbers_in(text: str) -> set[float]:
    return {float(m) for m in _NUMBER.findall(text.replace("\u2212", "-"))}  # \u2212 is the typographic minus


def unsupported_numbers(answer: str, facts_text: str) -> list[str]:
    """Numbers in `answer` that are not in `facts_text`. Empty means the answer passes."""
    allowed = numbers_in(facts_text)
    bad = [m for m in _NUMBER.findall(answer.replace("\u2212", "-")) if float(m) not in allowed]
    bad += _NUMBER_WORDS.findall(answer)
    return bad
