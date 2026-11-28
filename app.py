#!/usr/bin/env python3
"""Minimal SMTP -> Mailgun HTTP relay for Kanidm mail-sender.

Accepts SMTP over implicit TLS with AUTH, then submits messages to the Mailgun
HTTP API. The relay returns 250 only after Mailgun accepts the message.
"""

from __future__ import annotations

import base64
import hmac
import logging
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from email import policy
from email.parser import BytesParser
from typing import Optional

from aiosmtpd.controller import Controller

LOG = logging.getLogger("mailgun-http-smtp")


def require(name: str, default: Optional[str] = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise SystemExit(f"missing required environment variable: {name}")
    return value


DOMAIN = require("MAILGUN_DOMAIN", "src.krea.to")
API_KEY = require("MAILGUN_API_KEY")
API_BASES = [
    item.strip().rstrip("/")
    for item in os.environ.get(
        "MAILGUN_API_BASES",
        "https://api.eu.mailgun.net/v3,https://api.mailgun.net/v3",
    ).split(",")
    if item.strip()
]
if not API_BASES:
    raise SystemExit("MAILGUN_API_BASES must not be empty")

SMTP_USER = require("RELAY_SMTP_USER").encode()
SMTP_PASSWORD = require("RELAY_SMTP_PASSWORD").encode()
TLS_CERT = require("RELAY_TLS_CERT", "/certs/tls.crt")
TLS_KEY = require("RELAY_TLS_KEY", "/certs/tls.key")
BIND_HOST = os.environ.get("BIND_HOST", "0.0.0.0")
BIND_PORT = int(os.environ.get("BIND_PORT", "465"))
MAIL_FROM = os.environ.get("MAIL_FROM_OVERRIDE", "")
TIMEOUT = int(os.environ.get("MAILGUN_TIMEOUT_SECONDS", "20"))


def authenticated(server_name: str, login: bytes, password: bytes) -> bool:
    del server_name
    return hmac.compare_digest(login, SMTP_USER) and hmac.compare_digest(
        password, SMTP_PASSWORD
    )


def extract_body(message) -> tuple[str, Optional[str]]:
    text_parts: list[str] = []
    html_parts: list[str] = []

    parts = message.walk() if message.is_multipart() else [message]
    for part in parts:
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        if content_type not in ("text/plain", "text/html"):
            continue
        try:
            content = part.get_content()
        except Exception:
            continue
        if content_type == "text/plain":
            text_parts.append(content)
        else:
            html_parts.append(content)

    return "\n".join(text_parts), ("\n".join(html_parts) or None)


def submit(fields: list[tuple[str, str]]) -> str:
    body = urllib.parse.urlencode(fields).encode("utf-8")
    token = base64.b64encode(f"api:{API_KEY}".encode()).decode("ascii")
    temporary = False

    for base in API_BASES:
        url = f"{base}/{DOMAIN}/messages"
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Basic {token}",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "kanidm-mailgun-http-smtp/1",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                if 200 <= response.status < 300:
                    LOG.info("Mailgun accepted message via %s", base)
                    return "250 OK"
                LOG.warning("Mailgun returned HTTP %s from %s", response.status, base)
                temporary = response.status >= 500 or response.status == 429
        except urllib.error.HTTPError as exc:
            LOG.warning("Mailgun HTTP error %s from %s", exc.code, base)
            temporary = exc.code >= 500 or exc.code == 429
            try:
                exc.close()
            except Exception:
                pass
        except Exception as exc:
            LOG.warning("Mailgun request failed via %s: %s", base, type(exc).__name__)
            temporary = True

    return "451 Mailgun temporarily unavailable" if temporary else "550 Mailgun rejected message"


class RelayHandler:
    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        del server, session, rcpt_options
        if not address:
            return "550 Bad recipient"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        del server, session

        try:
            message = BytesParser(policy=policy.default).parsebytes(
                envelope.original_content
            )
        except Exception:
            return "500 Cannot parse message"

        recipients = list(envelope.rcpt_tos)
        if not recipients and message.get("To"):
            recipients = [message.get("To")]
        if not recipients:
            return "503 No recipients"

        sender = MAIL_FROM or envelope.mail_from or message.get("From") or ""
        if not sender:
            return "503 No sender"

        subject = str(message.get("Subject") or "(no subject)")
        text, html = extract_body(message)
        if not text and not html:
            text = ""

        fields = [
            ("from", sender),
            ("to", ", ".join(recipients)),
            ("subject", subject),
        ]
        if text:
            fields.append(("text", text))
        if html:
            fields.append(("html", html))
        reply_to = message.get("Reply-To")
        if reply_to:
            fields.append(("h:Reply-To", str(reply_to)))

        return submit(fields)


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(TLS_CERT, TLS_KEY)

    controller = Controller(
        RelayHandler(),
        hostname=BIND_HOST,
        port=BIND_PORT,
        ssl_context=context,
        auth_required=True,
        auth_require_tls=False,
        auth_callback=authenticated,
        data_size_limit=10 * 1024 * 1024,
        enable_SMTPUTF8=True,
    )
    controller.start()
    LOG.info("SMTP relay listening on %s:%s", BIND_HOST, BIND_PORT)

    try:
        while True:
            time.sleep(3600)
    finally:
        controller.stop()


if __name__ == "__main__":
    main()
