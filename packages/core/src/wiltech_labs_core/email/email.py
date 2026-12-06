"""
Portable email: one call, `send(message)`, chosen per runtime like the Database and the FileStore.

A Cloudflare Worker can't open SMTP connections, so the real sender is one HTTPS request to
Resend's API. Everywhere else (uvicorn without a key, tests) the message is logged, or kept in a
list, and nothing leaves the machine.
"""

import logging
from dataclasses import dataclass, field
from typing import Mapping, Optional, Protocol

import httpx
from starlette.requests import HTTPConnection

from wiltech_labs_core.config import get_config
from wiltech_labs_core.errors import UpstreamError
from wiltech_labs_core.http_transport import default_transport

logger = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
SEND_TIMEOUT_SECONDS = 8.0


@dataclass(frozen=True)
class EmailMessage:
    """One email. `html` and `text` say the same thing: clients that don't show HTML show `text`.

    `idempotency_key` makes a retry safe: Resend sends a key it has seen in the last 24 hours only
    once. Use what the email is about (`notification-<id>`), never a fresh value.
    """

    to: tuple[str, ...]
    subject: str
    html: str
    text: str
    reply_to: Optional[str] = None
    tags: Mapping[str, str] = field(default_factory=dict)
    idempotency_key: Optional[str] = None


class EmailSender(Protocol):
    async def send(self, message: EmailMessage) -> None:
        """Hand the message over for delivery; raise `UpstreamError` if the provider refuses it."""
        ...


class LoggingEmailSender:
    """Logs what would have gone out and sends nothing: the default, so a missing key never
    emails anyone from a laptop."""

    async def send(self, message: EmailMessage) -> None:
        logger.info("Email not sent (EMAIL_MODE=log): to=%s subject=%r", ",".join(message.to), message.subject)


class MemoryEmailSender:
    """Keeps every message in `sent`, for tests."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.sent.append(message)


class ResendEmailSender:
    """Resend's HTTP API (https://resend.com/docs/api-reference/emails/send-email). `sender` is
    `Name <address>` on a domain verified at Resend."""

    def __init__(self, api_key: str, sender: str, transport: Optional[httpx.AsyncBaseTransport] = None,
                 timeout: float = SEND_TIMEOUT_SECONDS) -> None:
        self._api_key = api_key
        self._sender = sender
        self._transport = transport
        self._timeout = timeout

    async def send(self, message: EmailMessage) -> None:
        body: dict = {
            "from": self._sender,
            "to": list(message.to),
            "subject": message.subject,
            "html": message.html,
            "text": message.text,
        }
        if message.reply_to:
            body["reply_to"] = message.reply_to
        if message.tags:
            body["tags"] = [{"name": name, "value": value} for name, value in message.tags.items()]
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if message.idempotency_key:
            headers["Idempotency-Key"] = message.idempotency_key
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport or default_transport()) as client:
                response = await client.post(RESEND_URL, json=body, headers=headers)
        except httpx.HTTPError as error:
            raise UpstreamError(f"Resend could not be reached: {error}") from error
        if response.status_code >= 300:
            raise UpstreamError(f"Resend refused the email ({response.status_code}): {response.text[:300]}")


def sender_address(address: str, name: Optional[str]) -> str:
    return f"{name} <{address}>" if name else address


def get_email_sender(connection: HTTPConnection) -> EmailSender:
    """
    Select the email sender for the current runtime.

    Modes (`EMAIL_MODE`):
    - log (default): log each message, send nothing
    - resend: Resend's API, with `RESEND_API_KEY` (a secret) from `EMAIL_FROM`, named
      `EMAIL_FROM_NAME` if set

    `connection` is the request, or anything with a `scope` holding the Worker `env` (a cron job's).
    """
    mode = get_config(connection, "EMAIL_MODE", "log") or "log"
    if mode == "log":
        return LoggingEmailSender()
    if mode == "resend":
        api_key = get_config(connection, "RESEND_API_KEY")
        address = get_config(connection, "EMAIL_FROM")
        if not api_key or not address:
            raise RuntimeError("EMAIL_MODE='resend' needs RESEND_API_KEY and EMAIL_FROM")
        return ResendEmailSender(api_key, sender_address(address, get_config(connection, "EMAIL_FROM_NAME")))
    raise RuntimeError(f"unknown EMAIL_MODE: {mode!r}")
