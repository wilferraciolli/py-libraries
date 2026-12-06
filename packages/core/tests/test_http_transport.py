import asyncio
import sys
from email.message import Message
from types import SimpleNamespace

import httpx
import pytest

import wiltech_labs_core.http_transport as http_transport
from wiltech_labs_core import (
    STRIPE_API_URL,
    TURNSTILE_VERIFY_URL,
    CloudflareTurnstile,
    D1HttpDatabase,
    EmailMessage,
    PushMessage,
    PushSubscription,
    ResendEmailSender,
    StripeClient,
    WebPushSender,
    WorkersFetchTransport,
    default_transport,
    generate_vapid_keys,
    in_worker,
    new_browser_keys,
)


class FakeFetchResponse:
    """Shaped like workers.FetchResponse: status, headers (an email Message), async bytes()."""

    def __init__(self, status=200, headers=None, content=b""):
        self.status = status
        self.headers = Message()
        for name, value in (headers or []):
            self.headers[name] = value
        self._content = content

    async def bytes(self):
        return self._content


def fake_fetch(response=None, delay=0.0, error=None):
    calls = []

    async def fetch(url, **options):
        calls.append((url, options))
        if delay:
            await asyncio.sleep(delay)
        if error:
            raise error
        return response or FakeFetchResponse()

    return fetch, calls


async def test_sends_the_request_through_fetch():
    fetch, calls = fake_fetch(FakeFetchResponse(201, [("Content-Type", "application/json")], b'{"ok": true}'))
    async with httpx.AsyncClient(transport=WorkersFetchTransport(fetch)) as client:
        response = await client.post("https://api.example.com/x?q=1", json={"a": 1}, headers={"X-Key": "k"})

    assert response.status_code == 201
    assert response.json() == {"ok": True}
    url, options = calls[0]
    assert url == "https://api.example.com/x?q=1"
    assert options["method"] == "POST"
    assert options["redirect"] == "manual"
    assert options["body"] == b'{"a":1}'
    assert options["headers"]["x-key"] == "k"
    assert "host" not in options["headers"] and "content-length" not in options["headers"]


async def test_get_has_no_body():
    fetch, calls = fake_fetch()
    async with httpx.AsyncClient(transport=WorkersFetchTransport(fetch)) as client:
        await client.get("https://example.com/")
    assert "body" not in calls[0][1]


async def test_decompressed_body_drops_the_encoding_headers():
    # fetch() already decompressed the body; httpx must not try to gunzip it again.
    fetch, _ = fake_fetch(FakeFetchResponse(200, [("Content-Encoding", "gzip"), ("Content-Length", "3"),
                                                   ("Content-Type", "text/plain")], b"hello"))
    async with httpx.AsyncClient(transport=WorkersFetchTransport(fetch)) as client:
        response = await client.get("https://example.com/")
    assert response.text == "hello"
    assert "content-encoding" not in response.headers


async def test_redirects_are_left_to_httpx():
    fetch, calls = fake_fetch(FakeFetchResponse(302, [("Location", "https://example.com/next")]))
    async with httpx.AsyncClient(transport=WorkersFetchTransport(fetch), follow_redirects=False) as client:
        response = await client.get("https://example.com/")
    assert response.is_redirect and response.headers["location"] == "https://example.com/next"
    assert len(calls) == 1


async def test_timeout_becomes_an_httpx_timeout():
    fetch, _ = fake_fetch(delay=1.0)
    async with httpx.AsyncClient(transport=WorkersFetchTransport(fetch), timeout=0.05) as client:
        with pytest.raises(httpx.ReadTimeout):
            await client.get("https://slow.example.com/")


async def test_fetch_failure_becomes_a_connect_error():
    fetch, _ = fake_fetch(error=OSError("Network connection lost."))
    async with httpx.AsyncClient(transport=WorkersFetchTransport(fetch)) as client:
        with pytest.raises(httpx.ConnectError, match="Network connection lost"):
            await client.get("https://down.example.com/")


def test_default_transport_is_httpx_own_outside_a_worker():
    assert not in_worker()
    assert default_transport() is None


@pytest.fixture
def in_a_worker(monkeypatch):
    """Pretend to be a Python Worker: `workers.fetch` records each URL and answers with `reply`."""
    calls, reply = [], {"status": 200, "body": b"{}"}

    async def fetch(url, **options):
        calls.append(url)
        return FakeFetchResponse(reply["status"], [("Content-Type", "application/json")], reply["body"])

    monkeypatch.setattr(http_transport, "in_worker", lambda: True)
    monkeypatch.setitem(sys.modules, "workers", SimpleNamespace(fetch=fetch))
    return calls, reply


async def test_core_clients_go_through_fetch_in_a_worker(in_a_worker):
    """Built without a transport, as get_turnstile, get_stripe, get_email_sender, get_push_sender and
    get_database do, every client still reaches the network through the Worker's fetch()."""
    calls, reply = in_a_worker

    reply["body"] = b'{"success": true}'
    assert (await CloudflareTurnstile("0x-secret").verify("token-1")).success
    reply["body"] = b'{"id": "price_1"}'
    await StripeClient("sk_test_123").get_price("price_1")
    reply["body"] = b'{"id": "email-1"}'
    await ResendEmailSender("re_x", "hi@example.com").send(
        EmailMessage(to=("eleni@example.com",), subject="Hi", html="<p>Hi</p>", text="Hi"))
    reply["body"] = b'{"success": true, "result": [{"results": [{"id": "1"}]}]}'
    assert await D1HttpDatabase("acc", "dbid", "token").fetch_one("SELECT 1") == {"id": "1"}
    reply["status"], reply["body"] = 201, b""
    browser = new_browser_keys()
    await WebPushSender(generate_vapid_keys(), "mailto:support@example.com").send(
        PushSubscription(endpoint="https://fcm.googleapis.com/fcm/send/abc123", p256dh=browser.p256dh, auth=browser.auth),
        PushMessage({"title": "Hi"}))

    assert calls[0] == TURNSTILE_VERIFY_URL
    assert calls[1].startswith(STRIPE_API_URL)
    assert calls[2] == "https://api.resend.com/emails"
    assert calls[3] == "https://api.cloudflare.com/client/v4/accounts/acc/d1/database/dbid/query"
    assert calls[4] == "https://fcm.googleapis.com/fcm/send/abc123"
