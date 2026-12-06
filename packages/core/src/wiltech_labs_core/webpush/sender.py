"""
Portable push: one call, `send(subscription, message)`, chosen per runtime like the email sender.

A browser that allows notifications subscribes with the app's VAPID public key and hands the app
its subscription (an endpoint at its push service, a public key, a secret). To notify it, the app
POSTs the message, encrypted for that browser and signed with the VAPID private key, to the endpoint
(RFC 8030, 8291, 8292). One HTTPS request per device, so it works in a Worker.

The push service answers 201 when it takes the message, and 404 or 410 when the subscription has
ended (notifications blocked, the app removed, the browser reset): `GONE`, so the app forgets it.
Anything else is `UpstreamError`, worth trying again.
"""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Literal, Mapping, Optional, Protocol
from urllib.parse import urlsplit

import httpx
from starlette.requests import HTTPConnection

from wiltech_labs_core.config import get_config
from wiltech_labs_core.errors import UpstreamError
from wiltech_labs_core.http_transport import default_transport
from wiltech_labs_core.webpush.encryption import (
    AUTH_SECRET_BYTES,
    MAX_PUSH_PAYLOAD_BYTES,
    b64url_decode,
    encrypt_push_payload,
    load_public_key,
)
from wiltech_labs_core.webpush.vapid import VapidKeys, check_subject, vapid_authorization

logger = logging.getLogger(__name__)

SEND_TIMEOUT_SECONDS = 8.0
DEFAULT_TTL_SECONDS = 24 * 60 * 60  # how long the push service keeps it for a phone that is off

# The push services of the browsers people use: Chrome, Edge, Firefox, Safari (macOS and iOS).
# A subscription elsewhere is refused, so an app never POSTs to any URL a user sends it.
PUSH_SERVICE_HOSTS: tuple[str, ...] = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
)

Urgency = Literal["very-low", "low", "normal", "high"]


def is_push_service(endpoint: str, hosts: tuple[str, ...] = PUSH_SERVICE_HOSTS) -> bool:
    """Whether `endpoint` is an https URL at one of `hosts` (or below one)."""
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == known or host.endswith(f".{known}") for known in hosts)


@dataclass(frozen=True)
class PushSubscription:
    """What a browser's `PushSubscription.toJSON()` gives: `endpoint`, `keys.p256dh`, `keys.auth`."""

    endpoint: str
    p256dh: str
    auth: str

    def check(self) -> "PushSubscription":
        """Itself, or ValueError unless it is at a known push service (`is_push_service`) with a
        P-256 public key and a 16-byte secret: check what a browser sends before keeping it."""
        if not is_push_service(self.endpoint):
            raise ValueError("not a known push service's endpoint")
        load_public_key(self.p256dh)
        if len(b64url_decode(self.auth)) != AUTH_SECRET_BYTES:
            raise ValueError("the authentication secret is not 16 bytes")
        return self


@dataclass(frozen=True)
class PushMessage:
    """What a device is sent: `data` as JSON, which the app's service worker reads.

    `ttl_seconds`: how long the push service keeps it for a device that is off (0: now or never).
    `urgency`: how readily a phone wakes for it (RFC 8030 section 5.3). `topic`: a later message
    with the same topic replaces this one while it is still waiting.
    """

    data: Mapping[str, Any]
    ttl_seconds: int = DEFAULT_TTL_SECONDS
    urgency: Urgency = "normal"
    topic: Optional[str] = None

    def payload(self) -> bytes:
        payload = json.dumps(self.data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload) > MAX_PUSH_PAYLOAD_BYTES:
            raise ValueError(f"a push payload is at most {MAX_PUSH_PAYLOAD_BYTES} bytes, not {len(payload)}")
        return payload


class PushResult(str, Enum):
    DELIVERED = "DELIVERED"  # the push service took it, to deliver when the device is reachable
    GONE = "GONE"  # the subscription has ended: forget it


class PushSender(Protocol):
    # The VAPID public key browsers subscribe with; None when push isn't set up.
    public_key: Optional[str]

    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushResult:
        """Hand the message to the device's push service; raise `UpstreamError` if it refuses."""
        ...


class LoggingPushSender:
    """Logs what would have gone out and sends nothing: the default, so a laptop pushes to nobody.
    With a public key, browsers can still subscribe, to try the flow end to end."""

    def __init__(self, public_key: Optional[str] = None) -> None:
        self.public_key = public_key

    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushResult:
        logger.info("Push not sent (PUSH_MODE=log): to=%s data=%s", urlsplit(subscription.endpoint).netloc,
                    json.dumps(message.data, ensure_ascii=False)[:300])
        return PushResult.DELIVERED


class MemoryPushSender:
    """Keeps every message in `sent`, for tests. An endpoint in `gone` answers GONE."""

    def __init__(self, public_key: Optional[str] = "test-public-key") -> None:
        self.public_key = public_key
        self.sent: list[tuple[PushSubscription, PushMessage]] = []
        self.gone: set[str] = set()

    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushResult:
        if subscription.endpoint in self.gone:
            return PushResult.GONE
        message.payload()  # refuses what a push service would
        self.sent.append((subscription, message))
        return PushResult.DELIVERED


class WebPushSender:
    """The real thing: RFC 8291 encryption and RFC 8292 VAPID, one POST per device."""

    def __init__(self, keys: VapidKeys, subject: str, transport: Optional[httpx.AsyncBaseTransport] = None,
                 timeout: float = SEND_TIMEOUT_SECONDS,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.public_key: Optional[str] = keys.public_key
        self._keys = keys
        self._subject = check_subject(subject)
        self._transport = transport
        self._timeout = timeout
        self._clock = clock

    async def send(self, subscription: PushSubscription, message: PushMessage) -> PushResult:
        if not is_push_service(subscription.endpoint):
            raise ValueError("not a known push service's endpoint")
        body = encrypt_push_payload(message.payload(), subscription.p256dh, subscription.auth)
        headers = {
            "Authorization": vapid_authorization(subscription.endpoint, self._keys, self._subject, self._clock()),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(message.ttl_seconds),
            "Urgency": message.urgency,
        }
        if message.topic:
            headers["Topic"] = message.topic
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport or default_transport()) as client:
                response = await client.post(subscription.endpoint, content=body, headers=headers)
        except httpx.HTTPError as error:
            raise UpstreamError(f"The push service could not be reached: {error}") from error
        if 200 <= response.status_code < 300:
            return PushResult.DELIVERED
        if response.status_code in (404, 410):
            return PushResult.GONE
        raise UpstreamError(f"The push service refused the message ({response.status_code}): {response.text[:300]}")


def get_push_sender(connection: HTTPConnection) -> PushSender:
    """
    Select the push sender for the current runtime.

    Modes (`PUSH_MODE`):
    - log (default): log each message, send nothing; browsers may subscribe if `VAPID_PUBLIC_KEY`
      is set
    - webpush: push for real, with `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` (a secret) and
      `VAPID_SUBJECT` (`mailto:` or `https:`, a contact for the push services)

    `connection` is the request, or anything with a `scope` holding the Worker `env` (a cron job's).
    """
    mode = get_config(connection, "PUSH_MODE", "log") or "log"
    public_key = get_config(connection, "VAPID_PUBLIC_KEY") or None
    if mode == "log":
        return LoggingPushSender(public_key)
    if mode == "webpush":
        private_key = get_config(connection, "VAPID_PRIVATE_KEY")
        subject = get_config(connection, "VAPID_SUBJECT")
        if not public_key or not private_key or not subject:
            raise RuntimeError("PUSH_MODE='webpush' needs VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY and VAPID_SUBJECT")
        return WebPushSender(VapidKeys(public_key=public_key, private_key=private_key), subject)
    raise RuntimeError(f"unknown PUSH_MODE: {mode!r}")
