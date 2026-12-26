"""Answers that read much of the library, kept until the library changes.

Each statement that adds, changes or removes files bumps a counter (the items_changes sequence,
moved by a trigger: schema.sql). When that counter hasn't moved, a total worked out earlier is still right, so it's returned from memory instead of
read again. `stale` lets a page that's only an overview (Analytics) keep showing a slightly old
answer for a while when files are changing all the time (the worker filing new ones), instead of
working everything out again on each visit. With `own` that holds only for what changes in the
background: once someone has changed something through the web (touched), the old answer isn't
shown to them again.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable

_lock = threading.Lock()
_store: dict[Any, tuple[int, float, Any]] = {}
_touched = float("-inf")        # when someone last changed something through the web


def items_version(c) -> int:
    """A number that changes whenever a row of items is added, changed or removed."""
    try:
        return int(c.execute("SELECT last_value AS t FROM items_changes").fetchone()["t"])
    except Exception:
        return -1


def _writing(c) -> bool:
    """Whether someone is changing the files right now. The counter moves as they do it, and what they changed is there
    for others a moment later, when it's all in: until then they hold this lock on the table."""
    try:
        return bool(c.execute("""SELECT EXISTS (SELECT 1 FROM pg_locks WHERE relation = 'items'::regclass AND mode = 'RowExclusiveLock'
                                                AND pid <> pg_backend_pid()
                                                AND database = (SELECT oid FROM pg_database WHERE datname = current_database())) AS w""").fetchone()["w"])
    except Exception:
        return True


def touched() -> None:
    """Someone has just changed something through the web (api.py says so for each such request).
    The web is one process, so remembering when is enough."""
    global _touched
    _touched = time.monotonic()


def get(c, key: Any, make: Callable[[], Any], stale: float = 0, own: bool = False) -> Any:
    """make()'s answer, from memory when items hasn't changed (or changed less than `stale`
    seconds after it was worked out). With `own`, an answer from before the last change someone
    made through the web isn't kept that while: who has just trashed a photo expects it gone."""
    if os.environ.get("ONENAS_TESTS") and not os.environ.get("ONENAS_MEMO"):
        return make()
    v = items_version(c)
    now = time.monotonic()      # taken before the answer is worked out: one made while a change landed counts as older than it
    with _lock:
        hit = _store.get(key)
    if hit and v >= 0 and (hit[0] == v or (now - hit[1] < stale and not (own and hit[1] <= _touched))):
        return hit[2]
    if v >= 0 and _writing(c):
        v = -1                  # counted without their change, under the number from after it: not right for longer than `stale`
    val = make()
    with _lock:
        if len(_store) > 500:
            _store.clear()
        _store[key] = (v, now, val)
    return val


def forget() -> None:
    with _lock:
        _store.clear()
