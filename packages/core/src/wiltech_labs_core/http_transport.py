"""
Outbound HTTP that works in a Cloudflare Python Worker.

httpx's default transport opens TCP/TLS sockets, which Pyodide can't do
("SSL is not supported in Pyodide"). `WorkersFetchTransport` sends each httpx
request through the Worker's own `fetch()` instead, so code written against
httpx (timeouts, redirects, streaming, error types) runs unchanged.

    async with httpx.AsyncClient(transport=default_transport()) as client:
        ...

`default_transport()` returns the fetch transport inside a Worker and `None`
everywhere else, so uvicorn, Docker and tests keep httpx's normal transport.
"""
import asyncio
import sys
from typing import Any, Awaitable, Callable, Optional

import httpx

# fetch() hands back the body already decompressed, so these no longer describe it.
_DROP_RESPONSE_HEADERS = frozenset({"content-encoding", "content-length", "transfer-encoding"})
# Set by the runtime itself; passing them to fetch() is refused or misleading.
_DROP_REQUEST_HEADERS = frozenset({"host", "content-length", "connection", "transfer-encoding"})

Fetch = Callable[..., Awaitable[Any]]


def in_worker() -> bool:
    """True inside a Cloudflare Python Worker (Pyodide), False under CPython."""
    return sys.platform == "emscripten"


class WorkersFetchTransport(httpx.AsyncBaseTransport):
    """An httpx transport that sends requests with the Worker runtime's fetch()."""

    def __init__(self, fetch: Optional[Fetch] = None) -> None:
        self._fetch = fetch  # injectable for tests; defaults to workers.fetch

    def _get_fetch(self) -> Fetch:
        if self._fetch is None:
            from workers import fetch  # type: ignore[import-not-found]  # only exists in a Worker

            self._fetch = fetch
        return self._fetch

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        headers = {k: v for k, v in request.headers.items() if k.lower() not in _DROP_REQUEST_HEADERS}
        options: dict[str, Any] = {
            "method": request.method,
            "headers": headers,
            # httpx decides whether to follow redirects (some callers check each hop).
            "redirect": "manual",
        }
        if body:
            options["body"] = body

        timeout = (request.extensions.get("timeout") or {}).get("read")
        try:
            call = self._get_fetch()(str(request.url), **options)
            response = await (asyncio.wait_for(call, timeout) if timeout else call)
            content = await response.bytes()
        except asyncio.TimeoutError as exc:
            raise httpx.ReadTimeout(f"No answer within {timeout}s", request=request) from exc
        except httpx.HTTPError:
            raise
        except Exception as exc:  # fetch() failures arrive as JS exceptions / OSError
            raise httpx.ConnectError(str(exc) or type(exc).__name__, request=request) from exc

        response_headers = [
            (name, value) for name, value in response.headers.items() if name.lower() not in _DROP_RESPONSE_HEADERS
        ]
        return httpx.Response(response.status, headers=response_headers, content=content, request=request)


def default_transport() -> Optional[httpx.AsyncBaseTransport]:
    """The fetch transport inside a Worker; None (httpx's own transport) anywhere else."""
    return WorkersFetchTransport() if in_worker() else None
