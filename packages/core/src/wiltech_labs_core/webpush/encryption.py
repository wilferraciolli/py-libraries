"""
Message encryption for Web Push (RFC 8291), so a push service carries what only the browser that
subscribed can read.

The browser gives its public key (`p256dh`) and an authentication secret (`auth`) when it
subscribes. Each message is encrypted with `aes128gcm` (RFC 8188) under a key agreed between a
one-off key pair of ours and the browser's, mixed with that secret. It is one record: push services
take at most 4096 bytes, so a payload is at most `MAX_PUSH_PAYLOAD_BYTES`.

`cryptography` (the `webpush` extra) is imported when a message is encrypted, never on import, so an
app without push loads this package without it. Pyodide ships it, so it runs in a Python Worker.
"""

import base64
import hashlib
import hmac
import os
import struct
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional, Union

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePrivateKey, EllipticCurvePublicKey

RECORD_SIZE = 4096
SALT_BYTES = 16
KEY_BYTES = 65  # an uncompressed P-256 point
HEADER_BYTES = SALT_BYTES + 4 + 1 + KEY_BYTES  # salt, record size, key id length, our public key
TAG_BYTES = 16
AUTH_SECRET_BYTES = 16
# What fits in the 4096 bytes a push service takes, after the header, the tag and the delimiter.
MAX_PUSH_PAYLOAD_BYTES = RECORD_SIZE - HEADER_BYTES - TAG_BYTES - 1

_KEY_INFO = b"WebPush: info\x00"
_CEK_INFO = b"Content-Encoding: aes128gcm\x00"
_NONCE_INFO = b"Content-Encoding: nonce\x00"
_LAST_RECORD = b"\x02"

Key = Union[str, bytes]  # base64url text, as a browser gives it, or the raw bytes


def b64url_encode(value: bytes) -> str:
    """Base64url without padding, as browsers and RFC 8291/8292 write keys."""
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    """Base64url with or without its padding."""
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _raw(value: Key) -> bytes:
    return b64url_decode(value) if isinstance(value, str) else value


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def public_key_bytes(key: "EllipticCurvePublicKey") -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def load_public_key(value: Key) -> "EllipticCurvePublicKey":
    """A P-256 public key from its uncompressed point; ValueError when it isn't one."""
    from cryptography.hazmat.primitives.asymmetric import ec

    raw = _raw(value)
    if len(raw) != KEY_BYTES or raw[0] != 0x04:
        raise ValueError("not an uncompressed P-256 public key")
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def load_private_key(value: Key) -> "EllipticCurvePrivateKey":
    """A P-256 private key from its 32-byte private value."""
    from cryptography.hazmat.primitives.asymmetric import ec

    raw = _raw(value)
    if len(raw) != 32:
        raise ValueError("not a 32-byte P-256 private key")
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def new_private_key() -> "EllipticCurvePrivateKey":
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.generate_private_key(ec.SECP256R1())


def private_key_bytes(key: "EllipticCurvePrivateKey") -> bytes:
    return key.private_numbers().private_value.to_bytes(32, "big")


def _content_keys(ecdh_secret: bytes, auth_secret: bytes, ua_public: bytes, as_public: bytes,
                  salt: bytes) -> tuple[bytes, bytes]:
    """RFC 8291 section 3.4 and RFC 8188 section 2.2: the content encryption key and the nonce.
    Every HKDF here asks for at most one SHA-256 block, so each expand is a single HMAC."""
    prk_key = _hmac(auth_secret, ecdh_secret)
    ikm = _hmac(prk_key, _KEY_INFO + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    return _hmac(prk, _CEK_INFO + b"\x01")[:16], _hmac(prk, _NONCE_INFO + b"\x01")[:12]


def encrypt_push_payload(payload: bytes, p256dh: Key, auth: Key, *, salt: Optional[bytes] = None,
            private_key: Optional["EllipticCurvePrivateKey"] = None) -> bytes:
    """The body of a push request: `payload` encrypted for the browser that gave `p256dh` and `auth`.

    `salt` and `private_key` are fresh for every message unless given (tests pin them to check
    against RFC 8291's example); never reuse them for real messages.
    """
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(payload) > MAX_PUSH_PAYLOAD_BYTES:
        raise ValueError(f"a push payload is at most {MAX_PUSH_PAYLOAD_BYTES} bytes, not {len(payload)}")
    auth_secret = _raw(auth)
    if len(auth_secret) != AUTH_SECRET_BYTES:
        raise ValueError("the authentication secret is not 16 bytes")
    ua_key = load_public_key(p256dh)
    ua_public = public_key_bytes(ua_key)
    private_key = private_key or new_private_key()
    as_public = public_key_bytes(private_key.public_key())
    salt = salt if salt is not None else os.urandom(SALT_BYTES)
    if len(salt) != SALT_BYTES:
        raise ValueError("the salt is not 16 bytes")

    cek, nonce = _content_keys(private_key.exchange(ec.ECDH(), ua_key), auth_secret, ua_public, as_public, salt)
    ciphertext = AESGCM(cek).encrypt(nonce, payload + _LAST_RECORD, None)
    return salt + struct.pack("!IB", RECORD_SIZE, len(as_public)) + as_public + ciphertext


def decrypt_push_payload(body: bytes, private_key: "EllipticCurvePrivateKey", auth: Key) -> bytes:
    """What the browser does with `encrypt_push_payload`'s body: for tests, and for checking a message by hand."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(body) < HEADER_BYTES + TAG_BYTES:
        raise ValueError("too short to be an aes128gcm message")
    salt = body[:SALT_BYTES]
    record_size, key_length = struct.unpack("!IB", body[SALT_BYTES:SALT_BYTES + 5])
    start = SALT_BYTES + 5
    as_public = body[start:start + key_length]
    ciphertext = body[start + key_length:]
    if len(ciphertext) > record_size:
        raise ValueError("more than one record")
    ua_public = public_key_bytes(private_key.public_key())
    ecdh_secret = private_key.exchange(ec.ECDH(), load_public_key(as_public))
    cek, nonce = _content_keys(ecdh_secret, _raw(auth), ua_public, as_public, salt)
    padded = AESGCM(cek).decrypt(nonce, ciphertext, None).rstrip(b"\x00")
    if not padded.endswith(_LAST_RECORD):
        raise ValueError("the record has no last-record delimiter")
    return padded[:-1]


@dataclass(frozen=True)
class BrowserKeys:
    """What a browser keeps when it subscribes (its key pair and secret), all base64url: for tests
    that read what an app pushed, as the browser would."""

    private_key: str
    p256dh: str
    auth: str

    def read(self, body: bytes) -> bytes:
        return decrypt_push_payload(body, load_private_key(self.private_key), self.auth)


def new_browser_keys() -> BrowserKeys:
    key = new_private_key()
    return BrowserKeys(private_key=b64url_encode(private_key_bytes(key)),
                       p256dh=b64url_encode(public_key_bytes(key.public_key())),
                       auth=b64url_encode(os.urandom(AUTH_SECRET_BYTES)))
