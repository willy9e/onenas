"""Answers that read much of the library, kept until the library changes.

Each statement that adds, changes or removes files bumps a counter (the items_changes sequence,
moved by a trigger: schema.sql). When that counter hasn't moved, a total worked out earlier is still right, so it's returned from memory instead of
read again. `stale` lets a page that's only an overview (Analytics) keep showing a slightly old
answer for a while when files are changing all the time (the worker filing new ones), instead of
working everything out again on each visit.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable

_lock = threading.Lock()
_store: dict[Any, tuple[int, float, Any]] = {}


def items_version(c) -> int:
    """A number that changes whenever a row of items is added, changed or removed."""
    try:
        return int(c.execute("SELECT last_value AS t FROM items_changes").fetchone()["t"])
    except Exception:
        return -1


def get(c, key: Any, make: Callable[[], Any], stale: float = 0) -> Any:
    """make()'s answer, from memory when items hasn't changed (or changed less than `stale`
    seconds after it was worked out)."""
    if os.environ.get("ONENAS_TESTS") and not os.environ.get("ONENAS_MEMO"):
        return make()
    v = items_version(c)
    now = time.monotonic()
    with _lock:
        hit = _store.get(key)
    if hit and v >= 0 and (hit[0] == v or now - hit[1] < stale):
        return hit[2]
    val = make()
    with _lock:
        if len(_store) > 500:
            _store.clear()
        _store[key] = (v, now, val)
    return val


def forget() -> None:
    with _lock:
        _store.clear()
