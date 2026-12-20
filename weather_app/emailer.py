"""Send an HTML email over SMTP.

The same code talks to Mailpit (local, no auth, no TLS) and Gmail
(smtp.gmail.com:587, STARTTLS, app password): only the SMTP_* variables change.
Port 465 (implicit TLS) is not supported on purpose; use 587 + STARTTLS.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import time as _time
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from typing import Callable, Mapping, Optional

from .config import SmtpConfig, load_settings, validate_email_address

log = logging.getLogger(__name__)

SMTP_TIMEOUT_S = 20
CONNECT_ATTEMPTS = 3
BACKOFF_S = 2.0  # waits 2 s, then 4 s


class EmailError(RuntimeError):
    """The message could not be sent. Messages never contain the password."""


def build_message(
    smtp: SmtpConfig,
    to: str,
    subject: str,
    html: str,
    text: Optional[str] = None,
    inline_images: Optional[Mapping[str, bytes]] = None,
) -> EmailMessage:
    """multipart/alternative (text, then html); the images hang off the html part."""
    to = validate_email_address(to)
    if "\r" in subject or "\n" in subject:  # header injection: a newline starts a new header
        raise ValueError("subject must be a single line")

    msg = EmailMessage(policy=SMTP_POLICY)  # SMTP policy: 7-bit safe encoding of non-ASCII text
    msg["From"] = smtp.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text or "This message is HTML. Please view it in an HTML-capable mail client.")
    msg.add_alternative(html, subtype="html")
    html_part = msg.get_payload()[1]
    for cid, png in (inline_images or {}).items():
        html_part.add_related(png, "image", "png", cid=f"<{cid}>", filename=f"{cid.split('@')[0]}.png", disposition="inline")
    return msg


def _connect(smtp: SmtpConfig) -> smtplib.SMTP:
    server = smtplib.SMTP(smtp.host, smtp.port, timeout=SMTP_TIMEOUT_S)
    try:
        if smtp.starttls:
            server.starttls(context=ssl.create_default_context())  # verifies the certificate
        if smtp.user:
            server.login(smtp.user, smtp.password)
    except Exception:
        server.close()
        raise
    return server


def _connect_with_retry(smtp: SmtpConfig, sleep: Callable) -> smtplib.SMTP:
    """Retry only the connection phase.

    Nothing has been sent yet, so trying again cannot produce a duplicate.
    A wrong password is NOT retried: it will not get better, and repeated
    failures can get the account locked.
    """
    for attempt in range(1, CONNECT_ATTEMPTS + 1):
        try:
            return _connect(smtp)
        except smtplib.SMTPAuthenticationError:
            raise EmailError("SMTP login was rejected: check SMTP_USER / SMTP_PASSWORD "
                             "(Gmail needs an app password, not the account password)") from None
        except (OSError, smtplib.SMTPException) as exc:  # refused, unreachable, timeout, dropped
            if attempt == CONNECT_ATTEMPTS:
                raise EmailError(f"could not connect to SMTP server {smtp.host}:{smtp.port} "
                                 f"after {CONNECT_ATTEMPTS} attempts ({type(exc).__name__})") from None
            sleep(BACKOFF_S * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def send_email(
    to: str,
    subject: str,
    html: str,
    text: Optional[str] = None,
    inline_images: Optional[Mapping[str, bytes]] = None,
    *,
    smtp: Optional[SmtpConfig] = None,
    sleep: Callable = _time.sleep,
) -> None:
    """Send one email. inline_images maps Content-ID (without <>) to PNG bytes;
    reference them in the HTML as <img src="cid:the-id">. smtp defaults to the
    SMTP_* environment variables. Raises EmailError (or ValueError / ConfigError
    for bad input)."""
    smtp = smtp or load_settings().smtp
    msg = build_message(smtp, to, subject, html, text, inline_images)

    server = _connect_with_retry(smtp, sleep)
    try:
        # One attempt. If this fails midway the server may or may not have accepted
        # the message, so a blind retry here could deliver it twice. The caller
        # decides: the scheduler tries again later (see its docstring).
        server.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailError(f"sending failed ({type(exc).__name__}: {exc}); the message may or may not have been delivered") from None
    finally:
        try:
            server.quit()
        except (OSError, smtplib.SMTPException):
            server.close()
    log.info("email sent to %s via %s:%s", msg["To"], smtp.host, smtp.port)
