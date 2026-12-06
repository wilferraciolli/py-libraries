"""
Cloudflare Turnstile: was a form sent by a person? The page shows Turnstile's widget, which hands it
a token; the server asks Cloudflare once whether the token is good (siteverify), before acting on
the form. A token is good once, for five minutes.

`get_turnstile(connection)` picks the check for the runtime: Cloudflare's when
`TURNSTILE_SECRET_KEY` (a secret) is set, else one that lets every form through, so an app runs on a
laptop and in tests without a widget. Cloudflare's check fails closed: when siteverify can't be
reached, the form is refused and the person tries again.
"""

import logging
from dataclasses import dataclass
from typing import Optional, Protocol

import httpx
from starlette.requests import HTTPConnection

from wiltech_labs_core.config import get_config
from wiltech_labs_core.http_transport import default_transport

logger = logging.getLogger(__name__)

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
VERIFY_TIMEOUT_SECONDS = 8.0
MAX_TOKEN_LENGTH = 2048  # Cloudflare's own limit; a longer one is refused without asking


@dataclass(frozen=True)
class TurnstileResult:
    """Cloudflare's answer. `error_codes` are siteverify's (`invalid-input-response`,
    `timeout-or-duplicate`, ...), plus `unreachable` and `action-mismatch` from here."""

    success: bool
    error_codes: tuple[str, ...] = ()
    hostname: Optional[str] = None
    action: Optional[str] = None


class Turnstile(Protocol):
    enabled: bool  # False: nothing is checked (no secret set), so a page needn't show the widget

    async def verify(self, token: Optional[str], remote_ip: Optional[str] = None,
                     action: Optional[str] = None) -> TurnstileResult:
        """Whether `token` (the widget's `cf-turnstile-response`) came from a person, on this
        `action` when given (the widget's `data-action`)."""
        ...


class OpenTurnstile:
    """No secret set: every form passes (local development, tests)."""

    enabled = False

    async def verify(self, token: Optional[str], remote_ip: Optional[str] = None,
                     action: Optional[str] = None) -> TurnstileResult:
        return TurnstileResult(success=True)


class CloudflareTurnstile:
    """Turnstile's siteverify (https://developers.cloudflare.com/turnstile/get-started/server-side-validation/)."""

    enabled = True

    def __init__(self, secret_key: str, transport: Optional[httpx.AsyncBaseTransport] = None,
                 timeout: float = VERIFY_TIMEOUT_SECONDS) -> None:
        self._secret_key = secret_key
        self._transport = transport
        self._timeout = timeout

    async def verify(self, token: Optional[str], remote_ip: Optional[str] = None,
                     action: Optional[str] = None) -> TurnstileResult:
        if not token:
            return TurnstileResult(success=False, error_codes=("missing-input-response",))
        if len(token) > MAX_TOKEN_LENGTH:
            return TurnstileResult(success=False, error_codes=("invalid-input-response",))
        form = {"secret": self._secret_key, "response": token}
        if remote_ip:
            form["remoteip"] = remote_ip
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport or default_transport()) as client:
                response = await client.post(TURNSTILE_VERIFY_URL, data=form)
            body = response.json() if response.status_code < 300 else None
        except (httpx.HTTPError, ValueError) as error:
            logger.warning("Turnstile could not be reached: %s", error)
            return TurnstileResult(success=False, error_codes=("unreachable",))
        if not isinstance(body, dict):
            logger.warning("Turnstile answered %s", response.status_code)
            return TurnstileResult(success=False, error_codes=("unreachable",))
        result = TurnstileResult(
            success=body.get("success") is True,
            error_codes=tuple(str(code) for code in body.get("error-codes") or ()),
            hostname=body.get("hostname"),
            action=body.get("action"),
        )
        if result.success and action is not None and result.action != action:
            return TurnstileResult(success=False, error_codes=("action-mismatch",), hostname=result.hostname,
                                   action=result.action)
        return result


def get_turnstile(connection: HTTPConnection) -> Turnstile:
    """Cloudflare's check with `TURNSTILE_SECRET_KEY` set, else `OpenTurnstile`."""
    secret = get_config(connection, "TURNSTILE_SECRET_KEY")
    return CloudflareTurnstile(secret) if secret else OpenTurnstile()


def client_ip(connection: HTTPConnection) -> Optional[str]:
    """The visitor's address as Cloudflare saw it (`CF-Connecting-IP`), for siteverify's
    `remoteip`; None off Cloudflare."""
    return connection.headers.get("CF-Connecting-IP") or None
