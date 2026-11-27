"""Gmail (IMAP/SMTP) and WhatsApp bridge connectors.

Credentials come from .env — GMAIL_USER / GMAIL_APP_PASSWORD are already set on
this machine. WhatsApp talks to the Electron Baileys bridge over loopback.
"""

from __future__ import annotations

import email
import imaplib
import json
import os
import smtplib
import urllib.request
from email.header import decode_header
from email.mime.text import MIMEText
from typing import Any, Dict, List

from config import settings

IMAP_HOST = os.environ.get("IMAP_HOST", "imap.gmail.com")
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
MAIL_USER = os.environ.get("GMAIL_USER", "")
MAIL_PASS = os.environ.get("GMAIL_APP_PASSWORD", "")
WHATSAPP_BRIDGE = os.environ.get("WHATSAPP_BRIDGE", "http://127.0.0.1:8010")

# IMAP/SMTP are raw TCP, so an HTTP proxy cannot carry them. On networks where
# Gmail is only reachable through Clash, route them over SOCKS5 instead.
_MAIL_PROXY = os.environ.get("MAIL_PROXY", "127.0.0.1:7897")


def _proxy_parts() -> tuple[str, int] | None:
    try:
        host, port = _MAIL_PROXY.split(":")
        return host, int(port)
    except (ValueError, AttributeError):
        return None


def _socks_socket():
    """Return a SOCKS5 socket factory, or None when PySocks is unavailable."""
    parts = _proxy_parts()
    if parts is None:
        return None
    try:
        import socks
    except ImportError:
        return None
    host, port = parts
    sock = socks.socksocket()
    sock.set_proxy(socks.SOCKS5, host, port)
    sock.settimeout(25)
    return sock


class _ProxiedIMAP4_SSL(imaplib.IMAP4_SSL):
    """IMAP4_SSL that opens its TCP connection through SOCKS5."""

    def open(self, host: str = "", port: int = 993, timeout=None):  # type: ignore[override]
        proxy_sock = _socks_socket()
        if proxy_sock is None:
            return super().open(host, port, timeout)

        self.host = host or self.host
        self.port = port or self.port
        proxy_sock.connect((self.host, self.port))
        self.sock = proxy_sock
        self.sock = self._create_socket(timeout)  # TLS wrap
        self.file = self.sock.makefile("rb")


class _ProxiedSMTP_SSL(smtplib.SMTP_SSL):
    """SMTP_SSL that opens its TCP connection through SOCKS5."""

    def _get_socket(self, host, port, timeout):  # type: ignore[override]
        proxy_sock = _socks_socket()
        if proxy_sock is None:
            return super()._get_socket(host, port, timeout)
        if timeout is not None and not timeout:
            raise ValueError("Non-blocking socket (timeout=0) is not supported")
        proxy_sock.connect((host, port))
        return self.context.wrap_socket(proxy_sock, server_hostname=host)


def _decode(value: str | None) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    out = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(charset or "utf-8", errors="ignore"))
        else:
            out.append(chunk)
    return "".join(out)


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------


def email_available() -> bool:
    return bool(MAIL_USER and MAIL_PASS)


def email_list(limit: int = 10, unread_only: bool = False) -> str:
    if not email_available():
        return "email not configured (set GMAIL_USER / GMAIL_APP_PASSWORD in .env)"
    try:
        conn = _ProxiedIMAP4_SSL(IMAP_HOST)
        conn.login(MAIL_USER, MAIL_PASS)
        conn.select("INBOX", readonly=True)
        criteria = "(UNSEEN)" if unread_only else "ALL"
        status, data = conn.search(None, criteria)
        if status != "OK":
            return "could not search the mailbox"
        ids = data[0].split()[-int(limit):]
        rows: List[str] = []
        for msg_id in reversed(ids):
            _, payload = conn.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            raw = payload[0][1] if payload and payload[0] else b""
            msg = email.message_from_bytes(raw)
            rows.append(
                f"- From: {_decode(msg.get('From'))}\n"
                f"  Subject: {_decode(msg.get('Subject'))}\n"
                f"  Date: {_decode(msg.get('Date'))}"
            )
        conn.logout()
        return "\n".join(rows) or "inbox is empty"
    except Exception as exc:  # noqa: BLE001
        return f"email error: {exc}"


def email_read(index: int = 1) -> str:
    """Read the body of the Nth most recent message (1 = newest)."""
    if not email_available():
        return "email not configured"
    try:
        conn = _ProxiedIMAP4_SSL(IMAP_HOST)
        conn.login(MAIL_USER, MAIL_PASS)
        conn.select("INBOX", readonly=True)
        _, data = conn.search(None, "ALL")
        ids = data[0].split()
        if not ids:
            return "inbox is empty"
        target = ids[-max(1, min(index, len(ids)))]
        _, payload = conn.fetch(target, "(RFC822)")
        msg = email.message_from_bytes(payload[0][1])
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    body = part.get_payload(decode=True).decode(
                        part.get_content_charset() or "utf-8", errors="ignore"
                    )
                    break
        else:
            body = msg.get_payload(decode=True).decode(
                msg.get_content_charset() or "utf-8", errors="ignore"
            )
        conn.logout()
        return (
            f"From: {_decode(msg.get('From'))}\n"
            f"Subject: {_decode(msg.get('Subject'))}\n"
            f"Date: {_decode(msg.get('Date'))}\n\n{body[:4000]}"
        )
    except Exception as exc:  # noqa: BLE001
        return f"email error: {exc}"


def email_send(to: str, subject: str, body: str) -> str:
    if not email_available():
        return "email not configured"
    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = MAIL_USER
        msg["To"] = to
        with _ProxiedSMTP_SSL(SMTP_HOST, 465, timeout=30) as server:
            server.login(MAIL_USER, MAIL_PASS)
            server.sendmail(MAIL_USER, [to], msg.as_string())
        return f"email sent to {to}"
    except Exception as exc:  # noqa: BLE001
        return f"email send failed: {exc}"


# ---------------------------------------------------------------------------
# WhatsApp (via the Electron Baileys bridge)
# ---------------------------------------------------------------------------


def _bridge(path: str, payload: Dict[str, Any] | None = None, timeout: int = 15) -> Dict[str, Any]:
    url = f"{WHATSAPP_BRIDGE}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "ignore"))


def whatsapp_status() -> str:
    try:
        data = _bridge("/status", timeout=5)
        return f"whatsapp: {data.get('status')}"
    except Exception as exc:  # noqa: BLE001
        return f"whatsapp bridge unavailable: {exc}"


def whatsapp_read(limit: int = 10) -> str:
    try:
        data = _bridge("/status", timeout=5)
    except Exception as exc:  # noqa: BLE001
        return f"whatsapp bridge unavailable: {exc}"
    messages = data.get("messages") or []
    if not messages:
        return f"no new messages (status: {data.get('status')})"
    rows = [f"- {m.get('from')}: {m.get('text')}" for m in messages[-int(limit):]]
    return "\n".join(rows)


def whatsapp_send(to: str, text: str) -> str:
    try:
        result = _bridge("/send", {"to": to, "text": text})
        return "whatsapp message sent" if result.get("ok") else f"send failed: {result}"
    except Exception as exc:  # noqa: BLE001
        return f"whatsapp bridge unavailable: {exc}"
