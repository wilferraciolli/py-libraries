"""Stripe: the calls go out form-encoded with the secret key, its refusals come back as StripeError,
and a webhook is trusted only with a fresh signature made with the endpoint's secret."""

import json
from types import SimpleNamespace
from urllib.parse import parse_qsl

import httpx
import pytest

from wiltech_labs_core import (
    StripeClient,
    StripeError,
    StripeSignatureError,
    form_encode,
    get_stripe,
    sign_stripe_payload,
    verify_stripe_event,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def stripe_with(answer):
    """A client whose Stripe answers with `answer(request)`, and the requests it got."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    return StripeClient("sk_test_123", transport=httpx.MockTransport(handler)), seen


def test_nested_parameters_are_encoded_the_way_stripe_reads_them():
    assert form_encode({
        "mode": "subscription", "line_items": [{"price": "price_1", "quantity": 18}],
        "subscription_data": {"metadata": {"organisation_id": "o1"}}, "customer": None, "allow": True,
    }) == [
        ("mode", "subscription"), ("line_items[0][price]", "price_1"), ("line_items[0][quantity]", "18"),
        ("subscription_data[metadata][organisation_id]", "o1"), ("allow", "true"),
    ]


async def test_a_checkout_session_for_a_subscription():
    stripe, seen = stripe_with(lambda request: httpx.Response(200, json={"id": "cs_1", "url": "https://checkout"}))
    session = await stripe.create_checkout_session(
        customer="cus_1", line_items=[{"price": "price_1", "quantity": 18}],
        success_url="https://app/billing?done=1", cancel_url="https://app/billing", client_reference_id="o1",
        subscription_metadata={"organisation_id": "o1"}, idempotency_key="checkout-o1",
    )
    assert session["url"] == "https://checkout"
    request = seen[0]
    assert (request.method, request.url.path) == ("POST", "/v1/checkout/sessions")
    assert request.headers["Authorization"] == "Bearer sk_test_123"
    assert request.headers["Idempotency-Key"] == "checkout-o1"
    body = dict(parse_qsl(request.content.decode()))
    assert body == {
        "mode": "subscription", "line_items[0][price]": "price_1", "line_items[0][quantity]": "18",
        "success_url": "https://app/billing?done=1", "cancel_url": "https://app/billing", "customer": "cus_1",
        "client_reference_id": "o1", "subscription_data[metadata][organisation_id]": "o1",
    }


async def test_quantities_change_only_the_items_named_and_nothing_is_prorated():
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"id": "sub_1", "items": {"data": [
                {"id": "si_plan", "price": {"id": "price_plan"}}, {"id": "si_addon", "price": {"id": "price_addon"}},
            ]}})
        return httpx.Response(200, json={"id": "sub_1"})

    stripe, seen = stripe_with(answer)
    await stripe.set_quantities("sub_1", {"price_plan": 12})
    update = seen[1]
    assert (update.method, update.url.path) == ("POST", "/v1/subscriptions/sub_1")
    assert dict(parse_qsl(update.content.decode())) == {
        "items[0][id]": "si_plan", "items[0][quantity]": "12", "proration_behavior": "none"}


async def test_a_price_comes_with_its_tiers():
    stripe, seen = stripe_with(lambda request: httpx.Response(200, json={"id": "price_1"}))
    await stripe.get_price("price_1")
    assert seen[0].url.path == "/v1/prices/price_1"
    assert dict(seen[0].url.params) == {"expand[0]": "tiers"}


async def test_stripe_refusing_or_out_of_reach_is_a_stripe_error():
    refused, _ = stripe_with(lambda request: httpx.Response(
        402, json={"error": {"message": "Your card was declined.", "code": "card_declined"}}))
    with pytest.raises(StripeError) as error:
        await refused.create_portal_session(customer="cus_1", return_url="https://app")
    assert (str(error.value), error.value.status, error.value.code) == ("Your card was declined.", 402, "card_declined")

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    down, _ = stripe_with(unreachable)
    with pytest.raises(StripeError) as error:
        await down.get_subscription("sub_1")
    assert error.value.status == 0


def test_only_a_fresh_event_signed_with_the_secret_is_trusted():
    payload = json.dumps({"id": "evt_1", "type": "checkout.session.completed"}).encode()
    header = sign_stripe_payload(payload, "whsec_1", timestamp=1_000_000)
    assert verify_stripe_event(payload, header, "whsec_1", now=1_000_100)["id"] == "evt_1"
    for bad_header, secret, now in (
        (header, "whsec_other", 1_000_100),  # someone else's secret
        (header, "whsec_1", 1_000_400),  # too old
        ("t=1000000", "whsec_1", 1_000_000),  # no signature
        (None, "whsec_1", 1_000_000),
    ):
        with pytest.raises(StripeSignatureError):
            verify_stripe_event(payload, bad_header, secret, now=now)
    with pytest.raises(StripeSignatureError):
        verify_stripe_event(payload + b" ", header, "whsec_1", now=1_000_100)  # the body changed


def test_without_a_secret_key_there_is_nothing_to_buy(monkeypatch):
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    worker = lambda **env: SimpleNamespace(scope={"env": SimpleNamespace(**env)})  # noqa: E731 (a Worker's env)
    assert get_stripe(worker()) is None
    assert isinstance(get_stripe(worker(STRIPE_SECRET_KEY="sk_test_1")), StripeClient)
