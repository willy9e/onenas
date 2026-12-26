"""A file of OneNAS's settings and the things you made in it (filing rules, saved searches, Review
views, properties, playlists, where you stopped in long audio), to keep or to load into a fresh
install. It holds no files, no index and no history: the database backups have those.

Passwords and keys are left out unless you ask for them, and then they are encrypted with a
passphrase you choose (scrypt, AES-256-GCM). The sign-in password and two-step secret are never
in it: a restored install keeps its own.

A copy without secrets is written to the state folder every hour, and the backup container keeps
it next to each database backup (onenas-<date>.settings.json)."""
import base64
import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, Request, Response
from psycopg.types.json import Jsonb

from . import __version__, activity, auth, config, db

log = logging.getLogger("onenas.configbackup")
router = APIRouter()

FORMAT = "onenas-settings"
VERSION = 1
MAX_BYTES = 5_000_000
NEVER = {"password_hash", "totp_secret", "totp_recovery"}     # never leaves this install
EXTRA_SECRETS = ("calendar_token", "ha_token")                # links that work without signing in
THEIRS = {"onenas.recentSearches", "onenas.sign", "onenas.renamePattern"}      # a person's, not how a browser looks: signed-out.ts names the same
STATE_KEYS = ("review_views",)
SNAPSHOT = os.path.join(os.environ.get("STATE_DIR", "/state"), "onenas-settings.json")
SECTIONS = ("settings", "rules", "saved_searches", "review_views", "properties", "playlists", "play_positions")
LABEL = {"settings": "settings", "rules": "filing rules", "saved_searches": "saved searches", "review_views": "Review views",
         "properties": "properties", "playlists": "playlists", "play_positions": "places in long audio", "secrets": "passwords and keys",
         "browser": "look and feel"}
ADDON = {"properties": "Rentals"}        # what an add-on keeps, by the add-on's name: a OneNAS without it has no place for the file's


def _secret_keys():
    return {k for k, (_, _, s) in config.SETTINGS.items() if s} | set(EXTRA_SECRETS)


def _table(conn, name):
    """Whether a table is there (properties belong to the Rentals add-on, made when it's added)."""
    return conn.execute("SELECT to_regclass(%s) AS t", (name,)).fetchone()["t"] is not None


# ---------------------------------------------------------------- export
def gather(conn):
    rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    sk = _secret_keys()
    settings = {k: v for k, v in rows.items() if k in config.SETTINGS and k not in sk and k not in NEVER}
    secret = {k: v for k, v in rows.items() if k in sk and v not in (None, "")}
    rules = conn.execute("""SELECT name, enabled, field, match_type, pattern, set_category, add_tags, target_folder, priority
                            FROM rules ORDER BY priority, id""").fetchall()
    saved = conn.execute("SELECT name, params, watch FROM saved_searches ORDER BY id").fetchall()        # watch: its bell
    props = conn.execute("SELECT name, address, folders, keywords FROM properties ORDER BY id").fetchall() \
        if _table(conn, "properties") else []          # the Rentals add-on's (when it has been added)
    pls = []
    for p in conn.execute("SELECT id, name FROM playlists ORDER BY id").fetchall():
        paths = [r["path"] for r in conn.execute("SELECT i.path FROM playlist_items pi JOIN items i ON i.id = pi.item_id "
                                                 "WHERE pi.playlist_id = %s ORDER BY pi.pos", (p["id"],))]
        pls.append({"name": p["name"], "songs": paths})
    # the owner's own: accounts aren't in the file, and so what's theirs isn't either
    pos = conn.execute("""SELECT i.path, pp.position, pp.duration FROM listen_progress pp JOIN items i ON i.id = pp.item_id
                          WHERE pp.who = 'owner' ORDER BY pp.updated_at DESC LIMIT 2000""").fetchall()
    views = {}
    for k in STATE_KEYS:
        try:
            views[k] = json.loads(db.get_state(conn, k) or "null")
        except ValueError:
            views[k] = None
    return {"settings": settings, "rules": rules, "saved_searches": saved, "review_views": views.get("review_views") or [],
            "properties": props, "playlists": pls, "play_positions": pos}, secret


# What a file written by hand or by a script can have in it that can't be kept, with what the page is told. No text in the
# database can have a zero byte or half a character (JSON writes an emoji as two halves, and text cut off in the middle of
# one ends with the first). And lists within lists a few thousand deep are saved, and then can't be listed any more
CANT_KEEP = re.compile("[\x00\ud800-\udfff]")
DEEPEST = 50
WRONG = {"zero": "there is a zero byte in {}, and OneNAS can't keep one",
         "half": "there is half a character in {} (an emoji cut in two, say), and OneNAS can't keep one",
         "deep": "the lists within lists in {} go deeper than OneNAS can keep"}


def _odd(v):
    """Which of those is anywhere in this part of a file, if one is: in a text, a name, a list or what's in those."""
    todo = [(v, 0)]
    while todo:
        x, depth = todo.pop()
        if isinstance(x, str):
            found = CANT_KEEP.search(x)
            if found:
                return "zero" if found[0] == "\x00" else "half"
        elif isinstance(x, (dict, list)):
            if depth == DEEPEST:
                return "deep"
            todo += [(y, depth + 1) for y in x]                 # of a dict: its names
            if isinstance(x, dict):
                todo += [(y, depth + 1) for y in x.values()]
    return None


def _key(passphrase, salt):
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def seal(data, passphrase):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    ct = AESGCM(_key(passphrase, salt)).encrypt(nonce, json.dumps(data).encode(), FORMAT.encode())
    b = lambda x: base64.b64encode(x).decode()
    return {"kdf": "scrypt-n15-r8-p1", "cipher": "aes-256-gcm", "salt": b(salt), "nonce": b(nonce), "data": b(ct)}


def unseal(box, passphrase):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        d = lambda k: base64.b64decode(box[k], validate=True)
        raw = AESGCM(_key(passphrase, d("salt"))).decrypt(d("nonce"), d("data"), FORMAT.encode())
        out = json.loads(raw)
    except (InvalidTag, KeyError, TypeError, ValueError, AttributeError):          # the last: a passphrase that isn't text
        raise HTTPException(400, "That passphrase doesn't open the passwords and keys in this file")
    if not isinstance(out, dict) or _odd(out):
        raise HTTPException(400, "The passwords and keys in this file aren't readable")
    return out


def _look(browser):
    """How OneNAS looks in a browser, for the file and back out of it: not what somebody left there for themselves, and
    nothing longer than such a choice ever is. That was cut to fit, and a signature cut in two went over a good one."""
    if not isinstance(browser, dict):
        return {}
    look = {k: v for k, v in browser.items() if k.startswith("onenas.") and k not in THEIRS and isinstance(v, str) and len(v) <= 2000
            and not _odd([k, v])}               # neither a file nor the answer to the page can have such a character in it
    return dict(list(look.items())[:50])


def build(conn, passphrase=None, browser=None):
    data, secret = gather(conn)
    out = {"format": FORMAT, "version": VERSION, "onenas": __version__,
           "made": datetime.now(timezone.utc).isoformat(timespec="seconds"), **data}
    if not _table(conn, "properties"):               # no Rentals add-on: this NAS can't say that there are none (_swapped)
        del out["properties"]
    if isinstance(browser, dict):
        out["browser"] = _look(browser)
    if passphrase:
        out["secrets"] = seal(secret, passphrase)
    return out


def _need_password(request, pw):
    addr = request.client.host if request.client else "?"
    wait = auth.locked_for(addr)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {max(1, wait // 60)} minute(s).")
    if not auth.check_password(pw, config.AUTH["hash"]):
        auth.failed(addr)
        raise HTTPException(403, "Your OneNAS password isn't right")


@router.post("/api/config-backup/export")
def export(request: Request, body: dict = Body(default={})):
    """The file itself. Including passwords and keys needs the OneNAS password and a passphrase."""
    from . import accounts, locked, setup
    phrase = body.get("passphrase") or None
    if phrase is not None:
        if not accounts.is_owner():
            raise HTTPException(403, "Only the owner can have the passwords and keys in the file")
        if not isinstance(phrase, str) or len(phrase) < 8:
            raise HTTPException(400, "Use a passphrase of at least 8 characters")
        if len(phrase) > 256:
            raise HTTPException(400, "Use a passphrase of at most 256 characters")
        try:
            phrase.encode()             # what the key is made from
        except UnicodeEncodeError:      # only a request made by hand
            raise HTTPException(400, "That passphrase has half a character in it (an emoji cut in two, say). Type it again.")
        _need_password(request, body.get("password"))
    with db.connect() as c:
        out = build(c, phrase, body.get("browser"))
        if not accounts.is_owner():
            # An Admin's has the settings as they were typed, or else as the page tells them. A text they aren't told isn't in it at all, and
            # a list has the rest: "made_by" says so in every one of them, whether anything is locked or not (_settings)
            setup._reload(c)
            told, said, shut = setup.effective(), setup.instead(c), locked.folders(c)
            out = {**locked.unsaid(c, out, shut), "made_by": "admin", "settings": {
                k: v if locked.unsaid(c, v, shut) == v else said.get(k, told[k]) for k, v in out["settings"].items() if not isinstance(said.get(k), str)}}
    activity.log("settings", "Downloaded a settings file" + (" with passwords and keys" if phrase else ""), request)
    name = f"onenas-settings-{datetime.now().strftime('%Y-%m-%d')}.json"
    return Response(json.dumps(out, indent=1, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- import
def _load(body):
    f = body.get("file")
    if isinstance(f, str):
        if len(f) > MAX_BYTES:
            raise HTTPException(400, "That file is too big to be a OneNAS settings file")
        try:
            f = json.loads(f)
        except ValueError:
            raise HTTPException(400, "That isn't a OneNAS settings file (it isn't JSON)")
        except RecursionError:              # brackets in brackets, thousands deep
            raise HTTPException(400, "That isn't a OneNAS settings file")
    if not isinstance(f, dict) or f.get("format") != FORMAT:
        raise HTTPException(400, "That isn't a OneNAS settings file")
    if not isinstance(f.get("version"), int) or f["version"] > VERSION:
        raise HTTPException(400, "This file is from a newer OneNAS. Update this one first.")
    # Its shape, before any of it is used: only a file written by hand or by a script is wrong here. That ended in a bare
    # "Internal Server Error", for some of these after the rest of the file had been loaded. (The look isn't kept here:
    # what's odd in it is left out by itself, in _look.)
    for k in (*SECTIONS, "made", "onenas"):
        odd = _odd(f.get(k))
        if odd:
            raise HTTPException(400, f"That file can't be loaded: {WRONG[odd].format('its ' + LABEL[k] if k in LABEL else 'it')}.")
    for pl in _list(f, "playlists"):
        if not isinstance(pl.get("songs") or [], list):
            raise HTTPException(400, f"That file can't be loaded: the songs of its playlist “{_str(pl.get('name'), 80)}” aren't a list.")
    return f


def _list(f, k):
    v = f.get(k)
    return [x for x in v if isinstance(x, dict)][:5000] if isinstance(v, list) else []


def _swapped(f, k, replace):
    """Whether what's here of a kind makes way for the file's. Only for a file that has a list of it, which may be
    empty: without one it says nothing about that kind, and not that there is none."""
    return bool(replace) and isinstance(f.get(k), list)


def _homeless(conn, f, k):
    """How many of a kind the file has for an add-on that isn't added here: those aren't loaded, and the pages say so."""
    return 0 if _table(conn, k) else sum(1 for x in _list(f, k) if str(x.get("name", "")).strip())


def _by_name(conn, kind):
    """The numbers of what's here of a kind, by name. With Replace, what the file has too stays the one it is and only takes
    on what the file says of it: a property's units, tenants and bank entries hang on its number, where a saved search's
    bell counts from is in its row, and the file knows of none of those. Of two with one name, the first here is the first
    in the file."""
    out: dict[str, list[int]] = {}
    for r in conn.execute(f"SELECT id, name FROM {kind} ORDER BY id"):
        out.setdefault(r["name"].lower(), []).append(r["id"])
    return out


def _views_here(conn):
    try:
        v = json.loads(db.get_state(conn, "review_views") or "[]")
    except ValueError:
        return []
    return v if isinstance(v, list) else []


def _views(f):
    """The file's Review views that can be used here. One that can't (no name, or a grouping from a newer version) is
    left out by itself: it says nothing against the others, let alone against those already here."""
    from .routes import review as review_routes
    out = []
    for v in _list(f, "review_views"):
        try:
            out += review_routes.clean_review_views([v])
        except (HTTPException, OverflowError):
            pass
    return out


def _clean_settings(raw, allow_secret=False):
    """Only known settings with values their checks accept."""
    from . import accounts, setup
    out, skipped = {}, []
    sk = _secret_keys()
    for k, v in (raw or {}).items() if isinstance(raw, dict) else []:
        if k in NEVER:
            continue
        if k in EXTRA_SECRETS and allow_secret:
            if isinstance(v, str) and 16 <= len(v) <= 200:
                out[k] = v
            continue
        if k not in config.SETTINGS or (k in sk and not allow_secret):
            skipped.append(k)
            continue
        try:
            new = config.SETTINGS[k][1](v)
            json.dumps(v, allow_nan=False)
        except (TypeError, ValueError, OverflowError):
            # Also a number beyond all bounds (1e999) or one that isn't any (NaN), as only a file written by hand has. The database
            # can't keep it, whatever the setting would have made of it
            skipped.append(k)
            continue
        if setup.cant_be(k, new):               # an address with a slip in it, which Settings doesn't take either
            skipped.append(k)
            continue
        if k == "homes_folder" and accounts.left_open(accounts.spelled(new)):       # nor another place for the private folders while there's something in them
            skipped.append(k)
            continue
        out[k] = v
    return out, skipped


def _settings(conn, f):
    """The file's settings that can be loaded, and the names of the others. An Admin's file has lists without what names a locked folder,
    and nothing in it says which (export): that stays in them here. Else it wouldn't go off-site any more, say, and nobody would know."""
    from . import setup
    out, skipped = _clean_settings(f.get("settings"))
    if f.get("made_by") == "admin":
        setup._reload(conn)
        said, here = setup.instead(conn, admin=True), {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
        for k, v in out.items():
            if isinstance(said.get(k), list):
                v = setup._with_unsaid(k, v, said[k])
            out[k] = here[k] if k in here and config.SETTINGS[k][1](v) == config.current(k) else v          # no change, however it was typed
    return out, skipped


def plan(conn, f, secret=None, replace=False):
    """What importing would change, section by section."""
    settings, skipped = _settings(conn, f)
    if secret:
        s2, _ = _clean_settings(secret, allow_secret=True)
        settings.update(s2)
    have = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    changed = sorted(k for k, v in settings.items() if have.get(k) != v)

    def names(sql):
        return {r["name"].lower() for r in conn.execute(sql)}

    def here(section):
        """How many of what's here go, for the page to say so: above all where the file has none to put in their place."""
        if not _swapped(f, section, replace):
            return {}
        if section == "review_views":
            return {"here": len(_views_here(conn))}
        return {"here": conn.execute(f"SELECT count(*) AS n FROM {section}").fetchone()["n"] if _table(conn, section) else 0}

    def count(section, existing, key=lambda x: str(x.get("name", "")).strip().lower()):
        items = [x for x in _list(f, section) if key(x)]
        new = [x for x in items if replace or key(x) not in existing]
        return {"in_file": len(items), "add": len(new), **here(section)}

    rule_key = lambda x: f"{str(x.get('name', '')).strip().lower()}|{x.get('pattern', '')}" if x.get("pattern") else ""
    rules_have = {f"{r['name'].lower()}|{r['pattern']}" for r in conn.execute("SELECT name, pattern FROM rules")}
    search_key = lambda x: str(x.get("name", "")).strip().lower() if isinstance(x.get("params"), dict) else ""        # apply() leaves out the others
    found = 0
    paths = [x.get("path") for x in _list(f, "play_positions")] + \
            [p for pl in _list(f, "playlists") for p in (pl.get("songs") or []) if isinstance(p, str)]
    paths = [p for p in paths if isinstance(p, str)][:20000]
    if paths:
        found = conn.execute("SELECT count(DISTINCT path) AS n FROM items WHERE path = ANY(%s)", (list(set(paths)),)).fetchone()["n"]
    props = count("properties", names("SELECT name FROM properties") if _table(conn, "properties") else set())
    if _homeless(conn, f, "properties"):            # without the add-on they stay in the file, however many of them would be new
        props.update(needs=ADDON["properties"])
    when, by = (x if isinstance(x, str) else None for x in (f.get("made"), f.get("onenas")))        # by hand, too, anything may stand there
    return {
        "made": when, "onenas": by, "replace": replace,
        "has_secrets": isinstance(f.get("secrets"), dict), "secrets_opened": bool(secret),
        "settings": {"in_file": len(settings), "change": changed, "skipped": skipped},
        "rules": count("rules", rules_have, rule_key),
        "saved_searches": count("saved_searches", names("SELECT name FROM saved_searches"), search_key),
        "properties": props,
        "playlists": count("playlists", names("SELECT name FROM playlists")),
        "review_views": {"in_file": len(_views(f)), **here("review_views")},
        "play_positions": {"in_file": len(_list(f, "play_positions"))},
        "files_found": {"of": len(set(paths)), "found": found},
        "browser": bool(_look(f.get("browser"))),
    }


def _str(v, n=500):
    return str(v or "").strip()[:n]


def _arr(v, n=200):
    return [str(x)[:500] for x in v][:n] if isinstance(v, list) else []


def apply(conn, f, secret=None, replace=False, parts=SECTIONS):
    from . import accounts, setup
    done = {}
    if "settings" in parts:
        settings, _ = _settings(conn, f)
        if secret:
            s2, _ = _clean_settings(secret, allow_secret=True)
            settings.update(s2)
        for k, v in settings.items():
            if k == "homes_folder":
                accounts.homes_elsewhere(conn, config.SETTINGS[k][1](v))
            setup._save(conn, k, v)
        done["settings"] = len(settings)
    if "rules" in parts:
        if _swapped(f, "rules", replace):
            conn.execute("DELETE FROM rules")
        have = {f"{r['name'].lower()}|{r['pattern']}" for r in conn.execute("SELECT name, pattern FROM rules")}
        n = 0
        for r in _list(f, "rules"):
            name, pat = _str(r.get("name"), 200), _str(r.get("pattern"), 1000)
            if not name or not pat or f"{name.lower()}|{pat}" in have:
                continue
            field = r.get("field") if r.get("field") in ("name", "path", "text", "any") else "any"
            mt = r.get("match_type") if r.get("match_type") in ("contains", "regex", "ext") else "contains"
            try:
                prio = max(-2 ** 31, min(2 ** 31 - 1, int(r.get("priority", 100))))      # what the column holds: 0 or less is a place too
            except (TypeError, ValueError, OverflowError):
                prio = 100
            conn.execute("""INSERT INTO rules (name, enabled, field, match_type, pattern, set_category, add_tags, target_folder, priority)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                         (name, r.get("enabled") is not False, field, mt, pat, _str(r.get("set_category"), 200) or None,
                          _arr(r.get("add_tags"), 50), _str(r.get("target_folder"), 1000) or None, prio))
            n += 1
        done["rules"] = n
    if "saved_searches" in parts:
        swap, here = _swapped(f, "saved_searches", replace), _by_name(conn, "saved_searches")
        n = 0
        for s in _list(f, "saved_searches"):
            name = _str(s.get("name"), 200)
            if not name or not isinstance(s.get("params"), dict) or (name.lower() in here and not swap):
                continue
            # what it looks for, as texts: the way Save search keeps it (routes/search.py), and all that the pages can read
            look, same = Jsonb({k: str(v) for k, v in s["params"].items() if v not in (None, "")}), here.get(name.lower())
            # The bell comes on when the file has it on (one from an older OneNAS says nothing of it). A bell that's on here
            # stays on whatever the file says: the alerts somebody has set up since it was made would stop without a word
            bell = s.get("watch") is True
            if same:                                 # it tells of files from now on when it has just come on, or looks for something else now
                conn.execute("""UPDATE saved_searches SET name = %s, params = %s, watch = watch OR %s,
                                watch_last_id = CASE WHEN params = %s AND (watch OR NOT %s) THEN watch_last_id
                                                     ELSE (SELECT coalesce(max(id), 0) FROM items) END
                                WHERE id = %s""", (name, look, bell, look, bell, same.pop(0)))
            else:                                    # one that comes with its bell on tells of files from now on, not of all that are here
                conn.execute("""INSERT INTO saved_searches (name, params, watch, watch_last_id)
                                VALUES (%s, %s, %s, CASE WHEN %s THEN (SELECT coalesce(max(id), 0) FROM items) END)""", (name, look, bell, bell))
            n += 1
        if swap:
            conn.execute("DELETE FROM saved_searches WHERE id = ANY(%s)", ([i for left in here.values() for i in left],))
        done["saved_searches"] = n
    if "review_views" in parts and isinstance(f.get("review_views"), list):
        views = [] if replace else _views_here(conn)
        have = {str(v.get("name", "")).lower() for v in views if isinstance(v, dict)}
        views = (views + [v for v in _views(f) if v["name"].lower() not in have])[:30]          # Review keeps thirty
        db.set_state(conn, "review_views", json.dumps(views))
        done["review_views"] = len(views)
    if "properties" in parts and _table(conn, "properties"):
        swap, here = _swapped(f, "properties", replace), _by_name(conn, "properties")
        n = 0
        for p in _list(f, "properties"):
            name = _str(p.get("name"), 200)
            if not name or (name.lower() in here and not swap):
                continue
            says, same = (name, _str(p.get("address")), _arr(p.get("folders")), _arr(p.get("keywords"))), here.get(name.lower())
            if same:
                conn.execute("UPDATE properties SET name = %s, address = %s, folders = %s, keywords = %s WHERE id = %s", (*says, same.pop(0)))
            else:
                conn.execute("INSERT INTO properties (name, address, folders, keywords) VALUES (%s, %s, %s, %s)", says)
            n += 1
        if swap:
            conn.execute("DELETE FROM properties WHERE id = ANY(%s)", ([i for left in here.values() for i in left],))
        done["properties"] = n
    if "playlists" in parts:
        if _swapped(f, "playlists", replace):
            conn.execute("DELETE FROM playlists")
        have = {r["name"].lower() for r in conn.execute("SELECT name FROM playlists")}
        n = 0
        for pl in _list(f, "playlists")[:500]:
            name = _str(pl.get("name"), 80)
            if not name or name.lower() in have:
                continue
            pid = conn.execute("INSERT INTO playlists (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
            songs = [p for p in (pl.get("songs") or []) if isinstance(p, str)][:2000]
            ids = {r["path"]: r["id"] for r in conn.execute("SELECT id, path FROM items WHERE path = ANY(%s)", (songs,))}
            pos = 0
            for p in songs:
                if p in ids:
                    pos += 1
                    conn.execute("INSERT INTO playlist_items (playlist_id, item_id, pos) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                                 (pid, ids[p], pos))
            n += 1
        done["playlists"] = n
    if "play_positions" in parts:
        n = 0
        for x in _list(f, "play_positions"):
            try:
                at, dur = float(x.get("position")), (
                    float(x["duration"]) if x.get("duration") else None)
            except (TypeError, ValueError, OverflowError):
                continue
            if not (abs(at) < 1e9 and abs(dur or 0) < 1e9):          # no recording is thirty years long, and one such place breaks the whole list
                continue
            n += conn.execute("""INSERT INTO listen_progress (who, item_id, position, duration) SELECT 'owner', id, %s, %s FROM items WHERE path = %s
                                 ON CONFLICT (who, item_id) DO NOTHING""", (max(0.0, at), dur, _str(x.get("path"), 4000))).rowcount
        done["play_positions"] = n
    return done


@router.post("/api/config-backup/preview")
def preview(body: dict = Body(...)):
    f = _load(body)
    secret = unseal(f["secrets"], body["passphrase"]) if body.get("passphrase") and isinstance(f.get("secrets"), dict) else None
    with db.connect() as c:
        return plan(c, f, secret, bool(body.get("replace")))


@router.post("/api/config-backup/restore")
def restore(request: Request, body: dict = Body(...)):
    """Load a settings file. Needs the OneNAS password. By default adds what's missing and keeps
    what's here; {"replace": true} swaps rules, saved searches, properties, playlists and views for the file's
    (a kind the file has no list of stays as it is). "not_loaded" names what stayed out, with the add-on it needs."""
    _need_password(request, body.get("password"))
    f = _load(body)
    secret = unseal(f["secrets"], body["passphrase"]) if body.get("passphrase") and isinstance(f.get("secrets"), dict) else None
    asked = body.get("parts")
    if asked is not None and not (isinstance(asked, list) and all(isinstance(p, str) for p in asked)):         # only a request made by hand
        raise HTTPException(400, f'"parts" should be a list of the parts to load, of these: {", ".join(SECTIONS)}, browser. Leave it out to load all of them.')
    parts = [p for p in (asked or SECTIONS) if p in SECTIONS]
    from . import accounts, setup
    homes = config.HOMES_FOLDER
    with db.connect() as c:
        with c.transaction():
            done = apply(c, f, secret, bool(body.get("replace")), parts)
        setup._reload(c)
        # what the file has for an add-on that isn't added here stayed out: said, so that "loaded" isn't taken for all of it
        left = {k: name for k, name in ADDON.items() if k in parts and _homeless(c, f, k)}
    if config.HOMES_FOLDER != homes:
        accounts.ensure_homes()               # as when it's changed in Settings (setup.put_settings)
    activity.log("settings", "Loaded a settings file (" + ", ".join(f"{v} {LABEL[k]}" for k, v in done.items()) + ")"
                 + (" with passwords and keys" if secret else "")
                 + "".join(f"; its {LABEL[k]} need the {name} add-on and weren't loaded" for k, name in left.items()), request)
    return {"done": done, "not_loaded": left,
            "browser": _look(f["browser"]) if isinstance(f.get("browser"), dict) and "browser" in (asked or ["browser"]) else None}


# ---------------------------------------------------------------- hourly copy for the backups
def write_snapshot():
    try:
        with db.connect() as c:
            out = build(c)
        tmp = SNAPSHOT + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(out, fh, indent=1, default=str)
        os.chmod(tmp, 0o600)
        os.replace(tmp, SNAPSHOT)
    except Exception as e:                       # the state folder may be missing in development
        log.info("settings snapshot not written: %s", e)


def start_snapshots(every=3600):
    def loop():
        time.sleep(30)
        while True:
            write_snapshot()
            time.sleep(every)
    threading.Thread(target=loop, name="settings-snapshot", daemon=True).start()
