"""Carry the incoming A2A request's W3C ``traceparent`` to outgoing LLM calls.

Nasiko's LLM router rejects (403) any call without the traceparent of the flow it serves.
"""

from __future__ import annotations

import re
from contextvars import ContextVar

_TP = re.compile(r"^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")
_current: ContextVar[str | None] = ContextVar("traceparent", default=None)
_last: str | None = None  # fallback when a worker thread lost the context


def set_traceparent(value: str | None) -> None:
    global _last
    value = (value or "").strip().lower()
    if _TP.match(value):
        _current.set(value)
        _last = value


def get_traceparent() -> str | None:
    return _current.get() or _last
