"""Containers that come with an add-on (the Document editor's ONLYOFFICE server).

An add-on that needs a program of its own declares services=True, and its folder in the OneNAS
repository holds compose.json: the Docker service(s) to run. The web container only says WHICH
add-ons want their services (state/addons-services.json, then state/addons-request); the updater,
the one container that can start containers, reads each one's compose.json from its own copy of
the repository (never from what the web container wrote), writes state/addons.compose.yml and
starts them. Removing the add-on stops and removes them the same way.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from . import config


def _state() -> Path:
    return Path(config.env("STATE_DIR", "/state"))


def wanted(conn=None) -> list[str]:
    """Installed add-ons that run a service, by id."""
    from . import addons
    have = addons.installed(conn, max_age=0)
    return sorted(x for x in have if (addons.LOADED.get(x) is not None and getattr(addons.LOADED[x], "services", False)))


def request(conn=None) -> None:
    """Ask the updater to bring the add-ons' services in line with what's installed."""
    ids = wanted(conn)
    st = _state()
    try:
        old = json.loads((st / "addons-services.json").read_text()).get("ids")
    except (OSError, ValueError, AttributeError):
        old = None
    try:
        applied = json.loads((st / "addons-applied").read_text())
    except (OSError, ValueError):
        applied = None
    if old == ids and applied == ids:
        return
    st.mkdir(parents=True, exist_ok=True)
    tmp = st / "addons-services.json.tmp"
    tmp.write_text(json.dumps({"ids": ids}))
    os.replace(tmp, st / "addons-services.json")
    (st / "addons-request").write_text("1")


def status(xid: str) -> dict[str, Any]:
    """Whether the updater has started this add-on's services: applied, waiting, or the error."""
    st = _state()

    def read(name: str) -> str:
        try:
            return (st / name).read_text().strip()
        except OSError:
            return ""
    applied = read("addons-applied")
    try:
        ids = json.loads(applied) if applied else []
    except ValueError:
        ids = []
    return {"applied": xid in ids, "waiting": (st / "addons-request").exists(),
            "error": read("addons-error") or None, "pulling": read("addons-pulling") == xid}
