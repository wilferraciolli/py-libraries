"""Turnstile: siteverify gets the secret, the token and the visitor's address, once; anything but a
clear yes is a no."""

from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest

from wiltech_labs_core import (
    TURNSTILE_VERIFY_URL,
    CloudflareTurnstile,
    OpenTurnstile,
    client_ip,
    get_turnstile,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def connection(headers=None, **env):
    return SimpleNamespace(scope={"env": SimpleNamespace(**env)}, headers=headers or {})


def cloudflare(answer, status=200, seen=None):
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=answer)

    return CloudflareTurnstile("0x-secret", transport=httpx.MockTransport(handle))


def test_the_secret_turns_the_check_on(monkeypatch):
    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    assert isinstance(get_turnstile(connection()), OpenTurnstile)
    assert get_turnstile(connection()).enabled is False
    check = get_turnstile(connection(TURNSTILE_SECRET_KEY="0x-secret"))
    assert isinstance(check, CloudflareTurnstile) and check.enabled is True


async def test_a_person_passes_and_cloudflare_is_asked_once():
    seen = []
    check = cloudflare({"success": True, "hostname": "app.crewly.cy", "action": "sign-up", "error-codes": []}, seen=seen)
    result = await check.verify("token-1", remote_ip="203.0.113.9", action="sign-up")
    assert result.success and result.hostname == "app.crewly.cy" and result.error_codes == ()
    assert len(seen) == 1 and str(seen[0].url) == TURNSTILE_VERIFY_URL and seen[0].method == "POST"
    assert parse_qs(seen[0].content.decode()) == {
        "secret": ["0x-secret"], "response": ["token-1"], "remoteip": ["203.0.113.9"],
    }


async def test_a_robot_a_reused_token_or_another_form_fails():
    refused = await cloudflare({"success": False, "error-codes": ["timeout-or-duplicate"]}).verify("token-1")
    assert not refused.success and refused.error_codes == ("timeout-or-duplicate",)
    elsewhere = await cloudflare({"success": True, "action": "contact"}).verify("token-1", action="sign-up")
    assert not elsewhere.success and elsewhere.error_codes == ("action-mismatch",)


async def test_no_token_is_refused_without_asking():
    seen = []
    check = cloudflare({"success": True}, seen=seen)
    assert (await check.verify(None)).error_codes == ("missing-input-response",)
    assert (await check.verify("x" * 2049)).error_codes == ("invalid-input-response",)
    assert seen == []


async def test_it_fails_closed_when_cloudflare_cant_be_reached():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    unreachable = CloudflareTurnstile("0x-secret", transport=httpx.MockTransport(down))
    assert (await unreachable.verify("token-1")).error_codes == ("unreachable",)
    assert (await cloudflare({"oops": 1}, status=500).verify("token-1")).error_codes == ("unreachable",)


async def test_without_a_secret_every_form_passes():
    assert (await OpenTurnstile().verify(None)).success


def test_the_visitor_is_who_cloudflare_saw():
    assert client_ip(connection({"CF-Connecting-IP": "203.0.113.9"})) == "203.0.113.9"
    assert client_ip(connection()) is None
