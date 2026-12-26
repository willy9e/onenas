"""OneNAS's own folder on the NAS: its database, its settings (.env), what the updater runs, and the backups. When the folder that's
organized has that in it (a whole volume, say), nobody's request goes in there. Whoever could put a file there would run the NAS with
the next update, and a backup has everybody's sign-in details in it.

It's found by what it is and not by its name or by what's left out in Settings, which an Admin may change: the containers have two of
its folders mounted, and those are the same folders wherever they turn up among the files, also on a volume that was added."""
import os
import posixpath
from typing import Any

from . import config

SAID = "OneNAS keeps its own files there, so nothing goes in or out"


def _stat(path: str) -> os.stat_result | None:
    try:
        return os.stat(path)
    except OSError:
        return None


def _marks(tops: list[str]) -> tuple[os.stat_result | None, os.stat_result | None]:
    """The state folder and the backups folder. Neither counts when it looks like the top of a drive: some drivers give all
    folders of a drive one number, and everything on it would be OneNAS's own."""
    seen = [st for t in tops if (st := _stat(t))]
    state, backups = (_stat(config.env(k, d)) for k, d in (("STATE_DIR", "/state"), ("BACKUPS_MOUNT", "/backups")))
    state, backups = (None if m is None or any(os.path.samestat(m, t) for t in seen) else m for m in (state, backups))
    return state, backups


def _is(full: str, state: os.stat_result | None, backups: os.stat_result | None) -> bool:
    here = _stat(full)
    if here is None:
        return False
    if any(m is not None and os.path.samestat(here, m) for m in (state, backups)):
        return True
    inside = _stat(os.path.join(full, "state")) if state is not None else None
    return inside is not None and state is not None and os.path.samestat(inside, state)


def within(full: str) -> bool:
    """Whether a place on the disk (it may still have to be made) is OneNAS's own folder, or in it."""
    root, at = os.path.realpath(config.DATA_ROOT), os.path.realpath(full)
    if not at.startswith(root.rstrip(os.sep) + os.sep):
        return False
    first = os.path.join(root, os.path.relpath(at, root).split(os.sep)[0])
    state, backups = _marks([root, first] if os.path.ismount(first) else [root])
    if state is None and backups is None:
        return False
    while at != root:
        if _is(at, state, backups):
            return True
        at = os.path.dirname(at)
    return False


def has(rel: str) -> bool:
    return within(os.path.join(config.DATA_ROOT, rel))


def places(conn: Any) -> set[str]:
    """Where it is among the files, going by what .env calls its folders on the NAS: in the main folder, and on each volume that was added."""
    from . import storage
    app = config.env("APPDATA")
    theirs = [os.path.normpath(p) for p in (app and os.path.join(app, config.env("ONENAS_FOLDER", "onenas")), config.env("BACKUP_DIR")) if p]
    tops = [("", storage.host_root())] if config.env("NAS_ROOT") else []
    tops += [(d["name"], os.path.normpath(d["path"])) for d in storage.configured(conn)]
    return {posixpath.normpath(posixpath.join(name, os.path.relpath(p, top))) for p in theirs for name, top in tops if p != top and storage._within(p, top)}


def holds(conn: Any, rel: str) -> bool:
    """Whether it's somewhere inside this folder, which would take it along."""
    from . import accounts
    return any(accounts._in(p, [rel]) and os.path.isdir(os.path.join(config.DATA_ROOT, p)) for p in places(conn))
