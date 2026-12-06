"""Queues: a binding gets at most 100 messages a call, each body wrapped as Cloudflare wants it; a
consumer's batch comes back as dicts with ack and retry; no binding, no queue."""

from types import SimpleNamespace

import pytest

from wiltech_labs_core import InlineQueue, QueueBinding, get_queue, queued_messages

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeBinding:
    def __init__(self):
        self.calls: list[list[dict]] = []

    async def sendBatch(self, messages):  # noqa: N802 (Cloudflare's name)
        self.calls.append(messages)


async def test_a_binding_gets_at_most_a_hundred_messages_a_call():
    binding = FakeBinding()
    sent = await QueueBinding(binding).send_batch([{"organisation_id": str(n)} for n in range(250)])
    assert sent == 250
    assert [len(call) for call in binding.calls] == [100, 100, 50]
    assert binding.calls[0][0] == {"body": {"organisation_id": "0"}}


async def test_inline_messages_wait_to_be_drained():
    queue = InlineQueue()
    await queue.send_batch([{"a": 1}, {"a": 2}])
    assert queue.drain() == [{"a": 1}, {"a": 2}]
    assert queue.drain() == []


def test_a_consumers_batch_as_python():
    done: list[str] = []
    message = SimpleNamespace(body={"organisation_id": "o1"}, ack=lambda: done.append("ack"),
                              retry=lambda: done.append("retry"))
    [received] = queued_messages(SimpleNamespace(messages=[message]))
    assert received.body == {"organisation_id": "o1"}
    received.ack()
    assert done == ["ack"]


def test_no_binding_no_queue():
    assert get_queue(SimpleNamespace(scope={})) is None
    assert get_queue(SimpleNamespace(scope={"env": SimpleNamespace()})) is None
    assert isinstance(get_queue(SimpleNamespace(scope={"env": SimpleNamespace(JOBS=FakeBinding())})), QueueBinding)
