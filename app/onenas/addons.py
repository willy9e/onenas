"""Add-ons: features only some people need (rental properties, the tax pack, a home inventory),
kept out of the core and added from Add-ons (in the menu) or at first setup.

An add-on is a folder (addons/<id> in the repository) holding:
  addon.json     its name, what it does, its tables, and the SHA-256 of each of its files
  addon_<id>/    a Python package whose ADDON (an Addon, below) has its routes, tables and hooks
  web.js         its pages in the browser (built from web/ by esbuild; it calls OneNAS.register)

OneNAS downloads an add-on from the same GitHub repository and version as itself (UPDATE_REPO at
tag v<version>; the branch's newest commit if that version has no tag yet), so an add-on always
matches the OneNAS running it and comes from the source you already trust for updates. Each
file's SHA-256 is checked against addon.json, and addon.json's against addons/index.json.

Installing writes the files to ADDONS_DIR (inside the state folder, which the worker sees
read-only), creates the add-on's tables and turns its routes on; nothing restarts. Removing turns
it off and deletes its files; its data stays unless you ask for it to go too. After OneNAS is
updated, the web container fetches the matching version of each installed add-on when it starts.
For development and the tests, ONENAS_ADDONS_SRC points at a local addons/ folder instead.
"""
import hashlib
import importlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import FileResponse

from . import __version__, accounts, config, db, rights

log = logging.getLogger("onenas.addons")
router = APIRouter()

ID_RE = re.compile(r"^[a-z][a-z0-9]{1,30}$")
FILE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,200}$")
MAX_FILE = 5 * 1024 * 1024


def addons_dir() -> Path:
    return Path(config.env("ADDONS_DIR") or os.path.join(config.env("STATE_DIR", "/state"), "addons"))


def source_dir() -> Path | None:
    s = config.env("ONENAS_ADDONS_SRC")
    return Path(s) if s else None


@dataclass
class Addon:
    """What an add-on's Python package hands OneNAS (its ADDON)."""
    id: str
    routers: list[APIRouter] = field(default_factory=list)
    schema: Path | None = None                      # its CREATE TABLE IF NOT EXISTS … (safe to run every start)
    tables: list[str] = field(default_factory=list)  # dropped by "Remove and delete its data"
    read: list[str] = field(default_factory=list)    # paths viewers and editors may read (accounts.py)
    edit: list[str] = field(default_factory=list)    # changes editors may make
    limited: list[str] = field(default_factory=list)  # not used since 0.28 (rights.TABLE); add-ons made for older versions give it
    activity: list[tuple[str, str, str, str]] = field(default_factory=list)   # (method, path regex, kind, text) for History
    routes: dict[tuple[str, str], Any] = field(default_factory=dict)          # reply shapes (schemas.ROUTES)
    hooks: dict[str, Callable[..., Any]] = field(default_factory=dict)
    checks: dict[str, tuple[str, str, Callable[[], Any]]] = field(default_factory=dict)   # rows in System check: (name, icon, check)
    # Runs a container of its own (addons/<id>/compose.json; addon_services.py). Or a function(conn)
    # naming the ones wanted now, each in a file of its own (compose.<name>.json)
    services: bool | Callable[[Any], list[str]] = False
    # Hooks OneNAS calls (each optional):
    #   coming_up(conn, days, past) -> list of Due rows      (Coming up, the calendar feed, alerts)
    #   worker(conn) -> int                                   (background work; how much it did)
    #   tax_rentals(conn, year) -> list of rental totals      (the tax pack's rental section)
    #   settings_file -> {"key", "label", "export"(conn), "import"(conn, rows, replace) -> int, "names"(conn)}
    #   ai() -> the module that asks the AI (classify, vision_read, embed, caption, sensitive), or None (reading.py)
    #   proxies() -> names of its containers that pass visitors on (clients.py believes who they say it is)
    #   installed(conn) / removed(conn)                       (just added, or just taken off)


LOADED: dict[str, Addon] = {}           # code loaded into this process
FAILED: dict[str, str] = {}             # why an installed add-on couldn't be loaded here
_lock = threading.RLock()
_cache: tuple[float, dict[str, Any]] = (0.0, {})
_app: Any = None                         # the FastAPI app, once api.py hands it over


# ---------------------------------------------------------------- what's installed
def installed(conn=None, max_age: float = 5.0) -> dict[str, Any]:
    """{id: {"version", "at"}} for each installed add-on (read from the database, which both
    containers share; cached a few seconds)."""
    global _cache
    if time.time() - _cache[0] < max_age:
        return _cache[1]
    try:
        if conn is None:
            with db.connect() as c:
                raw = db.get_state(c, "addons")
        else:
            raw = db.get_state(conn, "addons")
        val = json.loads(raw) if raw else {}
    except Exception:
        return _cache[1]
    _cache = (time.time(), val if isinstance(val, dict) else {})
    return _cache[1]


def _save_installed(conn, val: dict[str, Any]) -> None:
    global _cache
    db.set_state(conn, "addons", json.dumps(val))
    _cache = (time.time(), val)


def on(xid: str) -> bool:
    """Installed and its code is running in this process."""
    return xid in installed() and xid in LOADED


def active() -> list[Addon]:
    ids = installed()
    return [x for i, x in LOADED.items() if i in ids]


def hooks(name: str) -> list[Callable[..., Any]]:
    # What's due in an add-on whose pages only the owner opens (Business, Family) is the owner's too
    return [x.hooks[name] for x in active() if name in x.hooks and (name != "coming_up" or (x.read and "addons" in accounts.current()["rights"]) or accounts.runs_it())]


def call_all(name: str, *args: Any) -> list[Any]:
    """Each active add-on's hook, skipping one that fails (an add-on never breaks the core)."""
    out = []
    for fn in hooks(name):
        try:
            out.append(fn(*args))
        except Exception as e:
            log.warning("add-on hook %s failed: %s", name, e)
    return out


# ---------------------------------------------------------------- loading code
def _gate(xid: str) -> Callable[[], None]:
    def check() -> None:
        if xid not in installed():
            raise HTTPException(404, "This add-on isn't added. Add it in Manage add-ons, in the menu.")
    return check


def attach(app: Any) -> None:
    """api.py: include the routes of add-ons loaded now and later."""
    global _app
    _app = app
    for x in LOADED.values():
        _include(x)


_included: set[str] = set()


def _include(x: Addon) -> None:
    if _app is None or x.id in _included:
        return
    for r in x.routers:
        _app.include_router(r, dependencies=[Depends(_gate(x.id))])
    _included.add(x.id)


def _manifest(d: Path) -> dict[str, Any]:
    return json.loads((d / "addon.json").read_text())


def load(xid: str, conn=None) -> Addon | None:
    """Load an installed add-on's code into this process (once), make its tables, add its routes."""
    if xid in RENAMED:                    # an old id, until the web container has moved it over (rename_old)
        return None
    with _lock:
        if xid in LOADED:
            return LOADED[xid]
        d = addons_dir() / xid
        try:
            man = _manifest(d)
            if man.get("version") != __version__:
                raise RuntimeError(f"its files are for OneNAS {man.get('version')}, this is {__version__}")
            if str(d) not in sys.path:
                sys.path.insert(0, str(d))
            mod = importlib.import_module(f"addon_{xid}")
            x: Addon = mod.ADDON
            if x.id != xid:
                raise RuntimeError("its id doesn't match its folder")
        except Exception as e:
            if FAILED.get(xid) != str(e):          # said once, not on every retry
                log.warning("add-on %s not loaded: %s", xid, e)
            FAILED[xid] = str(e)
            return None
        _register(x)
        make_tables(x, conn)
        LOADED[xid] = x
        FAILED.pop(xid, None)
        _include(x)
        return x


def make_tables(x: Addon, conn=None) -> None:
    if not x.schema:
        return
    sql = x.schema.read_text().replace("{EMBED_DIM}", str(config.EMBED_DIM))
    if conn is None:
        with db.connect() as c:
            c.execute(sql)
    else:
        conn.execute(sql)


def tables_again(conn) -> None:
    """A backup has taken the database's place (movein.py), and it can be from before an update: the add-ons running here have
    their tables brought up to this version in it, too. That's done as one is loaded, and none is loaded twice."""
    installed(conn, max_age=0)            # by the list that came with the backup
    for x in active():
        try:
            make_tables(x, conn)
        except Exception as e:            # said, and the restore is done all the same: the next start does it again
            log.warning("couldn't bring the tables of the add-on %s up to this version: %s", x.id, e)


def _register(x: Addon) -> None:
    from . import schemas
    rights.addon_paths(x.id, x.read, x.edit, [getattr(r, "path", "") for router in x.routers for r in router.routes])
    if x.activity:
        from . import api
        api.add_activity(x.activity)
    if x.routes:
        from pydantic import ConfigDict
        for t in x.routes.values():
            for c in [t, *getattr(t, "__mro__", [])]:
                if isinstance(c, type) and hasattr(c, "__annotations__") and hasattr(c, "__total__"):
                    c.__pydantic_config__ = ConfigDict(extra="forbid", strict=True)  # type: ignore[attr-defined]
        schemas.ROUTES.update(x.routes)


def load_installed(conn=None) -> None:
    """Load every installed add-on whose files are here (both containers, at start and now and then)."""
    for xid in list(installed(conn, max_age=0)):
        if xid not in LOADED and ID_RE.fullmatch(xid):
            load(xid, conn)


# ---------------------------------------------------------------- the catalog and downloading
def _hash(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Source:
    """Where add-ons come from: a local folder (development, tests) or GitHub."""

    def __init__(self) -> None:
        self.local = source_dir()
        self.ref = ""

    def _gh(self, path: str, ref: str) -> requests.Response:
        from . import updates
        return updates._raw(config.UPDATE_REPO, path, ref)

    def get(self, path: str) -> bytes:
        if self.local:
            p = (self.local / path).resolve()
            if not str(p).startswith(str(self.local.resolve()) + os.sep):
                raise HTTPException(400, "bad path")
            return p.read_bytes()
        r = self._gh(f"addons/{path}", self.ref)
        if r.status_code != 200:
            raise HTTPException(502, f"GitHub didn't send {path} (HTTP {r.status_code})")
        if len(r.content) > MAX_FILE:
            raise HTTPException(502, f"{path} is too large")
        return r.content

    def index(self) -> dict[str, Any]:
        if self.local:
            return json.loads(self.get("index.json"))
        tag = f"v{__version__}"
        try:
            r = self._gh("addons/index.json", tag)
            if r.status_code == 200:
                self.ref = tag
                return r.json()
            # No tag for this version yet: the branch's newest commit, if it's still this version
            from . import updates
            c = requests.get(f"{config.GITHUB_API}/repos/{config.UPDATE_REPO}/commits/{config.UPDATE_BRANCH}",
                             headers=updates._headers(), timeout=15)
            if c.status_code != 200:
                raise HTTPException(502, "Couldn't reach GitHub to get add-ons. Check the NAS's internet connection"
                                    + ("" if config.GITHUB_TOKEN else ", or set GITHUB_TOKEN for a private repository") + ".")
            self.ref = c.json()["sha"]
            r = self._gh("addons/index.json", self.ref)
        except requests.RequestException:
            raise HTTPException(502, "Couldn't reach GitHub to get add-ons. Check the NAS's internet connection.")
        except UnicodeError:                                # the token goes in a header, which takes plain letters only
            raise HTTPException(502, "The GitHub token has a character in it that can't be in a token. Copy it again, all of it (Settings → Updates).")
        if r.status_code != 200:
            raise HTTPException(502, "This version of OneNAS has no add-ons on GitHub. Update OneNAS first.")
        idx = r.json()
        if idx.get("version") != __version__:
            raise HTTPException(409, f"Add-ons on GitHub are for OneNAS {idx.get('version')}. Update OneNAS (Settings → Updates) first.")
        return idx


_catalog: tuple[float, list[dict[str, Any]], str] = (0.0, [], "")


def catalog(fresh: bool = False) -> tuple[list[dict[str, Any]], str]:
    """The add-ons you can add, and an error to show if they couldn't be listed."""
    global _catalog
    if not fresh and time.time() - _catalog[0] < 600 and _catalog[1]:
        return _catalog[1], ""
    try:
        idx = Source().index()
        items = [{k: e.get(k, "") for k in ("id", "name", "summary", "description", "icon")} for e in idx.get("addons", [])
                 if ID_RE.fullmatch(str(e.get("id", "")))]
    except HTTPException as e:
        return _catalog[1], str(e.detail)
    except Exception as e:
        return _catalog[1], f"Couldn't list add-ons: {e}"
    _catalog = (time.time(), items, "")
    return items, ""


def _download(xid: str) -> Path:
    """Fetch and check an add-on's files into a new folder beside where it goes. Returns that folder."""
    src = Source()
    idx = src.index()
    entry = next((e for e in idx.get("addons", []) if e.get("id") == xid), None)
    if not entry:
        raise HTTPException(404, "No such add-on")
    raw = src.get(f"{xid}/addon.json")
    if _hash(raw) != entry.get("sha256"):
        raise HTTPException(502, "The add-on's files don't match the list of add-ons (addon.json changed). Try again later.")
    man = json.loads(raw)
    if man.get("version") != __version__ or man.get("id") != xid:
        raise HTTPException(409, "That add-on is for a different version of OneNAS")
    base = addons_dir()
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / f".{xid}.new"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    (tmp / "addon.json").write_bytes(raw)
    for rel, sha in (man.get("files") or {}).items():
        if not FILE_RE.fullmatch(rel) or ".." in rel.split("/"):
            raise HTTPException(502, f"bad file name in add-on: {rel}")
        b = src.get(f"{xid}/{rel}")
        if _hash(b) != sha:
            shutil.rmtree(tmp, ignore_errors=True)
            raise HTTPException(502, f"{rel} doesn't match its checksum. Try again later.")
        out = tmp / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b)
    return tmp


def _place(xid: str, tmp: Path) -> None:
    dest = addons_dir() / xid
    old = addons_dir() / f".{xid}.old"
    shutil.rmtree(old, ignore_errors=True)
    if dest.exists():
        dest.rename(old)
    tmp.rename(dest)
    shutil.rmtree(old, ignore_errors=True)


def install(conn, xid: str) -> dict[str, Any]:
    if not ID_RE.fullmatch(xid):
        raise HTTPException(400, "bad add-on")
    with _lock:
        have = dict(installed(conn, max_age=0))
        here = addons_dir() / xid / "addon.json"
        if xid in have and xid in LOADED and here.exists():
            return {"ok": True, "id": xid}
        if xid not in LOADED or not here.exists():   # its code may still be loaded (removed, then added back)
            _place(xid, _download(xid))
        x = load(xid, conn)
        if x is None:
            raise HTTPException(500, f"The add-on was downloaded but didn't start: {FAILED.get(xid, '')}")
        make_tables(x, conn)
        have[xid] = {"version": __version__, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        _save_installed(conn, have)
    _after(conn, xid, "installed")
    return {"ok": True, "id": xid}


def _after(conn, xid: str, hook: str) -> None:
    """An add-on's own step after it's added or removed, then its services brought in line."""
    x = LOADED.get(xid)
    fn = x.hooks.get(hook) if x else None
    if fn:
        try:
            fn(conn)
        except Exception as e:
            log.warning("add-on %s %s hook failed: %s", xid, hook, e)
    if x is not None and x.services:
        from . import addon_services
        try:
            addon_services.request(conn)
        except OSError as e:
            log.warning("couldn't ask for add-on services: %s", e)


def remove(conn, xid: str, delete_data: bool = False) -> dict[str, Any]:
    with _lock:
        have = dict(installed(conn, max_age=0))
        if xid not in have:
            raise HTTPException(404, "That add-on isn't added")
        x = LOADED.get(xid)
        have.pop(xid)
        _save_installed(conn, have)
        if delete_data and x and x.tables:
            conn.execute("DROP TABLE IF EXISTS " + ", ".join(t for t in x.tables if re.fullmatch(r"[a-z_]+", t)) + " CASCADE")
        shutil.rmtree(addons_dir() / xid, ignore_errors=True)
    _after(conn, xid, "removed")
    return {"ok": True, "id": xid}


_tried = 0.0


def behind(conn) -> list[str]:
    """Installed add-ons whose files aren't here, or are another version's."""
    out = []
    for xid in installed(conn, max_age=0):
        try:
            if _manifest(addons_dir() / xid).get("version") != __version__:
                out.append(xid)
        except (OSError, ValueError):
            out.append(xid)
    return out


def catch_up() -> None:
    """Now and then in the web container: an add-on that couldn't be fetched at start (GitHub out of reach,
    or this version not published yet) is fetched again, every five minutes until it's here."""
    global _tried
    if time.time() - _tried < 300:
        return
    _tried = time.time()
    with db.connect() as c:
        if behind(c):
            sync(c)


def sync(conn) -> None:
    """At start (web container): fetch each installed add-on again if its files are missing or
    for another version (OneNAS was updated), then load them all. Failures are kept for the
    Add-ons page; the rest of OneNAS starts either way."""
    for xid in list(installed(conn, max_age=0)):
        d = addons_dir() / xid
        try:
            if not d.exists() or _manifest(d).get("version") != __version__:
                _place(xid, _download(xid))
        except Exception as e:
            FAILED[xid] = getattr(e, "detail", None) or str(e)
            log.warning("couldn't fetch add-on %s: %s", xid, FAILED[xid])
            continue
        FAILED.pop(xid, None)
        load(xid, conn)


# What an existing NAS already uses, so updating to a OneNAS with add-ons keeps it on screen
USED = {"rentals": "SELECT 1 FROM properties LIMIT 1", "household": "SELECT 1 FROM inventory LIMIT 1"}
WITH = {"rentals": ["taxes"]}


def adopt(conn) -> None:
    """Once, on a NAS set up before add-ons existed: install the add-ons for what it already has."""
    if db.get_state(conn, "addons_adopted"):
        return
    want = []
    if conn.execute("SELECT 1 FROM settings WHERE key = 'setup_done'").fetchone() or \
            conn.execute("SELECT 1 FROM items LIMIT 1").fetchone():
        for xid, q in USED.items():
            try:
                if conn.execute(q).fetchone():
                    want += [xid, *WITH.get(xid, [])]
            except Exception:
                pass
    left = []
    for xid in dict.fromkeys(RENAMED.get(x, x) for x in want):
        try:
            install(conn, xid)
        except Exception as e:
            left.append(xid)
            log.warning("couldn't add add-on %s for data already here: %s", xid, e)
    if left:
        db.set_state(conn, "addons_pending", ",".join(left))     # tried again next start; shown on the Add-ons page
    else:
        db.set_state(conn, "addons_pending", None)
        db.set_state(conn, "addons_adopted", "1")


# Add-ons that changed their id. A NAS that has one under its old name keeps it, and everything in it, under the new one.
RENAMED = {"inventory": "household"}          # 0.23.1: it had long been called Household


def rename_old(conn) -> None:
    """At start, before anything is fetched: move add-ons installed under an old id to the new one."""
    have = dict(installed(conn, max_age=0))
    old = [x for x in RENAMED if x in have]
    if not old:
        return
    for x in old:
        was = have.pop(x)
        have.setdefault(RENAMED[x], {**was, "version": ""})      # no version: its files are fetched under the new name
        shutil.rmtree(addons_dir() / x, ignore_errors=True)
    _save_installed(conn, have)


def adopt_ai(conn) -> None:
    """Once, on a NAS that used Ollama before the AI was an add-on (0.23): add it, set up as it was."""
    if db.get_state(conn, "ai_adopted"):
        return
    if config.OLLAMA_URL and "ai" not in installed(conn, max_age=0):
        install(conn, "ai")                       # if GitHub can't be reached it raises, and the next start tries again
    if config.OLLAMA_URL:
        conn.execute("UPDATE items SET read_by = 'ai' WHERE read_by IS NULL AND status = 'done' AND summary IS NOT NULL")
    db.set_state(conn, "ai_adopted", "1")


def start(conn) -> None:
    """Web container start: the add-ons that should be here, fetched and loaded."""
    try:
        rename_old(conn)
        sync(conn)
        if config.env("ONENAS_TESTS") != "1":
            adopt(conn)
            try:
                adopt_ai(conn)
            except Exception as e:
                log.warning("couldn't add the AI add-on yet: %s", e)
            from . import addon_services          # add-ons' own containers, in line with what's added
            addon_services.request(conn)
    except Exception as e:
        log.warning("addons: %s", e)


# ---------------------------------------------------------------- API
def _owner() -> None:
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can add or remove add-ons")


def _list(conn) -> dict[str, Any]:
    items, err = catalog()
    have = installed(conn, max_age=0)
    known = {x["id"] for x in items}
    rows = []
    for x in items:
        rows.append({**x, "installed": x["id"] in have, "running": x["id"] in LOADED and x["id"] in have,
                     "problem": FAILED.get(x["id"], "") if x["id"] in have else ""})
    for xid in have:
        if xid not in known:     # installed but not in the list (offline): still shown so it can be removed
            man: dict[str, Any] = {}
            try:
                man = _manifest(addons_dir() / xid)
            except Exception:
                pass
            rows.append({"id": xid, "name": man.get("name", xid), "summary": man.get("summary", ""), "description": man.get("description", ""),
                         "icon": man.get("icon", "box"), "installed": True, "running": xid in LOADED, "problem": FAILED.get(xid, "")})
    pend = db.get_state(conn, "addons_pending") or ""
    return {"addons": rows, "error": err, "pending": [p for p in pend.split(",") if p]}


@router.get("/api/addons")
def list_addons(fresh: bool = False):
    if fresh:
        catalog(fresh=True)
    with db.connect() as c:
        return _list(c)


@router.post("/api/addons/{xid}")
def add_addon(xid: str):
    _owner()
    with db.connect() as c:
        install(c, xid)
        from . import activity
        activity.log("settings", f"Added the add-on “{xid}”")
        return _list(c)


@router.delete("/api/addons/{xid}")
def remove_addon(xid: str, body: dict = Body(default={})):
    _owner()
    with db.connect() as c:
        remove(c, xid, delete_data=bool((body or {}).get("delete_data")))
        from . import activity
        activity.log("settings", f"Removed the add-on “{xid}”" + (" and its data" if (body or {}).get("delete_data") else ""))
        return _list(c)


@router.get("/addons/{xid}/web.js")
def web_js(xid: str):
    """An installed add-on's browser code (loaded by the page after sign-in)."""
    if not ID_RE.fullmatch(xid) or xid not in installed() or xid not in LOADED:
        raise HTTPException(404, "not installed")
    f = addons_dir() / xid / "web.js"
    if not f.is_file():
        raise HTTPException(404, "no web code")
    return FileResponse(f, media_type="text/javascript")     # cached by ?v= (delivery.py)


def for_config() -> list[dict[str, Any]]:
    """Installed, running add-ons, for the page to load (/api/config)."""
    out = []
    for x in active():
        try:
            man = _manifest(addons_dir() / x.id)
        except Exception:
            man = {}
        from .delivery import file_hash      # the page asks for web.js?v=<this>, kept by the browser until it changes
        out.append({"id": x.id, "name": man.get("name", x.id), "version": f"{__version__}-{file_hash(addons_dir() / x.id / 'web.js')}"})
    return out
