"""Email: the sender is chosen from EMAIL_MODE, and Resend gets exactly one well-formed request."""

import json
from types import SimpleNamespace

import httpx
import pytest

from wiltech_labs_core import (
    EmailMessage,
    LoggingEmailSender,
    MemoryEmailSender,
    ResendEmailSender,
    UpstreamError,
    get_email_sender,
    sender_address,
)

pytestmark = pytest.mark.anyio

MESSAGE = EmailMessage(
    to=("eleni@example.com",), subject="Approve a time correction", html="<p>Hi</p>", text="Hi",
    tags={"type": "APPROVAL"}, idempotency_key="notification-1",
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def connection(**env):
    """A cron job's stand-in for a request: a scope holding the Worker env."""
    return SimpleNamespace(scope={"env": SimpleNamespace(**env)})


def test_the_mode_chooses_the_sender(monkeypatch):
    monkeypatch.delenv("EMAIL_MODE", raising=False)
    assert isinstance(get_email_sender(connection()), LoggingEmailSender)
    sender = get_email_sender(connection(EMAIL_MODE="resend", RESEND_API_KEY="re_x", EMAIL_FROM="hi@crewly.example"))
    assert isinstance(sender, ResendEmailSender)
    with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
        get_email_sender(connection(EMAIL_MODE="resend", EMAIL_FROM="hi@crewly.example"))
    with pytest.raises(RuntimeError, match="unknown EMAIL_MODE"):
        get_email_sender(connection(EMAIL_MODE="smtp"))


def test_the_sender_is_named_when_a_name_is_set():
    assert sender_address("hi@crewly.example", "Crewly") == "Crewly <hi@crewly.example>"
    assert sender_address("hi@crewly.example", None) == "hi@crewly.example"


async def test_resend_gets_the_message_with_its_key_and_idempotency_key():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "email_1"})

    sender = ResendEmailSender("re_x", "Crewly <hi@crewly.example>", transport=httpx.MockTransport(handler))
    await sender.send(MESSAGE)
    [request] = seen
    assert str(request.url) == "https://api.resend.com/emails"
    assert request.headers["Authorization"] == "Bearer re_x"
    assert request.headers["Idempotency-Key"] == "notification-1"
    assert json.loads(request.content) == {
        "from": "Crewly <hi@crewly.example>", "to": ["eleni@example.com"], "subject": "Approve a time correction",
        "html": "<p>Hi</p>", "text": "Hi", "tags": [{"name": "type", "value": "APPROVAL"}],
    }


async def test_a_refusal_or_an_unreachable_provider_is_an_upstream_error():
    refused = ResendEmailSender("re_x", "hi@crewly.example",
                                transport=httpx.MockTransport(lambda request: httpx.Response(422, text="bad to")))
    with pytest.raises(UpstreamError, match="422"):
        await refused.send(MESSAGE)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(UpstreamError, match="could not be reached"):
        await ResendEmailSender("re_x", "hi@crewly.example", transport=httpx.MockTransport(unreachable)).send(MESSAGE)


async def test_memory_keeps_and_log_sends_nothing(caplog):
    memory = MemoryEmailSender()
    await memory.send(MESSAGE)
    assert memory.sent == [MESSAGE]
    with caplog.at_level("INFO"):
        await LoggingEmailSender().send(MESSAGE)
    assert "eleni@example.com" in caplog.text and "Approve a time correction" in caplog.text
