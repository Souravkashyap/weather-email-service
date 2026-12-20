"""A small client for Ollama's /api/chat. No tools, no streaming.

The model gets two jobs and neither involves facts or actions:
  * read a message and fill in a JSON form (`schema`; Ollama forces the output
    to match it), and
  * put a few given facts into a short sentence.
Any problem raises LLMError, and the caller falls back to plain code.
"""

from __future__ import annotations

import threading
from typing import Optional

import requests

CONNECT_TIMEOUT_S = 3
NUM_CTX = 2048  # a small context keeps memory low; our prompts are about 500 tokens


class LLMError(RuntimeError):
    """The model could not be used. Messages hold no user text."""


class OllamaClient:
    def __init__(self, url: str, model: str, timeout_s: float, session=None):
        self.url = url
        self.model = model
        self.timeout_s = timeout_s
        self._session = session or requests
        # One model call at a time: the CPU is shared, and parallel calls only
        # make each of them slower. A caller waits at most timeout_s for its turn.
        self._turn = threading.Lock()

    def ask(self, system: str, user: str, *, schema: Optional[dict] = None, max_tokens: int = 150) -> str:
        body = {
            "model": self.model,
            "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": 0, "num_ctx": NUM_CTX, "num_predict": max_tokens},
            "keep_alive": "30m",  # keep the model in memory between questions
        }
        if schema:
            body["format"] = schema
        if not self._turn.acquire(timeout=self.timeout_s):
            raise LLMError("the model is busy")
        try:
            resp = self._session.post(f"{self.url}/api/chat", json=body, timeout=(CONNECT_TIMEOUT_S, self.timeout_s))
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise LLMError(f"the model did not answer ({type(exc).__name__})") from None
        finally:
            self._turn.release()
        if resp.status_code != 200:
            raise LLMError(f"the model returned HTTP {resp.status_code}")
        try:
            return str(resp.json()["message"]["content"]).strip()
        except (ValueError, KeyError, TypeError):
            raise LLMError("the model returned something unexpected") from None

    def is_up(self) -> bool:
        """Is the server reachable? Used by /health; it does not load the model."""
        try:
            return self._session.get(f"{self.url}/api/tags", timeout=(CONNECT_TIMEOUT_S, 3)).status_code == 200
        except requests.RequestException:
            return False
