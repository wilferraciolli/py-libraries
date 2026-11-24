"""Web Push: the encryption matches RFC 8291's worked example byte for byte, the VAPID signature
verifies with the public key, and a push service's answers become DELIVERED, GONE or an error."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

from wiltech_labs_core import (
    LoggingPushSender,
    MemoryPushSender,
    PushMessage,
    PushResult,
    PushSubscription,
    UpstreamError,
    VapidKeys,
    WebPushSender,
    decrypt_push_payload,
    encrypt_push_payload,
    generate_vapid_keys,
    get_push_sender,
    is_push_service,
    new_browser_keys,
    read_vapid_authorization,
    vapid_authorization,
)
from wiltech_labs_core.webpush.encryption import (
    MAX_PUSH_PAYLOAD_BYTES,
    _content_keys,
    b64url_decode,
    b64url_encode,
    load_private_key,
    load_public_key,
)

pytestmark = pytest.mark.anyio

# RFC 8291 Appendix A.
PLAINTEXT = b64url_decode("V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24")
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
AS_PUBLIC = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
SALT = b64url_decode("DGv6ra1nlYgDCS1FRnbzlw")
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
ECDH_SECRET = "kyrL1jIIOHEzg3sM2ZWRHDRB62YACZhhSlknJ672kSs"
CEK = "oIhVW04MRdy2XN9CiKLxTg"
NONCE = "4h_95klXJ5E_qnoN"
HEADER = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8w"
          "EqKK6PBru3jl7A8")
CIPHERTEXT = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"

ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"
SUBJECT = "mailto:support@example.com"
NOW = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_the_rfc_8291_example_encrypts_to_the_same_bytes():
    from cryptography.hazmat.primitives.asymmetric import ec

    ecdh = load_private_key(AS_PRIVATE).exchange(ec.ECDH(), load_public_key(UA_PUBLIC))
    assert b64url_encode(ecdh) == ECDH_SECRET
    cek, nonce = _content_keys(ecdh, b64url_decode(AUTH), b64url_decode(UA_PUBLIC), b64url_decode(AS_PUBLIC), SALT)
    assert (b64url_encode(cek), b64url_encode(nonce)) == (CEK, NONCE)

    body = encrypt_push_payload(PLAINTEXT, UA_PUBLIC, AUTH, salt=SALT, private_key=load_private_key(AS_PRIVATE))
    assert body == b64url_decode(HEADER) + b64url_decode(CIPHERTEXT)
    assert decrypt_push_payload(body, load_private_key(UA_PRIVATE), AUTH) == PLAINTEXT


def test_every_message_has_its_own_key_and_reads_back():
    browser = new_browser_keys()
    first = encrypt_push_payload(b'{"title":"Hi"}', browser.p256dh, browser.auth)
    second = encrypt_push_payload(b'{"title":"Hi"}', browser.p256dh, browser.auth)
    assert first[:86] != second[:86]  # a fresh salt and key pair each time
    assert browser.read(first) == browser.read(second) == b'{"title":"Hi"}'
    with pytest.raises(Exception):
        new_browser_keys().read(first)  # nobody else can


def test_what_does_not_fit_or_is_not_a_key_is_refused():
    browser = new_browser_keys()
    assert len(encrypt_push_payload(b"x" * MAX_PUSH_PAYLOAD_BYTES, browser.p256dh, browser.auth)) == 4096
    with pytest.raises(ValueError):
        encrypt_push_payload(b"x" * (MAX_PUSH_PAYLOAD_BYTES + 1), browser.p256dh, browser.auth)
    with pytest.raises(ValueError):
        encrypt_push_payload(b"x", browser.p256dh[:-4], browser.auth)
    with pytest.raises(ValueError):
        encrypt_push_payload(b"x", browser.p256dh, "c2hvcnQ")
    with pytest.raises(ValueError):
        PushMessage({"body": "x" * 4000}).payload()


def test_a_vapid_signature_names_the_push_service_and_verifies():
    keys = generate_vapid_keys()
    header = vapid_authorization(ENDPOINT, keys, SUBJECT, NOW)
    assert header.startswith("vapid t=") and header.endswith(f", k={keys.public_key}")
    claims = read_vapid_authorization(header, keys.public_key)
    assert claims == {"aud": "https://fcm.googleapis.com", "exp": int(NOW.timestamp()) + 12 * 3600, "sub": SUBJECT}
    with pytest.raises(ValueError):
        read_vapid_authorization(header, generate_vapid_keys().public_key)
    with pytest.raises(ValueError):
        vapid_authorization(ENDPOINT, keys, "support@example.com", NOW)  # neither mailto: nor https:
    with pytest.raises(ValueError):
        VapidKeys(public_key=keys.public_key, private_key=generate_vapid_keys().private_key)  # not a pair


def test_only_the_known_push_services_are_sent_to():
    for endpoint in (
        ENDPOINT,
        "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
        "https://web.push.apple.com/QGuQyavXutnMH",
        "https://wns2-par02p.notify.windows.com/w/?token=BQYAAA",
    ):
        assert is_push_service(endpoint), endpoint
    for endpoint in (
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://evil.example/fcm.googleapis.com",
        "https://fcm.googleapis.com.evil.example/x",
        "https://notapple-push.apple.com.example/x",
        "not a url",
    ):
        assert not is_push_service(endpoint), endpoint


def test_a_subscription_is_checked_before_it_is_kept():
    browser = new_browser_keys()
    good = PushSubscription(endpoint=ENDPOINT, p256dh=browser.p256dh, auth=browser.auth)
    assert good.check() is good
    for bad in (
        PushSubscription(endpoint="https://evil.example/push", p256dh=browser.p256dh, auth=browser.auth),
        PushSubscription(endpoint=ENDPOINT, p256dh="BAAA", auth=browser.auth),
        PushSubscription(endpoint=ENDPOINT, p256dh="not base64!", auth=browser.auth),
        PushSubscription(endpoint=ENDPOINT, p256dh=browser.p256dh, auth="c2hvcnQ"),
    ):
        with pytest.raises(ValueError):
            bad.check()


def connection(**env):
    return SimpleNamespace(scope={"env": SimpleNamespace(**env)})


def test_the_mode_chooses_the_sender(monkeypatch):
    for name in ("PUSH_MODE", "VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.delenv(name, raising=False)
    sender = get_push_sender(connection())
    assert isinstance(sender, LoggingPushSender) and sender.public_key is None
    keys = generate_vapid_keys()
    assert get_push_sender(connection(VAPID_PUBLIC_KEY=keys.public_key)).public_key == keys.public_key
    real = get_push_sender(connection(PUSH_MODE="webpush", VAPID_PUBLIC_KEY=keys.public_key,
                                      VAPID_PRIVATE_KEY=keys.private_key, VAPID_SUBJECT=SUBJECT))
    assert isinstance(real, WebPushSender) and real.public_key == keys.public_key
    with pytest.raises(RuntimeError):
        get_push_sender(connection(PUSH_MODE="webpush", VAPID_PUBLIC_KEY=keys.public_key))
    with pytest.raises(RuntimeError):
        get_push_sender(connection(PUSH_MODE="pigeon"))


def subscribe():
    browser = new_browser_keys()
    return browser, PushSubscription(endpoint=ENDPOINT, p256dh=browser.p256dh, auth=browser.auth)


async def test_the_push_service_gets_one_encrypted_signed_request():
    keys = generate_vapid_keys()
    browser, subscription = subscribe()
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(201)

    sender = WebPushSender(keys, SUBJECT, transport=httpx.MockTransport(handler), clock=lambda: NOW)
    message = PushMessage({"notification": {"title": "Your shifts changed", "body": "Δευ 26 Οκτ"}},
                          ttl_seconds=600, urgency="high", topic="roster")
    assert await sender.send(subscription, message) == PushResult.DELIVERED

    [request] = requests
    assert (request.method, str(request.url)) == ("POST", ENDPOINT)
    assert request.headers["Content-Encoding"] == "aes128gcm"
    assert (request.headers["TTL"], request.headers["Urgency"], request.headers["Topic"]) == ("600", "high", "roster")
    assert read_vapid_authorization(request.headers["Authorization"], keys.public_key)["aud"] == "https://fcm.googleapis.com"
    assert json.loads(browser.read(request.content)) == message.data


@pytest.mark.parametrize("status, result", [(201, PushResult.DELIVERED), (404, PushResult.GONE), (410, PushResult.GONE)])
async def test_an_ended_subscription_is_gone(status, result):
    _, subscription = subscribe()
    sender = WebPushSender(generate_vapid_keys(), SUBJECT, transport=httpx.MockTransport(lambda r: httpx.Response(status)))
    assert await sender.send(subscription, PushMessage({"title": "Hi"})) == result


async def test_a_refusal_or_no_answer_is_an_upstream_error():
    _, subscription = subscribe()
    busy = WebPushSender(generate_vapid_keys(), SUBJECT,
                         transport=httpx.MockTransport(lambda r: httpx.Response(429, text="slow down")))
    with pytest.raises(UpstreamError, match="429"):
        await busy.send(subscription, PushMessage({"title": "Hi"}))

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    down = WebPushSender(generate_vapid_keys(), SUBJECT, transport=httpx.MockTransport(unreachable))
    with pytest.raises(UpstreamError, match="could not be reached"):
        await down.send(subscription, PushMessage({"title": "Hi"}))

    elsewhere = PushSubscription(endpoint="https://evil.example/push", p256dh=subscription.p256dh, auth=subscription.auth)
    with pytest.raises(ValueError):
        await down.send(elsewhere, PushMessage({"title": "Hi"}))


async def test_the_memory_sender_keeps_what_was_sent_and_knows_what_is_gone():
    _, subscription = subscribe()
    sender = MemoryPushSender()
    assert await sender.send(subscription, PushMessage({"title": "Hi"})) == PushResult.DELIVERED
    sender.gone.add(ENDPOINT)
    assert await sender.send(subscription, PushMessage({"title": "Again"})) == PushResult.GONE
    assert [message.data for _, message in sender.sent] == [{"title": "Hi"}]
