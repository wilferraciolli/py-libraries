"""
Stripe, for an app that sells a subscription: a hosted checkout, the customer portal, the quantity
on a subscription (seats), its prices, and the webhooks that say what happened. Just the calls an
app needs, over httpx, so it runs in a Cloudflare Worker as anywhere else (Stripe's own SDK
doesn't).

`get_stripe(connection)` returns a client when `STRIPE_SECRET_KEY` (a secret) is set, else None: the
app then offers nothing to buy. A webhook is checked with `verify_stripe_event(payload, header,
secret)` and `STRIPE_WEBHOOK_SECRET`, which checks the signature and its age before the event is
trusted. Prices, plans and amounts live in Stripe, never in code: an app maps its own keys to
Stripe's price ids in its configuration.

    stripe = get_stripe(request)
    session = await stripe.create_checkout_session(
        customer=customer_id, line_items=[{"price": "price_123", "quantity": 18}],
        success_url="https://app.example/billing?done=1", cancel_url="https://app.example/billing",
        client_reference_id=organisation_id,
    )
    # send the person to session["url"]
"""

import hashlib
import hmac
import json
import time
from typing import Any, Mapping, Optional, Sequence

import httpx
from starlette.requests import HTTPConnection

from wiltech_labs_core.config import get_config
from wiltech_labs_core.http_transport import default_transport

STRIPE_API_URL = "https://api.stripe.com/v1"
SIGNATURE_TOLERANCE_SECONDS = 300  # Stripe's own default: an older signed event is refused


class StripeError(RuntimeError):
    """Stripe refused the call, or couldn't be reached (`status` 0)."""

    def __init__(self, message: str, status: int = 0, code: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.code = code


class StripeSignatureError(ValueError):
    """A webhook whose signature doesn't match, is missing, or is too old."""


def form_encode(params: Mapping[str, Any], prefix: str = "") -> list[tuple[str, str]]:
    """Stripe's form encoding: nested mappings and lists as `a[b][0][c]=...`, booleans as
    `true`/`false`; None is left out."""
    pairs: list[tuple[str, str]] = []
    for key, value in params.items():
        name = f"{prefix}[{key}]" if prefix else str(key)
        pairs.extend(_encode_value(name, value))
    return pairs


def _encode_value(name: str, value: Any) -> list[tuple[str, str]]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        return form_encode(value, name)
    if isinstance(value, (list, tuple)):
        pairs: list[tuple[str, str]] = []
        for index, item in enumerate(value):
            pairs.extend(_encode_value(f"{name}[{index}]", item))
        return pairs
    if isinstance(value, bool):
        return [(name, "true" if value else "false")]
    return [(name, str(value))]


class StripeClient:
    """The calls an app selling a subscription makes (https://docs.stripe.com/api)."""

    def __init__(self, secret_key: str, api_url: str = STRIPE_API_URL,
                 transport: Optional[httpx.AsyncBaseTransport] = None, timeout: float = 15.0):
        self.secret_key = secret_key
        self.api_url = api_url.rstrip("/")
        self.transport = transport
        self.timeout = timeout

    async def request(self, method: str, path: str, params: Optional[Mapping[str, Any]] = None,
                      idempotency_key: Optional[str] = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.secret_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        # Lists are indexed (`items[0][id]`), so every key is distinct and a mapping carries them.
        pairs = dict(form_encode(params or {}))
        try:
            async with httpx.AsyncClient(transport=self.transport or default_transport(), timeout=self.timeout) as client:
                if method.upper() == "GET":
                    response = await client.get(f"{self.api_url}{path}", params=pairs, headers=headers)
                else:
                    response = await client.request(method.upper(), f"{self.api_url}{path}", data=pairs,
                                                    headers=headers)
        except httpx.HTTPError as error:
            raise StripeError(f"Stripe couldn't be reached: {error.__class__.__name__}") from error
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code >= 400:
            problem = body.get("error") or {}
            raise StripeError(str(problem.get("message") or f"Stripe answered {response.status_code}"),
                              status=response.status_code, code=problem.get("code"))
        return body

    async def create_customer(self, *, name: str, email: Optional[str] = None,
                              metadata: Optional[Mapping[str, str]] = None,
                              idempotency_key: Optional[str] = None) -> dict[str, Any]:
        return await self.request("POST", "/customers", {"name": name, "email": email, "metadata": metadata},
                                  idempotency_key=idempotency_key)

    async def create_checkout_session(
            self, *, line_items: Sequence[Mapping[str, Any]], success_url: str, cancel_url: str,
            customer: Optional[str] = None, client_reference_id: Optional[str] = None,
            metadata: Optional[Mapping[str, str]] = None, subscription_metadata: Optional[Mapping[str, str]] = None,
            locale: Optional[str] = None, idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """A hosted checkout for a subscription to `line_items` (`price` and `quantity` each). The
        payment methods are the ones turned on in Stripe's dashboard (card, SEPA Direct Debit)."""
        return await self.request("POST", "/checkout/sessions", {
            "mode": "subscription",
            "line_items": list(line_items),
            "success_url": success_url,
            "cancel_url": cancel_url,
            "customer": customer,
            "client_reference_id": client_reference_id,
            "metadata": metadata,
            "subscription_data": {"metadata": subscription_metadata} if subscription_metadata else None,
            "locale": locale,
        }, idempotency_key=idempotency_key)

    async def create_portal_session(self, *, customer: str, return_url: str) -> dict[str, Any]:
        """The customer portal: payment details, invoices, cancelling."""
        return await self.request("POST", "/billing_portal/sessions", {"customer": customer, "return_url": return_url})

    async def get_price(self, price_id: str) -> dict[str, Any]:
        """A price, with its tiers when it has them (a minimum, then a price per unit)."""
        return await self.request("GET", f"/prices/{price_id}", {"expand": ["tiers"]})

    async def get_subscription(self, subscription_id: str) -> dict[str, Any]:
        return await self.request("GET", f"/subscriptions/{subscription_id}")

    async def set_quantities(self, subscription_id: str, quantities: Mapping[str, int],
                             idempotency_key: Optional[str] = None) -> dict[str, Any]:
        """Set the quantity of each of the subscription's items whose price is in `quantities`
        (price id -> quantity), from the next invoice on: nothing is prorated."""
        subscription = await self.get_subscription(subscription_id)
        items = [
            {"id": item["id"], "quantity": quantities[item["price"]["id"]]}
            for item in (subscription.get("items") or {}).get("data", [])
            if item.get("price", {}).get("id") in quantities
        ]
        if not items:
            return subscription
        return await self.request("POST", f"/subscriptions/{subscription_id}",
                                  {"items": items, "proration_behavior": "none"},
                                  idempotency_key=idempotency_key)


def verify_stripe_event(payload: bytes, signature_header: Optional[str], secret: str,
                        now: Optional[float] = None,
                        tolerance: int = SIGNATURE_TOLERANCE_SECONDS) -> dict[str, Any]:
    """The event in a webhook's body, once its `Stripe-Signature` header proves Stripe sent it
    (https://docs.stripe.com/webhooks#verify-manually): an HMAC-SHA256 of `timestamp.payload` with
    the endpoint's secret, no older than `tolerance` seconds."""
    if not signature_header or not secret:
        raise StripeSignatureError("No signature")
    timestamp: Optional[int] = None
    signatures: list[str] = []
    for part in signature_header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1":
            signatures.append(value)
    if timestamp is None or not signatures:
        raise StripeSignatureError("No signature")
    expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, signature) for signature in signatures):
        raise StripeSignatureError("The signature doesn't match")
    if abs((now if now is not None else time.time()) - timestamp) > tolerance:
        raise StripeSignatureError("The signature is too old")
    try:
        event = json.loads(payload)
    except ValueError as error:
        raise StripeSignatureError("The body isn't an event") from error
    if not isinstance(event, dict):
        raise StripeSignatureError("The body isn't an event")
    return event


def sign_stripe_payload(payload: bytes, secret: str, timestamp: Optional[int] = None) -> str:
    """A `Stripe-Signature` header for `payload`, as Stripe would send it: for tests."""
    stamp = int(timestamp if timestamp is not None else time.time())
    signature = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={signature}"


def get_stripe(connection: HTTPConnection) -> Optional[StripeClient]:
    """FastAPI dependency: Stripe when `STRIPE_SECRET_KEY` is set, else None (nothing to buy)."""
    secret = get_config(connection, "STRIPE_SECRET_KEY")
    return StripeClient(secret) if secret else None
