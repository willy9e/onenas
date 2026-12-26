"""How each account wants the interface: the menu (what's in it, in what order, in which groups,
which pages are merged into one), and options for each page (Search's default sort, Browse's start
folder, how Photos groups and whether it shows sensitive photos, Coming up's window...).

Each account keeps its own (the owner's too). The owner can also set another account's, and lock
menu items off and the sensitive-photo setting for it: locked ones are enforced here, not just in
the page. SPEC is the one list of options; app/web/src/prefs.ts mirrors its keys (a test checks).
"""
import contextlib
import json
from collections.abc import Iterator
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from . import accounts, db, organize

router = APIRouter()

ROUTE = r"^[a-z][a-z0-9_-]{0,30}$"
# key: (kind, default, details). kinds: bool, int (lo, hi), enum (choices), str (max length),
# list (max items, of str), dict (str → int, max items)
SPEC: dict[str, tuple[str, Any, Any]] = {
    # ---- the menu
    "menu.order": ("list", [], 80),
    "menu.hidden": ("list", [], 80),
    "menu.groups": ("bool", True, None),
    "menu.group_of": ("dictstr", {}, 80),
    "menu.collapsed": ("list", [], 20),
    "menu.merge_files": ("bool", True, None),
    "menu.merge_photos": ("bool", True, None),
    "menu.merge_cleanup": ("bool", True, None),
    "menu.merge_history": ("bool", True, None),
    "menu.merge_system": ("bool", True, None),
    "menu.merge_review": ("bool", True, None),
    "menu.tabs": ("list", ["search", "ask", "browse", "review"], 4),
    "menu.start": ("str", "home", 30),
    "menu.badge_review": ("bool", True, None),
    "menu.badge_review_min": ("int", 0, (0, 100000)),
    "menu.badge_due": ("enum", "month", ("month", "week", "overdue", "off")),
    "menu.saved": ("enum", "show", ("show", "top", "hide")),
    "menu.foot": ("bool", True, None),
    "menu.compact": ("bool", False, None),
    # ---- Home
    "home.cards": ("list", ["review", "due", "storage", "addons", "recent"], 10),
    "home.hidden": ("list", [], 10),
    "home.greeting": ("bool", True, None),
    "home.recent": ("int", 12, (0, 30)),
    "home.tip": ("bool", True, None),
    # ---- Search
    "search.sort": ("enum", "relevance", ("relevance", "newest", "oldest", "largest", "name")),
    "search.layout": ("enum", "list", ("list", "grid")),
    "search.limit": ("int", 50, (20, 200)),
    "search.snippets": ("bool", True, None),
    "search.mode": ("enum", "smart", ("smart", "exact")),
    "search.history": ("bool", True, None),
    "search.suggest": ("bool", True, None),
    "search.suggest_count": ("int", 5, (3, 12)),
    "search.exclude_kinds": ("list", [], 30),
    "search.exclude_categories": ("list", [], 50),
    # ---- Ask
    "ask.scope": ("str", "", 500),
    "ask.sources": ("enum", "open", ("open", "folded")),
    "ask.length": ("enum", "short", ("short", "detailed")),
    "ask.keep": ("bool", True, None),
    "ask.changes": ("enum", "preview", ("preview", "off")),
    # ---- Browse
    "browse.start": ("str", "", 500),
    "browse.layout": ("enum", "list", ("list", "grid")),
    "browse.sort": ("enum", "name", ("name", "newest", "oldest", "largest")),
    "browse.sizes": ("bool", True, None),
    "browse.hidden": ("bool", False, None),
    "browse.click": ("enum", "preview", ("preview", "download")),
    "browse.drives": ("enum", "mixed", ("mixed", "group")),
    # ---- Scan
    "scan.folder": ("str", "", 500),
    "scan.name": ("str", "", 120),
    "scan.multipage": ("bool", True, None),
    "scan.enhance": ("bool", True, None),
    "scan.color": ("enum", "color", ("color", "gray", "bw")),
    "scan.review": ("bool", True, None),
    # ---- Photos and videos
    "photos.group": ("enum", "month", ("day", "month", "year")),
    "photos.tile": ("int", 130, (70, 340)),
    "photos.screenshots": ("bool", True, None),
    "photos.live": ("bool", True, None),
    "photos.autoplay": ("bool", False, None),
    "photos.source": ("enum", "both", ("both", "immich", "nas")),
    "photos.exclude": ("list", [], 50),
    "photos.sensitive": ("enum", "blur", ("show", "blur", "hide")),
    # ---- Map
    "map.layer": ("enum", "street", ("street", "satellite", "dark")),
    "map.cluster": ("bool", True, None),
    "map.show": ("enum", "all", ("all", "media", "files")),
    # ---- Music
    "music.tab": ("enum", "albums", ("albums", "artists", "tracks", "playlists", "recent")),
    "music.recordings": ("bool", True, None),
    "music.resume": ("bool", True, None),
    # ---- Library
    "library.tab": ("enum", "home", ("home", "movies", "shows", "books", "audiobooks")),
    "library.sort": ("enum", "title", ("title", "added", "year")),
    "library.next": ("bool", True, None),
    "library.subs": ("bool", False, None),
    # ---- Coming up
    "due.days": ("int", 60, (7, 730)),
    "due.hidden_sources": ("list", [], 30),
    "due.view": ("enum", "list", ("list", "calendar")),
    "due.leads": ("dictint", {}, 30),
    # ---- Review
    "review.group": ("enum", "to", ("to", "from", "category")),
    "review.batch": ("int", 50, (10, 500)),
    "review.reasons": ("bool", True, None),
    "review.confirm": ("bool", True, None),
    # ---- Duplicates and similar photos
    "dupes.strict": ("enum", "normal", ("loose", "normal", "strict")),
    "dupes.keep": ("enum", "organized", ("organized", "oldest", "newest", "largest")),
    "dupes.exclude": ("list", [], 50),
    # ---- History and Trash
    "history.days": ("int", 90, (7, 3650)),
    "trash.confirm": ("bool", True, None),
    # ---- Analytics, Status, Apps
    "analytics.hidden": ("list", [], 20),
    "status.hidden": ("list", [], 20),
    "status.refresh": ("int", 0, (0, 600)),
    "apps.hide_stopped": ("bool", False, None),
    "apps.hide_onenas": ("bool", False, None),
    "apps.group": ("bool", True, None),
    "apps.pins": ("list", [], 50),
    "apps.alerts": ("bool", False, None),
    # ---- Add-ons
    "addons.group": ("bool", True, None),
    "addons.home_hidden": ("list", [], 30),
    # ---- everywhere
    "ui.density": ("enum", "comfortable", ("comfortable", "compact")),
    "ui.text": ("enum", "normal", ("small", "normal", "large")),
    "ui.date": ("enum", "auto", ("auto", "iso", "us", "eu")),
    "ui.clock": ("enum", "auto", ("auto", "12", "24")),
    "ui.week": ("enum", "sun", ("sun", "mon")),
    "ui.currency": ("str", "USD", 3),
    "ui.confirm": ("enum", "deletes", ("always", "deletes", "never")),
    "ui.motion": ("bool", False, None),
    "ui.toast": ("int", 2600, (1000, 15000)),
    "ui.shortcuts": ("bool", True, None),
    "ui.tips": ("bool", True, None),
    "tips.seen": ("list", [], 60),
    # ---- your details, for filling in PDF forms and telling packages you sent from ones you got
    "me.name": ("str", "", 120),
    "me.email": ("str", "", 120),
    "me.phone": ("str", "", 40),
    "me.street": ("str", "", 160),
    "me.city": ("str", "", 80),
    "me.state": ("str", "", 40),
    "me.zip": ("str", "", 20),
    "me.addresses": ("list", [], 30),
}
# Those that name a folder. The iPhone app has it picked from a list
FOLDERS = ("ask.scope", "browse.start", "scan.folder")
# What the owner can lock for another account
LOCKABLE = ("menu.hidden", "photos.sensitive")


def defaults() -> dict[str, Any]:
    return {k: v[1] for k, v in SPEC.items()}


def _one(key: str, v: Any) -> Any:
    kind, _, d = SPEC[key]
    if kind == "bool":
        if not isinstance(v, bool):
            raise ValueError("yes or no")
        return v
    if kind == "int":
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise ValueError("a whole number")
        return max(d[0], min(d[1], n))
    if kind == "enum":
        if v not in d:
            raise ValueError("one of " + ", ".join(d))
        return v
    if kind == "str":
        s = str(v or "").strip()
        if key in FOLDERS:
            s = organize.picked(str(v or "")) or s
        if key == "ui.currency":
            s = s.upper()
            if s and not (len(s) == 3 and s.isalpha()):
                raise ValueError("a 3-letter currency code, like USD")
            return s or "USD"
        return s[:d]
    if kind == "list":
        if not isinstance(v, list):
            raise ValueError("a list")
        out: list[str] = []
        for x in v:
            x = str(x).strip()[:200]
            if x and x not in out:
                out.append(x)
        return out[:d]
    if kind in ("dictstr", "dictint"):
        if not isinstance(v, dict):
            raise ValueError("a list of names and values")
        out2: dict[str, Any] = {}
        for k2, x in list(v.items())[:d]:
            k2 = str(k2)[:40]
            if kind == "dictint":
                try:
                    out2[k2] = max(0, min(730, int(x)))
                except (TypeError, ValueError):
                    continue
            else:
                out2[k2] = str(x)[:40]
        return out2
    raise ValueError("unknown")


def clean(body: dict) -> dict[str, Any]:
    out = {}
    for k, v in (body or {}).items():
        if k not in SPEC:
            raise HTTPException(400, f"Unknown option {k}")
        try:
            out[k] = _one(k, v)
        except ValueError as e:
            raise HTTPException(400, f"{k}: {e}")
    if "menu.tabs" in out and len(out["menu.tabs"]) != 4:
        raise HTTPException(400, "Choose 4 tabs for the phone's tab bar")
    return out


def _who(u: dict[str, Any]) -> str:
    return "owner" if u["role"] == "owner" else f"user:{u['id']}"


def _load(c, who: str) -> dict[str, Any]:
    r = c.execute("SELECT prefs FROM ui_prefs WHERE who = %s", (who,)).fetchone()
    prefs = dict(r["prefs"]) if r else {}
    if prefs.get("dupes.keep") == "largest":
        # Copies are one size, so this always kept the oldest. The web app no longer offers it, but it's in what people
        # chose before, and the iPhone app still sends it.
        prefs["dupes.keep"] = "oldest"
    return prefs


def _save(c, who: str, prefs: dict[str, Any]) -> None:
    c.execute("""INSERT INTO ui_prefs (who, prefs) VALUES (%s, %s) ON CONFLICT (who) DO UPDATE SET prefs = EXCLUDED.prefs, updated_at = now()""",
              (who, json.dumps(prefs)))


@contextlib.contextmanager
def _changing(c, who: str) -> Iterator[dict[str, Any]]:
    """What an account has chosen, to make a change in: as it is now, and nobody else's to change until it's saved.
    Two devices can save in the same moment. The second waits here for the first: it would write back what it had
    read before that, and the first one's change would be gone."""
    with c.transaction():
        c.execute("INSERT INTO ui_prefs (who) VALUES (%s) ON CONFLICT (who) DO NOTHING", (who,))      # a row to wait for, the first time too
        c.execute("SELECT 1 FROM ui_prefs WHERE who = %s FOR UPDATE", (who,))
        prefs = _load(c, who)
        yield prefs
        _save(c, who, prefs)


def effective(c, u: dict[str, Any] | None = None) -> dict[str, Any]:
    """An account's options with the defaults filled in and the owner's locks applied."""
    u = u or accounts.current()
    who = _who(u)
    out = defaults()
    own = _load(c, who)
    for k, v in own.items():
        if k in SPEC:
            out[k] = v
    if own.get("menu.groups") is False and "addons.group" not in own:
        out["addons.group"] = False         # they chose one plain list: no Add-ons heading in it
    if who != "owner":
        locks = _load(c, "lock:" + who)
        if locks.get("menu.hidden"):
            out["menu.hidden"] = sorted(set(out["menu.hidden"]) | set(locks["menu.hidden"]))
        if locks.get("photos.sensitive"):
            out["photos.sensitive"] = locks["photos.sensitive"]
    return out


def locks_for(c, u: dict[str, Any]) -> dict[str, Any]:
    return {} if u["role"] == "owner" else _load(c, "lock:" + _who(u))


def sensitive_mode(c=None) -> str:
    """show, blur or hide, for the account making this request."""
    u = accounts.current()
    if c is None:
        with db.connect() as c2:
            return effective(c2, u)["photos.sensitive"]
    return effective(c, u)["photos.sensitive"]


def mine(key: str) -> Any:
    """One option of the account making this request."""
    with db.connect() as c:
        return effective(c)[key]


def owner_prefs(c) -> dict[str, Any]:
    return effective(c, accounts.OWNER)


# ---------------------------------------------------------------- API
@router.get("/api/prefs")
def get_prefs():
    u = accounts.current()
    with db.connect() as c:
        return {"prefs": effective(c, u), "defaults": defaults(), "locked": locks_for(c, u)}


@router.put("/api/prefs")
def put_prefs(body: dict = Body(...)):
    u = accounts.current()
    v = clean(body)
    with db.connect() as c:
        locks = locks_for(c, u)
        if "photos.sensitive" in v and locks.get("photos.sensitive"):
            raise HTTPException(403, "The owner set this for your account")
        with _changing(c, _who(u)) as cur:
            if "menu.hidden" in v and locks.get("menu.hidden"):
                # The list an account sends is made from the one it was shown, which has the pages the owner locked off
                # in it. Those aren't its own choice and aren't kept as one, or they'd stay hidden after the lock is
                # lifted. What it hid itself before the lock stays as it was: it can't change those while they're locked.
                off = set(locks["menu.hidden"])
                v["menu.hidden"] = [r for r in v["menu.hidden"] if r not in off] + [r for r in cur.get("menu.hidden") or [] if r in off]
            cur.update(v)
        return {"prefs": effective(c, u), "defaults": defaults(), "locked": locks}


@router.delete("/api/prefs")
def reset_prefs(section: str = ""):
    """Back to the defaults: everything, or one section ("search", "menu"...)."""
    u = accounts.current()
    with db.connect() as c:
        with _changing(c, _who(u)) as cur:
            for k in [k for k in cur if not section or k.startswith(section + ".")]:
                del cur[k]
        return {"prefs": effective(c, u), "defaults": defaults(), "locked": locks_for(c, u)}


def _account(c, uid: int) -> dict[str, Any]:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")
    r = c.execute("SELECT id, name, role, folders FROM users WHERE id = %s", (uid,)).fetchone()
    if not r:
        raise HTTPException(404, "No such account")
    return {"id": r["id"], "name": r["name"], "role": r["role"], "folders": r["folders"]}


@router.get("/api/accounts/{uid}/prefs")
def get_account_prefs(uid: int):
    with db.connect() as c:
        u = _account(c, uid)
        own = _load(c, _who(u))
        return {"prefs": {**defaults(), **{k: v for k, v in own.items() if k in SPEC}}, "defaults": defaults(), "locked": locks_for(c, u),
                "name": u["name"]}


@router.put("/api/accounts/{uid}/prefs")
def put_account_prefs(uid: int, body: dict = Body(...)):
    """body: {prefs: {...}, locked: {"menu.hidden": [...], "photos.sensitive": "hide" | null},
              lock_pages: [...], unlock_pages: [...]}
    Only the locks named in `locked` change: null, "" or [] lets one go, and one left out stays as
    it is. A page opened a while ago doesn't know the locks set since, and must not undo them.
    `lock_pages` and `unlock_pages` name pages to add to the ones locked off (menu.hidden), or to
    take off them, whatever that list is by then. The whole list in `locked` is what the device
    had read: from two devices in the same moment, the later one took the other's page off again."""
    with db.connect() as c:
        u = _account(c, uid)
        for part in ("prefs", "locked"):
            if body.get(part) is not None and not isinstance(body[part], dict):
                raise HTTPException(400, f"“{part}” is a list of options and values")
        own = clean(body.get("prefs") or {})
        lk = body.get("locked") or {}
        locks: dict[str, Any] = {}
        for k in LOCKABLE:
            if lk.get(k):
                try:
                    locks[k] = _one(k, lk[k])
                except ValueError as e:
                    raise HTTPException(400, f"{k}: {e}")
        turn: dict[str, list[str]] = {}
        for part in ("lock_pages", "unlock_pages"):
            if body.get(part) is not None:
                try:
                    turn[part] = _one("menu.hidden", body[part])
                except ValueError:
                    raise HTTPException(400, f"“{part}” is a list of pages")
        with c.transaction():          # only now, and both or neither: a lock that was refused left the options sent with it saved
            if "prefs" in body:
                with _changing(c, _who(u)) as cur:
                    cur.update(own)
            if "locked" in body or turn:
                with _changing(c, "lock:" + _who(u)) as out:
                    for k in [k for k in out if k not in LOCKABLE]:
                        del out[k]
                    for k in LOCKABLE:
                        if k not in lk:
                            continue
                        if lk[k]:
                            out[k] = locks[k]
                        else:
                            out.pop(k, None)
                    if turn:
                        off = [r for r in out.get("menu.hidden") or [] if r not in turn.get("unlock_pages", ())]
                        off += [r for r in turn.get("lock_pages", ()) if r not in off]
                        if off:
                            out["menu.hidden"] = off[:SPEC["menu.hidden"][2]]
                        else:
                            out.pop("menu.hidden", None)
    return get_account_prefs(uid)
