"""The web side: one page, a JSON API, and a health check.

    uvicorn weather_bot.app:app            (the compose service does this)

Routes:
    GET  /          the chat page
    POST /api/chat  {"message": "...", "session_id": "..."|null} -> a Reply as JSON
    GET  /health    liveness, plus whether the model server is reachable
Nothing here can send email or run commands: it only calls Bot.handle.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse

from .chat import Bot
from .llm import OllamaClient
from .settings import load_bot_settings

log = logging.getLogger("weather_bot")
MAX_BODY_BYTES = 4096  # a message is at most 300 characters, so this is generous

# The page has one inline script and one inline style and nothing else. The
# script only uses textContent, so even hostile text could not become markup;
# this header is a second lock.
PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def create_app(bot: Optional[Bot] = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if bot is None:
        settings = load_bot_settings()
        bot = Bot(OllamaClient(settings.ollama_url, settings.model, settings.llm_timeout_s), settings)
    page = Path(__file__).with_name("page.html").read_text(encoding="utf-8")

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # no auto-generated docs pages

    @app.middleware("http")
    async def add_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in PAGE_HEADERS.items():
            response.headers[name] = value
        return response

    @app.get("/", response_class=HTMLResponse)
    def index():
        return page

    @app.get("/health")
    def health():
        return {"status": "ok", "model": bot.settings.model, "model_server_up": bot.llm.is_up(), "sessions": len(bot.sessions)}

    @app.post("/api/chat")
    async def chat(request: Request):
        body = bytearray()
        async for chunk in request.stream():  # stop reading as soon as it is too big
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                return JSONResponse({"error": "request too large"}, status_code=413)
        try:
            data = json.loads(body)
            message, session_id = data["message"], data.get("session_id")
            if not isinstance(message, str) or not (session_id is None or isinstance(session_id, str)):
                raise TypeError
        except (ValueError, KeyError, TypeError, AttributeError):
            return JSONResponse({"error": 'send JSON like {"message": "weather in Paris", "session_id": null}'}, status_code=400)
        try:
            reply = await run_in_threadpool(bot.handle, session_id, message)  # the bot blocks on the network; keep the server loop free
        except Exception:  # a bug must not turn into an HTML error page for the chat window
            log.exception("chat failed")
            return JSONResponse({"error": "something went wrong on the server"}, status_code=500)
        return reply.to_dict()

    return app


app = create_app()
