import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from tests.bot_helpers import FakeLLM, form, make_bot
from weather_bot.app import MAX_BODY_BYTES, create_app

PAGE = Path(__file__).resolve().parent.parent / "weather_bot" / "page.html"


def client(llm=None):
    bot, _ = make_bot(llm or FakeLLM(understand=lambda m: form("Paris")))
    return TestClient(create_app(bot))


def test_chat_endpoint_returns_the_reply_as_json_and_keeps_the_session():
    c = client()
    first = c.post("/api/chat", json={"message": "weather in Paris", "session_id": None}).json()
    assert first["kind"] == "forecast" and first["place"].startswith("Paris") and first["session_id"]
    second = c.post("/api/chat", json={"message": "weather in Paris", "session_id": first["session_id"]}).json()
    assert second["session_id"] == first["session_id"]


def test_html_in_a_message_or_a_place_name_comes_back_as_plain_json_text():
    hostile = "<img src=x onerror=alert(1)>"
    c = client(FakeLLM(understand=lambda m: form(weather=False)))
    reply = c.post("/api/chat", json={"message": hostile}).json()
    assert reply["kind"] == "off_topic" and "<img" not in reply["text"]  # we never echo it back here

    from weather_bot.places import Place
    from tests.bot_helpers import Recorder
    evil = Place("<script>alert(1)</script>, Nowhere", 1.0, 2.0)
    bot, _ = make_bot(FakeLLM(understand=lambda m: form("Evil")), Recorder(places={"evil": evil}))
    out = TestClient(create_app(bot)).post("/api/chat", json={"message": "weather in Evil"})
    assert out.headers["content-type"].startswith("application/json")
    assert out.json()["place"] == "<script>alert(1)</script>, Nowhere"  # data, shown by the page with textContent


def test_the_page_only_writes_text_never_markup():
    page = PAGE.read_text(encoding="utf-8")
    for banned in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "<script src", "http://", "https://"]:
        assert banned not in page, banned
    assert "textContent" in page and "maxlength=\"300\"" in page


def test_page_is_served_with_a_content_security_policy():
    response = client().get("/")
    assert response.status_code == 200 and "Weather chat" in response.text
    policy = response.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
    assert response.headers["x-content-type-options"] == "nosniff"


def test_bad_requests_get_clear_errors():
    c = client()
    assert c.post("/api/chat", content=b"not json").status_code == 400
    assert c.post("/api/chat", json={"message": 5}).status_code == 400
    assert c.post("/api/chat", json={"nothing": "here"}).status_code == 400
    assert c.post("/api/chat", json={"message": "x" * (MAX_BODY_BYTES + 1)}).status_code == 413


def test_the_bot_has_no_documentation_or_other_routes():
    c = client()
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404
    assert c.get("/health").json()["status"] == "ok"


def test_the_web_package_cannot_send_email():
    # A guard on the design: nothing in weather_bot imports the emailer, smtplib or subprocess.
    for path in (Path(__file__).resolve().parent.parent / "weather_bot").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|from)\s+(smtplib|subprocess|os\.system|weather_app\.emailer|weather_app\.job)", source, re.M), path.name


def test_an_unexpected_bug_gives_json_not_an_error_page():
    class Broken:
        settings = None

        def handle(self, session_id, message):
            raise RuntimeError("boom")

    out = TestClient(create_app(Broken()), raise_server_exceptions=False).post("/api/chat", json={"message": "hi"})
    assert out.status_code == 500 and out.json() == {"error": "something went wrong on the server"}
