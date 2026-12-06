"""
Queues: work handed to later invocations, one message each, for jobs too big for one request or one
cron run. The cron sends a message per unit of work (an organisation, say), and the Worker's
`queue` handler does each one in an invocation of its own, with its own time and query limits.

`get_queue(connection, binding="JOBS")` is the Worker's Queue binding when the env has it
(`QueueBinding`), else None: the app then does the work in place, as before it had a queue.
`InlineQueue` keeps what is sent in memory, for tests and local runs to hand to the same consumer.

A Worker's consumer reads its batch with `queued_messages(batch)`: each message's body as a dict,
with `ack()` once done and `retry()` to have Cloudflare send it again later.

    sent = await queue.send_batch([{"organisation_id": org, "run_at": now} for org in organisations])

    async def queue(self, batch, env=None, ctx=None):          # the Worker's consumer
        for message in queued_messages(batch):
            try:
                await do_the_work(message.body)
                message.ack()
            except Exception:
                message.retry()
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence

from starlette.requests import HTTPConnection

MAX_BATCH = 100  # Cloudflare's limit on one sendBatch call


class Queue(Protocol):
    async def send_batch(self, bodies: Sequence[Mapping[str, Any]]) -> int:
        """Send each body as one message; how many were sent."""
        ...


def _to_js(value: Any) -> Any:
    try:
        from js import Object  # type: ignore[import-not-found]
        from pyodide.ffi import to_js
    except ImportError:  # not in a Worker (tests pass a fake binding; pyodide's stubs may be installed)
        return value
    return to_js(value, dict_converter=Object.fromEntries)


class QueueBinding:
    """A Cloudflare Queue producer binding (`env.JOBS` by default)."""

    def __init__(self, binding: Any) -> None:
        self._binding = binding

    async def send_batch(self, bodies: Sequence[Mapping[str, Any]]) -> int:
        messages = [{"body": dict(body)} for body in bodies]
        for start in range(0, len(messages), MAX_BATCH):
            await self._binding.sendBatch(_to_js(messages[start:start + MAX_BATCH]))
        return len(messages)


@dataclass
class InlineQueue:
    """Messages kept in memory: tests and local runs `drain()` them into the consumer."""

    messages: list[dict[str, Any]] = field(default_factory=list)

    async def send_batch(self, bodies: Sequence[Mapping[str, Any]]) -> int:
        self.messages.extend(dict(body) for body in bodies)
        return len(bodies)

    def drain(self) -> list[dict[str, Any]]:
        messages, self.messages = self.messages, []
        return messages


@dataclass
class QueuedMessage:
    """One message of a consumer's batch: its body, and what to tell Cloudflare."""

    body: dict[str, Any]
    ack: Callable[[], Any]
    retry: Callable[[], Any]


def queued_messages(batch: Any) -> list[QueuedMessage]:
    """A Worker `queue()` handler's batch as Python: each body a dict."""
    messages = []
    for message in batch.messages:
        body = message.body
        if hasattr(body, "to_py"):
            body = body.to_py()
        messages.append(QueuedMessage(body=dict(body or {}), ack=message.ack, retry=message.retry))
    return messages


def get_queue(connection: HTTPConnection, binding: str = "JOBS") -> Optional[QueueBinding]:
    """The Worker's Queue binding named `binding`, or None outside a Worker or without one."""
    env = connection.scope.get("env")
    queue = getattr(env, binding, None) if env is not None else None
    return QueueBinding(queue) if queue is not None else None
