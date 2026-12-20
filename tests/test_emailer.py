import smtplib

import pytest

from weather_app import emailer
from weather_app.config import ConfigError, load_settings
from weather_app.emailer import EmailError, build_message, send_email

SMTP = load_settings({"SMTP_HOST": "mailpit"}).smtp
PNG = b"\x89PNG\r\n\x1a\nfake"


def test_message_has_text_html_and_inline_image_with_matching_cid():
    msg = build_message(SMTP, "to@example.com", "Hi \u00b0C", '<img src="cid:a@x">', "plain", {"a@x": PNG})
    assert msg["To"] == "to@example.com" and msg["From"] == "weather@example.com"
    assert msg.get_content_type() == "multipart/alternative"
    text, html = msg.get_payload()
    assert text.get_content_type() == "text/plain" and html.get_content_type() == "multipart/related"
    body, image = html.get_payload()
    assert body.get_content_type() == "text/html"
    assert image.get_content_type() == "image/png" and image["Content-ID"] == "<a@x>"
    assert image.get_content_disposition() == "inline"
    msg.as_bytes().decode("ascii")  # 7-bit safe despite the degree sign


@pytest.mark.parametrize("bad", ["a@b.com\nBcc: evil@x.com", "a@b.com,c@d.com", "no-at-sign", "", "Name <a@b.com>"])
def test_bad_recipients_are_rejected(bad):
    with pytest.raises(ConfigError):
        build_message(SMTP, bad, "s", "<p>x</p>")


def test_newline_in_subject_is_rejected():
    with pytest.raises(ValueError):
        build_message(SMTP, "a@b.com", "ok\r\nBcc: evil@x.com", "<p>x</p>")


class FakeServer:
    def __init__(self, fail_send=False):
        self.sent, self.fail_send, self.closed = [], fail_send, False

    def send_message(self, msg):
        if self.fail_send:
            raise smtplib.SMTPServerDisconnected("dropped mid-send")
        self.sent.append(msg)

    def quit(self):
        self.closed = True

    def close(self):
        self.closed = True


def patch_connect(monkeypatch, outcomes):
    """Each call to _connect pops the next outcome: an exception to raise or a server to return."""
    calls = []

    def fake(smtp):
        calls.append(1)
        out = outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(emailer, "_connect", fake)
    return calls


def test_connection_failures_are_retried_then_sent_once(monkeypatch):
    server = FakeServer()
    calls = patch_connect(monkeypatch, [ConnectionRefusedError(), OSError("unreachable"), server])
    sleeps = []
    send_email("a@b.com", "s", "<p>x</p>", smtp=SMTP, sleep=sleeps.append)
    assert len(calls) == 3 and len(server.sent) == 1 and sleeps == [2.0, 4.0]


def test_gives_up_after_three_connection_attempts(monkeypatch):
    calls = patch_connect(monkeypatch, [OSError("a"), OSError("b"), OSError("c")])
    with pytest.raises(EmailError, match="3 attempts"):
        send_email("a@b.com", "s", "<p>x</p>", smtp=SMTP, sleep=lambda _: None)
    assert len(calls) == 3


def test_wrong_password_is_not_retried_and_message_has_no_secret(monkeypatch):
    calls = patch_connect(monkeypatch, [smtplib.SMTPAuthenticationError(535, b"bad hunter2")])
    with pytest.raises(EmailError, match="app password") as err:
        send_email("a@b.com", "s", "<p>x</p>", smtp=SMTP, sleep=lambda _: None)
    assert len(calls) == 1 and "hunter2" not in str(err.value)


def test_failure_while_sending_is_not_retried(monkeypatch):
    server = FakeServer(fail_send=True)
    calls = patch_connect(monkeypatch, [server, FakeServer()])
    with pytest.raises(EmailError, match="may or may not have been delivered"):
        send_email("a@b.com", "s", "<p>x</p>", smtp=SMTP, sleep=lambda _: None)
    assert len(calls) == 1 and server.closed
