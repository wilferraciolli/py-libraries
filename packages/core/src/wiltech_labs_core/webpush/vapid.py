"""
VAPID (RFC 8292): a push service takes a message only when it is signed with the key the browser
subscribed with (`applicationServerKey`), so nobody else can push to an app's subscribers, even
knowing their endpoints.

The keys are one P-256 pair per app: the public one goes to the browser when it subscribes, and the
private one is a secret. Changing them leaves every existing subscription unusable, so keep them.
The signature is a JWT (ES256) naming the push service's origin, an expiry within 24 hours, and a
contact for the push service's operator (`mailto:` or `https:`).
"""

import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional
from urllib.parse import urlsplit

from wiltech_labs_core.webpush.encryption import (
    b64url_decode,
    b64url_encode,
    load_private_key,
    load_public_key,
    new_private_key,
    private_key_bytes,
    public_key_bytes,
)

# RFC 8292 section 2: at most 24 hours ahead. Twelve leaves room for a slow clock.
DEFAULT_EXPIRY = timedelta(hours=12)
MAX_EXPIRY = timedelta(hours=24)
_HEADER = {"typ": "JWT", "alg": "ES256"}


@dataclass(frozen=True)
class VapidKeys:
    """`public_key` is what the browser subscribes with; `private_key` signs and is a secret. Both
    base64url: the public key as its 65-byte uncompressed point, the private key as its 32 bytes."""

    public_key: str
    private_key: str

    def __post_init__(self) -> None:
        derived = public_key_bytes(load_private_key(self.private_key).public_key())
        if derived != b64url_decode(self.public_key):
            raise ValueError("the VAPID public key is not the private key's")


def generate_vapid_keys() -> VapidKeys:
    """A new pair, once per app: store the private key as a secret and never change it."""
    key = new_private_key()
    return VapidKeys(public_key=b64url_encode(public_key_bytes(key.public_key())),
                     private_key=b64url_encode(private_key_bytes(key)))


def push_service_origin(endpoint: str) -> str:
    """`https://host[:port]` of a subscription's endpoint: the JWT's audience."""
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("a push endpoint is an https URL")
    return f"{parts.scheme}://{parts.netloc}"


def check_subject(subject: str) -> str:
    """The contact the push service's operator may use: `mailto:` or an `https:` URL (Apple
    refuses anything else)."""
    if not (subject.startswith("mailto:") or subject.startswith("https://")):
        raise ValueError("the VAPID subject is a mailto: address or an https:// URL")
    return subject


def _segment(value: dict[str, Any]) -> str:
    return b64url_encode(json.dumps(value, separators=(",", ":")).encode("utf-8"))


def vapid_authorization(endpoint: str, keys: VapidKeys, subject: str, now: Optional[datetime] = None,
                        expires_in: timedelta = DEFAULT_EXPIRY) -> str:
    """The `Authorization` header for a push to `endpoint`: `vapid t=<JWT>, k=<public key>`."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    if expires_in > MAX_EXPIRY:
        raise ValueError("a VAPID signature expires within 24 hours")
    issued = now.timestamp() if now is not None else time.time()
    claims = {"aud": push_service_origin(endpoint), "exp": int(issued + expires_in.total_seconds()),
              "sub": check_subject(subject)}
    signing_input = f"{_segment(_HEADER)}.{_segment(claims)}"
    der = load_private_key(keys.private_key).sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)  # a JWT carries the raw r and s, 32 bytes each
    signature = b64url_encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={signing_input}.{signature}, k={keys.public_key}"


def read_vapid_authorization(header: str, public_key: str) -> dict[str, Any]:
    """The claims of a `vapid` Authorization header, once its signature is checked against
    `public_key`, as a push service would: for tests. ValueError when it doesn't verify."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    if not header.startswith("vapid "):
        raise ValueError("not a vapid Authorization header")
    fields = dict(part.strip().split("=", 1) for part in header[len("vapid "):].split(","))
    if fields.get("k") != public_key:
        raise ValueError("signed with another key")
    head, body, signature = fields["t"].split(".")
    raw = b64url_decode(signature)
    if len(raw) != 64:
        raise ValueError("not an ES256 signature")
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    try:
        load_public_key(public_key).verify(der, f"{head}.{body}".encode("ascii"), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as error:
        raise ValueError("the signature does not verify") from error
    if json.loads(b64url_decode(head)) != _HEADER:
        raise ValueError("not an ES256 JWT")
    return json.loads(b64url_decode(body))
