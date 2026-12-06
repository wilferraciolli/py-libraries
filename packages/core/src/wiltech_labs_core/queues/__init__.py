"""Queues: work handed to later invocations, one message each (`queues.py`)."""

from wiltech_labs_core.queues.queues import (
    MAX_BATCH,
    InlineQueue,
    Queue,
    QueueBinding,
    QueuedMessage,
    get_queue,
    queued_messages,
)

__all__ = ["MAX_BATCH", "InlineQueue", "Queue", "QueueBinding", "QueuedMessage", "get_queue", "queued_messages"]
