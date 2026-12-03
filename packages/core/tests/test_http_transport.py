import asyncio
from email.message import Message

import httpx
import pytest

from wiltech_labs_core import WorkersFetchTransport, default_transport, in_worker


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
