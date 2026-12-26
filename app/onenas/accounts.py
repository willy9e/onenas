"""More people on one OneNAS: the owner (the first password) plus accounts the owner makes.

  switches  what an account may do (rights.py): add files, organize, delete, share, use Ask, open add-on pages
  level     where its switches started: viewer, contributor, editor, or an Admin, who runs OneNAS along with the owner
  folders   an account can be kept to some folders; then what works on files from everywhere is closed to it

What each account may call is an allowlist (rights.TABLE): anything not listed is refused, so a new route is
closed to other accounts until it is added there."""
import contextlib
import contextvars
import functools
import json
import logging
import os
import posixpath
import re
import time
import unicodedata
from collections.abc import Iterable
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from . import activity, auth, config, db, organize, rights

router = APIRouter()
log = logging.getLogger("onenas.accounts")

OWNER: dict[str, Any] = {"id": None, "name": "", "role": "owner", "level": "owner", "rights": frozenset(rights.RIGHTS), "folders": []}
CURRENT = contextvars.ContextVar("onenas_user", default=OWNER)
ROLES = ("viewer", "editor")
NAME_OK = re.compile(r"^[\w .'-]{1,40}$", re.UNICODE)
RESTORED = "_restored"          # where folders are put back to from off-site (offsite_files.restore)


def allowed(user, method, path):
    """Whether an account may call this address (rights.TABLE). For one that's about files, whether it may at all: which
    files, and with which switch, is asked where they're known (need)."""
    if user["role"] == "owner":
        return True
    need = rights.need_for(method, path)
    if need is None or need.kind == "owner":
        return False
    if user["role"] == "admin":
        return True
    on = user["rights"] if "rights" in user else rights.LEVELS[user["role"]]
    return need.kind != "admin" and need.rights <= on and (need.limited or not user["folders"])


def current():
    return CURRENT.get()


# ---------------------------------------------------------------- what's kept of an account, and what it comes to
WHAT = "id, name, display, role, level, rights, folders, disabled, turned_off, ends_on"      # what as_account goes by


def live_sql(alias: str = "") -> str:
    """SQL that's true of an account that may be used now: not turned off, and its last day isn't over. The day is the
    NAS's own, where these programs run: the database's can be another."""
    t = f"{alias}." if alias else ""
    return f"(NOT CASE WHEN {t}level IS NULL THEN {t}disabled ELSE {t}turned_off END AND ({t}ends_on IS NULL OR {t}ends_on >= '{date.today().isoformat()}'))"


def as_account(r: dict[str, Any]) -> dict[str, Any]:
    """An account as the rest goes by it, from its row (WHAT). One that an older OneNAS made may do what it could there."""
    level, on = (r["level"], r["rights"]) if r["level"] in rights.LEVELS else rights.adopt(r["role"], r["folders"])
    return {"id": r["id"], "name": r["name"], "display": r["display"], "level": level, "rights": frozenset(on) & frozenset(rights.RIGHTS), "folders": r["folders"],
            "role": level if level in ("admin", "editor") else "viewer"}


def reconcile(conn) -> None:
    """At every start: accounts that an older OneNAS made get a level and switches, and what the owner changed there after
    going back to one counts here too."""
    with conn.transaction():
        for r in conn.execute(f"SELECT {WHAT} FROM users ORDER BY id FOR UPDATE").fetchall():
            level, on, off = r["level"], r["rights"], r["turned_off"]
            if level not in rights.LEVELS:
                (level, on), off = rights.adopt(r["role"], r["folders"]), r["disabled"]
            else:
                was = "editor" if set(on) == set(rights.RIGHTS) else "viewer"
                if r["role"] != was:                       # the owner gave it another one there
                    level, on = rights.adopt(r["role"], r["folders"])
                elif level == "admin" and r["folders"]:
                    level = "editor"                       # kept to some folders there, which no Admin is
                if r["disabled"] != rights.legacy(r["level"], r["rights"], r["folders"], r["ends_on"], off)[1]:
                    off = r["disabled"]                    # turned off there, or on again
            role, disabled = rights.legacy(level, on, r["folders"], r["ends_on"], off)
            now = {"level": level, "rights": rights.ordered(on), "turned_off": off, "role": role, "disabled": disabled}
            if any(r[k] != v for k, v in now.items()):
                conn.execute(f"UPDATE users SET {', '.join(f'{k} = %s' for k in now)} WHERE id = %s", (*now.values(), r["id"]))


def is_owner():
    return CURRENT.get()["role"] == "owner"


def runs_it(u: dict[str, Any] | None = None) -> bool:
    """The owner or an Admin: whoever runs OneNAS, and sees everybody's files."""
    return (u or CURRENT.get())["role"] in ("owner", "admin")


# ---------------------------------------------------------------- folders an account is limited to
def _esc(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------------------------------------------------------------- home folders
# Each account has a private folder, Users/<name> (HOMES_FOLDER). Other accounts don't see it in
# Browse, Search, Coming up or anywhere else; the owner sees everything, as for every folder.
def home_name(name: str) -> str:
    n = re.sub(r"[^\w .'-]+", "", str(name or "")).strip(" .")
    return n or "user"


def home_of(u=None) -> str | None:
    u = u or CURRENT.get()
    if u["role"] == "owner":
        return None
    return f"{config.HOMES_FOLDER}/{home_name(u['name'])}"


def sends_into(u: dict[str, Any], folder: str) -> bool:
    """Whether an account's phone may put files into this folder. One that adds none anywhere else sends into its own."""
    return may("add", folder + "/x", u)


def ensure_home(name: str) -> None:
    """Make an account's home folder (the web container can write; it's fine if it already exists). One that's there as kim
    for the account Kim, on a disk that takes the two for one, becomes Kim: its files are listed by the name the disk has
    for it, and under any but its own an account doesn't find them. (Up to v0.23.19 a new name for an account left it so.)"""
    from . import organize
    top, home = os.path.join(config.DATA_ROOT, config.HOMES_FOLDER), home_name(name)
    try:
        organize.make_dirs(os.path.join(top, home))
        there = os.listdir(top)
        was = [] if home in there else [n for n in there if n.casefold() == home.casefold() and _one_folder(os.path.join(top, n), os.path.join(top, home))]
        if was:
            with db.connect() as c:
                if any(home_name(n) == was[0] for n in _same_home(c, name)):
                    return                      # another account's too (both from before _home_free), and called after that one
                organize.move(c, f"{config.HOMES_FOLDER}/{was[0]}", f"{config.HOMES_FOLDER}/{home}", "home", unique=False)
    except organize.Taken:
        pass                                    # it had been getting that name when OneNAS stopped, and has it by now (organize._begin)
    except (organize.MoveError, OSError) as e:
        log.warning("couldn't make the home folder for %s: %s", name, e)


def _same_home(conn, name: str, but: int | None = None) -> list[str]:
    """The other accounts whose home folder this name would have too. Names only have to differ to be
    two accounts, but a dot or a space at either end isn't part of the folder's name: Ann and Ann. are
    both Users/Ann, and each would see the other's private files."""
    # some disks don't tell Ann from ann, or one way of writing é from the other
    key = lambda n: unicodedata.normalize("NFC", home_name(n)).casefold()
    return [r["name"] for r in conn.execute("SELECT id, name FROM users ORDER BY id").fetchall() if r["id"] != but and key(r["name"]) == key(name)]


PROFILE = ("name", "login", "email")            # of the owner, in state as owner_<key>


def owner_profile(conn) -> dict[str, str]:
    """The owner's name, the name to sign in with, and email; "" for each that was never given."""
    rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM state WHERE key = ANY(%s)", ([f"owner_{k}" for k in PROFILE],))}
    return {k: rows.get(f"owner_{k}") or "" for k in PROFILE}


def is_owners(conn, name: str) -> bool:
    """Whether somebody who signs in with this name is the owner. An account that has it too (out of a restored backup) keeps it:
    the owner gets in with "owner", and with no name."""
    login = owner_profile(conn)["login"]
    return bool(login) and login.lower() == name.lower() and not conn.execute("SELECT 1 FROM users WHERE lower(name) = lower(%s)", (name,)).fetchone()


def shown_name(name: Any) -> str:
    out = " ".join(str(name or "").split())
    if len(out) > 60:
        raise HTTPException(400, "Use a name of up to 60 characters")
    return out


def clean_profile(body: dict[str, Any], had: dict[str, str]) -> dict[str, str]:
    """The owner's details with what's sent of them, checked."""
    from .reset import EMAIL
    p = {k: had[k] if k not in body else shown_name(body[k]) if k == "name" else str(body[k] or "").strip() for k in PROFILE}
    if not p["name"]:
        raise HTTPException(400, "Fill in your name")
    if not NAME_OK.match(p["login"]):
        raise HTTPException(400, "Use a sign-in name of 1 to 40 letters, numbers, spaces, dots or dashes")
    if p["email"] and not EMAIL.match(p["email"]):
        raise HTTPException(400, "That doesn't look like an email address")
    return p


def save_profile(conn, p: dict[str, str]) -> None:
    if conn.execute("SELECT 1 FROM users WHERE lower(name) = lower(%s)", (p["login"],)).fetchone():
        raise HTTPException(409, "An account here signs in with that name already. Pick another.")
    with conn.transaction():
        for k in PROFILE:
            db.set_state(conn, f"owner_{k}", p[k])


def _home_free(conn, name: str, but: int | None = None) -> None:
    """Refuse a name whose home folder another account already has, or that the owner signs in with."""
    if owner_profile(conn)["login"].lower() == name.lower():
        raise HTTPException(409, "The owner signs in with that name. Pick another.")
    same = _same_home(conn, name, but)
    if any(n.lower() == name.lower() for n in same):
        raise HTTPException(409, "There's already an account with that name")
    if same:
        raise HTTPException(409, f"That name would share its private folder ({config.HOMES_FOLDER}/{home_name(same[0])}) with the account {same[0]}. Pick another name.")


def _end_old_links(conn, name: str) -> None:
    """For an account that's about to get this name: a link knows its maker by the name, and didn't always go along with a new
    one. What was left under this one is refused while no account has it (shares.say_stopped), and isn't this account's either."""
    for t in ("shares", "upload_links"):
        conn.execute(f"""UPDATE {t} SET revoked_at = now() WHERE created_by = %s AND revoked_at IS NULL
                         AND NOT EXISTS (SELECT 1 FROM users WHERE name = created_by)""", (name,))


def _one_folder(a: str, b: str) -> bool:
    """Are these two the same folder on this disk? One that doesn't tell Ann from ann says so here; to most
    they are two, however alike the names are."""
    try:
        return os.path.samefile(a, b)
    except FileNotFoundError:
        return False


def shared_with(u) -> list[str]:
    """Folders other accounts shared with this one (albums.py; loaded with the session)."""
    return list(u.get("shared") or [])


@functools.lru_cache(maxsize=4096)
def _alike(path: str) -> str:
    """The same for every way of writing a path that some disk takes for one: capitals, an é made of one
    character or of two, a dot or a space at the end of a name."""
    return "/".join(n.rstrip(" .") for n in unicodedata.normalize("NFC", path).casefold().split("/"))


def _in(path: str, folders: Iterable[str]) -> bool:
    """One of these folders, or something in one. Also when it's written otherwise and the disk says it's the
    same folder: some take users/dad for Users/Dad (a TrueNAS dataset made for SMB, an exFAT or NTFS drive),
    and what's private or locked would be open to whoever leaves out a capital."""
    for f in folders:
        if path == f or path.startswith(f + "/"):
            return True
        head = "/".join(path.split("/")[:f.count("/") + 1])
        if _alike(head) == _alike(f):
            try:
                if os.path.samefile(os.path.join(config.DATA_ROOT, head), os.path.join(config.DATA_ROOT, f)):
                    return True
            except (OSError, ValueError):       # only one of the two is there: this disk tells them apart
                pass
    return False


def spelled(folder: str) -> str:
    """A folder's path with each name as the disk has it. Some take users for Users, but scans list what's in there by the
    one name it has, and lists go by the letters."""
    at = ""
    for name in folder.split("/"):
        here = posixpath.join(at, name)
        try:
            names = os.listdir(os.path.join(config.DATA_ROOT, at))
        except OSError:                         # one that may be gone through but not listed
            names = [name]
        if name not in names:
            alike = (posixpath.join(at, n) for n in names if _alike(n) == _alike(name))
            here = next((p for p in alike if organize._same_file(p, here)), here)
        at = here
    return at


def among_homes(path: str) -> str:
    """The path of something in the folder that all private ones are in, by that one's own name (follow_homes): it may have
    been typed otherwise. Under another it would be listed for everybody."""
    n = config.HOMES_FOLDER.count("/") + 1
    parts = path.split("/")
    return "/".join([config.HOMES_FOLDER, *parts[n:]]) if parts[n:] and _in("/".join(parts[:n]), [config.HOMES_FOLDER]) else path


def before_moved(path: str) -> str:
    """Where a file in the Trash or among the kept originals came from: a private one is still private there."""
    for top in ("_to_delete/", "_originals/"):
        if path.startswith(top):
            return path[len(top):]
    return path


def _others_home(path: str, u) -> bool:
    """Inside another account's home folder, or in what was put back from off-site (and not a folder of it shared with this one)? That can
    be from any folder, somebody's private one too, and lies where nothing tells whose it is: it's the owner's to give."""
    path = before_moved(path)
    if runs_it(u) or _in(path, shared_with(u)):
        return False
    if _in(path, [RESTORED]):
        return not _in(path, u["folders"])
    if not _in(path, [config.HOMES_FOLDER]):
        return False
    rest = "/".join(path.split("/")[config.HOMES_FOLDER.count("/") + 1:])
    if "/" not in rest and not rest:
        return False
    first = rest.split("/", 1)[0]
    return first != home_name(u["name"])


def left_open(to: str) -> str | None:
    """An account whose files the others could open if the setting said from now on that the private folders are in `to`: it
    moves none, and one that stays behind is a folder like any other. (With another name or place in Browse, the folder
    they're all in takes everything along, and the setting follows it: folder_moved.)"""
    if to == config.HOMES_FOLDER:
        return None
    with db.connect() as c:
        names = [r["name"] for r in c.execute("SELECT name FROM users ORDER BY id").fetchall()]
        return next((n for n in names if _has_files(c, f"{config.HOMES_FOLDER}/{home_name(n)}")), None)


def _has_files(conn, folder: str) -> bool:
    """By the index, for a drive that's away just now, and by the disk, for what no scan has met yet."""
    from . import scanner
    if conn.execute("SELECT 1 FROM items WHERE path LIKE %s LIMIT 1", (_esc(folder) + "/%",)).fetchone():
        return True
    for _, dirs, files in os.walk(os.path.join(config.DATA_ROOT, folder)):
        dirs[:] = [d for d in dirs if not scanner.excluded(d)]              # what the NAS or a computer puts there by itself
        if any(not scanner.excluded(f) for f in files):
            return True
    return False


def home_in(path: str) -> str | None:
    """The private folder a path lies in, whosever it is and whoever asks: "Users/Dad". None when it's in nobody's."""
    homes = config.HOMES_FOLDER + "/"
    name, inside, _ = path[len(homes):].partition("/") if path.startswith(homes) else ("", "", "")
    return homes + name if inside else None


def whose_home(conn, path: str) -> str | None:
    """The account that has this folder as its private one, turned off or not. None when it's nobody's, or no longer: that of
    an account that was deleted is a folder like any other."""
    if path.count("/") != config.HOMES_FOLDER.count("/") + 1:
        return None
    names = [r["name"] for r in conn.execute("SELECT name FROM users ORDER BY id").fetchall()]
    return next((n for n in names if _in(path, [f"{config.HOMES_FOLDER}/{home_name(n)}"])), None)


def my_folders(u=None) -> list[str]:
    """A folder-limited account's folders, and its home."""
    u = u or CURRENT.get()
    f = list(u["folders"])
    h = home_of(u)
    return f + ([h] if h else []) + shared_with(u) if f else f


def by_key(conn, who: str) -> dict[str, Any] | None:
    """The account "owner" or "user:<id>", with what it may see right now. None if it's gone or turned off."""
    if who == "owner":
        return OWNER
    return _with_shares(conn, "id = %s", int(who.split(":")[1]))


def by_name(conn, name: str) -> dict[str, Any] | None:
    """The same by its name, as links keep it (the owner's is empty)."""
    return _with_shares(conn, "name = %s", name) if name else OWNER


def _with_shares(conn, where: str, v) -> dict[str, Any] | None:
    from . import scanner
    r = conn.execute(f"""SELECT {WHAT}, ARRAY(SELECT path FROM folder_shares WHERE user_id = users.id) AS shared
                         FROM users WHERE {where} AND {live_sql()}""", (v,)).fetchone()
    return {**as_account(r), "shared": r["shared"], "shut": sorted(scanner.locked_roads(conn))} if r else None


def without_shares(u: dict[str, Any]) -> dict[str, Any]:
    """The account without what others shared with it: that isn't its own to pass on."""
    return {**u, "shared": []}


def link_maker(conn, made_by: str, making: str) -> dict[str, Any] | None:
    """The account that made a link, for as long as it could make one (`making` is where that's asked)."""
    u = by_name(conn, made_by)
    return u if u and allowed(u, "POST", making) else None


def link_reaches(maker: dict[str, Any], path: str, making: str) -> bool:
    """Whether the account that made a link may do with this file or folder what the link lets others do."""
    return in_scope(path, maker) and (making != "/api/upload-links" or may("add", posixpath.join(path, "x"), maker))


def link_stands(conn, made_by: str, path: str, making: str) -> bool:
    """Whether a link still holds: whoever made it could make it today."""
    u = link_maker(conn, made_by, making)
    return u is not None and link_reaches(u, path, making)


def shut_to(u) -> list[str]:
    """The other roads to a drive that's locked, where files may still be listed (scanner.locked_roads; loaded with the
    session). What's locked is the owner's alone, also what was shared with this account, or its own folder, before."""
    return u.get("shut") or []


def scope_sql(col="path", u=None):
    """SQL (and parameters) that keeps an account to what it may see: its folders if it's limited to
    some, and never another account's home folder, what was put back from off-site, nor a locked drive.
    Empty for the owner; an Admin sees all but the locked drive."""
    u = u or CURRENT.get()
    if u["role"] == "owner":
        return "", []
    sql, args = "", []
    f = my_folders(u)
    if f:
        sql += " AND (" + " OR ".join(f"{col} LIKE %s" for _ in f) + ")"
        args += [_esc(x) + "/%" for x in f]
    if runs_it(u):
        for x in shut_to(u):
            sql += f" AND {col} NOT LIKE %s"
            args.append(_esc(x) + "/%")
        return sql, args
    given = shared_with(u) + [x for x in u["folders"] if _in(x, [RESTORED])]
    sql += f" AND (NOT ({col} LIKE %s AND {col} NOT LIKE %s) AND {col} NOT LIKE %s" + "".join(f" OR {col} LIKE %s" for _ in given) + ")"
    args += [_esc(config.HOMES_FOLDER) + "/_%", _esc(home_of(u) or "") + "/%", _esc(RESTORED) + "/%"] + [_esc(x) + "/%" for x in given]
    for x in shut_to(u):
        sql += f" AND {col} NOT LIKE %s"
        args.append(_esc(x) + "/%")
    return sql, args


def in_scope(path, u=None):
    u = u or CURRENT.get()
    if _in(path or "", shut_to(u)) or _others_home(path or "", u):
        return False
    f = my_folders(u)
    return not f or any(path == x or path.startswith(x + "/") for x in f)


# ---------------------------------------------------------------- what an account may do with a file
WORDS = {"add": "add files", "organize": "change or move files", "delete": "delete files", "share": "share files", "ask": "use Ask", "addons": "open add-on pages"}


def _really(path: str, right: str, u: dict[str, Any]) -> str:
    """Where something is that an account would do this to: with a link on the way that's another place than the path says
    (files._leads). A link itself is where it lies, as only the link is renamed, moved or deleted; what's shared by one is what
    it leads to. An account's own folder is its own as well when a link in its place leads to all of it, on another drive."""
    from . import files
    folder, name = (path, "") if right == "share" else posixpath.split(path)
    full = os.path.join(files._root(), folder)
    if os.path.realpath(full) == os.path.normpath(full):            # nearly always: no link
        return path
    at, home = posixpath.normpath(posixpath.join(files._leads(folder, who=u), name)), home_of(u) or ""
    own = files._leads(home, who=u)
    return home + at[len(own):] if home and f"{at}/".startswith(own + "/") else at


def why_not(right: str, *paths: str, u: dict[str, Any] | None = None) -> str:
    """What stands in the way of an account doing this to these files or folders, in words; "" when nothing does. For
    something that's to be put into a folder: the folder's path with a name after it. In its own private folder an account
    needs no switch, but a link in there may lead out of it (_really). What somebody shared with it from theirs is for looking
    at, whatever its switches."""
    u = u or CURRENT.get()
    if runs_it(u):
        return ""
    home = home_of(u) or ""
    for path in paths:
        was = before_moved(path)
        if not in_scope(was, u):
            return "Your account can't open that folder"
        places = (was, _really(was, right, u))
        if all(_in(p, [home]) for p in places):
            continue
        # (Of one that wasn't, it isn't said that a link leads there: to this account it's not found, files._in_reach)
        if any(_in(p, [config.HOMES_FOLDER]) and not _in(p, [home]) and in_scope(p, u) for p in places):
            return "That's in somebody's private folder. It was shared with you to look at"
        if right not in u["rights"]:
            return f"Your account can't {WORDS[right]} there. Ask the owner"
    return ""


def may(right: str, path: str, u: dict[str, Any] | None = None) -> bool:
    return not why_not(right, path, u=u)


def need(right: str, *paths: str) -> None:
    """Refuse what the signed-in account may not do to these files (why_not). Every address that rights.TABLE calls "file"
    comes through here, or through may or why_not."""
    if why := why_not(right, *paths):
        raise HTTPException(403, why)


def undoing(was: str, now: str) -> tuple[str, ...]:
    """What still has to be allowed to take back a move that this account sees (in_view), for why_not: what came from the Trash or
    went into it is about deleting, where it is outside of it. Whose a place in the Trash is goes by who put it there (in_view),
    and not by its path: that can have the name of somebody else's private folder by now."""
    live = [p for p in (was, now) if not p.startswith("_to_delete/")]
    return ("organize", *live) if len(live) == 2 else ("delete", *(live or (was, now)))


def scope_items() -> tuple[str, list]:
    """Put before a query (and its parameters first), makes `items` in it only what this account may see:
    for counts and totals over everything. Empty for the owner."""
    sc, sp = scope_sql()
    return (f"WITH items AS (SELECT * FROM items WHERE true{sc}) ", sp) if sc else ("", [])


ITEM = re.compile(r"/api/items/(\d{1,18})(?:/.*)?")


def item_open(user, path: str) -> bool:
    """Every /api/items/<number>… is checked before it runs (api.py), so none can forget to."""
    m = ITEM.fullmatch(path)
    if not m or user["role"] == "owner":
        return True
    CURRENT.set(user)                       # in this call's own copy of the context (run_in_threadpool)
    with db.connect() as c:
        row = c.execute("SELECT path FROM items WHERE id = %s", (int(m[1]),)).fetchone()
    return not row or in_scope(row["path"])


def visible(rows, key="path"):
    """Rows whose file this account may see."""
    if CURRENT.get()["role"] == "owner":
        return rows
    return [r for r in rows if in_scope(r[key] or "")]


def check_path(path):
    if not in_scope(path or ""):
        raise HTTPException(404, "not found")


def seen(conn, ids) -> list[int]:
    """Of these files, by number, those this account may see: not one in someone else's private folder, nor a
    sensitive picture when it hides those. For what's done to files by their numbers, which are easily guessed."""
    from . import sensitive
    rows = conn.execute(f"SELECT id, path FROM items WHERE id = ANY(%s){sensitive.sql()}", (list(ids),)).fetchall()
    ok = {r["id"] for r in visible(rows)}
    return [i for i in dict.fromkeys(ids) if i in ok]


def put_away(path: str) -> bool:
    """In a folder that scans leave out and Browse never lists, for all but the owner: the Trash, the originals of scans,
    earlier versions, the NAS's recycle bin, the main folder where a volume has it inside. What's in there is, or was,
    in some folder that this account may not see. And OneNAS's own folder: a backup in there is everybody's (own.py)."""
    from . import own
    if is_owner():
        return False
    if own.has(path):
        return True
    if runs_it():
        return False
    from . import scanner, storage, versions
    with db.connect() as c:
        vols, again = {d["name"] for d in storage.configured(c)}, scanner.main_twice(c)
    if _in(path, [*again, *scanner.ALWAYS_SKIP]):       # those two at the top: a folder of that name further down is somebody's own
        return True
    aside, above = scanner.SYSTEM_DIRS | {versions.DIR}, ""
    for p in path.split("/"):
        here = posixpath.join(above, p)
        if scanner.excluded(p) or scanner.system_here(above, p, vols) or _in(here, [posixpath.join(above, a) for a in aside]):
            return True
        above = here
    return False


def check_whole(path):
    """For what's done to a folder with all that's in it: sharing, renaming, moving, deleting it. Every account
    may open the folder all private folders are in, to get to its own, but the others in there aren't its to
    take along: renamed or moved they'd be private no more. Nor would what's put away (put_away)."""
    check_path(path)
    if put_away(path):
        raise HTTPException(404, "not found")
    if not runs_it() and (not path or _in(config.HOMES_FOLDER, [path])):
        real = "/".join(config.HOMES_FOLDER.split("/")[:path.count("/") + 1])      # as it's spelled, however it was asked for
        raise HTTPException(400, f"Everybody's private folders are in {real}, so only the owner can do that")


def check_own(path: str) -> None:
    """For passing something on: not what someone else shared with this account."""
    if not in_scope(path, without_shares(CURRENT.get())):
        raise HTTPException(403, "That was shared with you. Only whose it is can share it further")


# A suggestion or a move names two places: where a file was and where it goes. An account may know of it only
# when it may see both, and to all but the owner a locked folder isn't there (locked.py).
def view_sql(conn, *cols):
    """SQL (and parameters) that keeps rows whose paths in all these columns this account may see. Empty for
    the owner. The same answer as in_view, also for a folder's own path. (A place in the Trash passes: the other
    column of such a row says where the file was, or went back to.)"""
    if is_owner():
        return "", []
    from . import locked
    shut = [_esc(f) + "/%" for f in locked.folders(conn)]
    sql, args = "", []
    for col in cols:
        sc, sp = scope_sql(f"({col} || '/')")
        sql += sc + f" AND NOT ({col} || '/') LIKE ANY(%s::text[])"
        args += [*sp, shut]
    return sql, args


def sight(conn):
    """in_view for many, one after the other: the locked folders are read once. A place in the Trash or among the kept
    originals doesn't count beside the one a file came from or went to: that one follows an account's new name."""
    if is_owner():
        return lambda *paths: True
    from . import locked
    shut = locked.folders(conn)

    def sees(*paths):
        came = {p or "": before_moved(p or "") for p in paths}
        return all(in_scope(p) and not locked.is_locked(conn, p, shut) for p in [p for p, was in came.items() if p == was] or came.values())
    return sees


def in_view(conn, *paths):
    """Whether this account may see all of these paths."""
    return sight(conn)(*paths)


# ---------------------------------------------------------------- a folder that's somewhere else now, or called something else
def _at(went: dict[str, str], path: str, typed: bool = False) -> str | None:
    """Where a place is by now, when it's one of these ({where it was: where it is}) or in one. `typed`: somebody wrote it to
    find files by, which works whatever the capitals."""
    for old, new in went.items():
        head = "/".join(path.split("/")[:old.count("/") + 1])
        if head == old or typed and _alike(head) == _alike(old):
            return new + path[len(head):]
    return None


def _makers(conn) -> dict[str, dict[str, Any]]:
    """Every account, one that's turned off too: by its name, as links keep it, and by its number, as the rest does. Without
    what others shared with it (without_shares)."""
    users = [as_account(r) for r in conn.execute(f"SELECT {WHAT} FROM users").fetchall()]
    return {**{r["name"]: r for r in users}, **{f"user:{r['id']}": r for r in users}, "": OWNER, "owner": OWNER}


def _goes_along(u: dict[str, Any] | None, was: str, now: str, private: bool) -> bool:
    """Whether what an account made of a folder or a file goes along with it to its new place. Into a private folder only what's
    its own account's: whoever puts something in there means it to be private, and isn't told who has a link to it. Else not
    where the account may not go itself, if it could before. `private`: what's in Users is somebody's own (has_homes)."""
    home = home_in(now + "/") if private else None
    if u and home and home != home_in(was + "/"):
        return home_of(u) == home
    return bool(u) and (in_scope(now, u) or not in_scope(was, u))


def shares_moved(conn, went: dict[str, str], whole: bool = False, fresh: bool = True) -> None:
    """A folder or a file has another name or another place now ({where it was: where it is}). The links to it and to what's in
    it go along, those for putting files there too, and so do the accounts it's shared with. What can't (_goes_along) ends,
    and so does what still points to the new place: it's of something that was there before."""
    there = [new for old, new in went.items() if fresh and not organize._same_file(old, new)]
    makers, live, ended = _makers(conn), "revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())", 0
    private = has_homes(conn)
    for table, col, by, stands in (("shares", "path", "created_by", live), ("upload_links", "folder", "created_by", live), ("folder_shares", "path", "from_who", "true")):
        goes: dict[int, str] = {}
        ends: list[int] = []
        rows = conn.execute(f"SELECT *, {col} AS was, {by} AS by, {stands} AS stands FROM {table} ORDER BY id").fetchall()
        for r in rows:
            now = _at(went, r["was"])
            if now and (whole or _goes_along(makers.get(r["by"]), r["was"], now, private)):
                goes[r["id"]] = now
            elif r["stands"] and (now or any(r["was"] == p or r["was"].startswith(p + "/") for p in there)):
                ends.append(r["id"])
        ended += len(ends)
        if table != "folder_shares":
            for i, now in goes.items():
                conn.execute(f"UPDATE {table} SET {col} = %s WHERE id = %s", (now, i))
            conn.execute(f"UPDATE {table} SET revoked_at = now() WHERE id = ANY(%s)", (ends,))
            continue
        # All out of the way first: two folders that changed places can be shared with the same person
        conn.execute("DELETE FROM folder_shares WHERE id = ANY(%s)", ([*goes, *ends],))
        for r in rows:
            if r["id"] in goes:
                conn.execute("""INSERT INTO folder_shares (id, path, user_id, from_who, created_at) VALUES (%s, %s, %s, %s, %s)
                                ON CONFLICT (path, user_id) DO NOTHING""", (r["id"], goes[r["id"]], r["user_id"], r["from_who"], r["created_at"]))
    if ended:
        activity.log("security", f"Ended {ended} share{'s' if ended != 1 else ''} as " + ", ".join(f"{old} became {new}" for old, new in went.items()), conn=conn, who="")


def folder_made(conn, path: str) -> None:
    """Somebody made a new folder. What was shared of an earlier one of that name (it's in the Trash, or was deleted over the
    network) was never meant for this one: that ends, as it does when another folder gets the name (shares_moved). A link for
    putting files there goes on: it shows nothing, and the folder may be there again for its sake."""
    from . import storage
    if path.split("/")[0] in storage.offline(conn):         # what was shared is on that drive, and comes back with it
        return
    at = organize._at_or_in(path)
    n = conn.execute("UPDATE shares SET revoked_at = now() WHERE revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now()) AND (path = %s OR path LIKE %s)", at).rowcount
    n += conn.execute("DELETE FROM folder_shares WHERE path = %s OR path LIKE %s", at).rowcount
    if n:
        activity.log("security", f"Ended {n} share{'s' if n != 1 else ''} of an earlier folder called {path}", conn=conn, who="")


def folder_moved(conn, went: dict[str, str], whole: bool = False, fresh: bool = True) -> None:
    """Folders have another name or another place now ({where each was: where it is}). What goes by a folder's path goes along:
    what's shared of it (shares_moved), the accounts that are kept to it, the phones that send there, what's locked in it, and
    what files into it or looks in it. Left as it was, it would be lost, and there again as soon as another folder gets the
    old name, for people who were never meant to have that one.
    A phone, a rule or an option that can't go along (_goes_along) stays with the old name, so that nobody else's files begin
    to land in a private folder. `whole`: it's a private folder itself, with its account's new name, and all of it goes along.
    `fresh`: nothing else was at the new place, as is so after each of OneNAS's own moves.
    (Whoever calls this reads the settings again when it's stored: config.refresh.)"""
    from . import cloud, locked, prefs, rules, setup
    conn.execute("SELECT pg_advisory_xact_lock(770233)")        # one at a time: lists are read here, and written back
    for r in conn.execute("SELECT id, folders FROM users WHERE folders <> '{}' ORDER BY id FOR NO KEY UPDATE").fetchall():
        kept_to = list(dict.fromkeys(_at(went, f) or f for f in r["folders"]))
        if kept_to != r["folders"]:
            conn.execute("UPDATE users SET folders = %s WHERE id = %s", (kept_to, r["id"]))
    saved = lambda f: f"/{f}/" if f != f.strip() else f         # as settings are read, a name between slashes keeps the spaces at its ends
    homes, private = _at(went, config.HOMES_FOLDER), has_homes(conn)
    if homes and not private and config.HOMES_FOLDER in went and _alike(homes) != _alike(config.HOMES_FOLDER):
        homes = None                            # without accounts, Users is a folder like the others: the first one's isn't made in there
    if homes:                                   # the one with all private folders in it: they're private under its new name, too
        # One of several can have the name now that another one had: they go by way of places that no file has (movein.folder)
        aside = {old: f"\x01{n}" for n, old in enumerate(went)} if len(went) > 1 else {}
        for old, new in [*aside.items(), *((aside.get(old, old), new) for old, new in went.items())]:
            _past_follows(conn, old, new)
        setup._save(conn, "homes_folder", saved(homes))
        whole = True
    # What's in a folder that's left out is in nobody's index, and stays out. An app's folder that's wanted in there all the same stays in
    for key in ("exclude_folders", "app_files_keep"):
        if r := conn.execute("SELECT value FROM settings WHERE key = %s FOR UPDATE", (key,)).fetchone():
            listed = config.SETTINGS[key][1](r["value"])
            if (now_listed := [_at(went, f) or f for f in listed]) != listed:
                setup._save(conn, key, [saved(f) for f in now_listed])
    shares_moved(conn, went, whole, fresh)      # after the accounts, as it goes by what each may see
    if homes:
        _unshare_homes(conn, homes)             # they can be in a folder now that somebody shares
    makers = _makers(conn)

    def along(path: str, by: str = "owner", typed: bool = False) -> str:
        now = _at(went, path, typed)
        return now if now and (whole or _goes_along(makers.get(by), path, now, private)) else path

    for r in conn.execute("SELECT id, who, folder FROM device_keys").fetchall():
        u, now = makers.get(r["who"]), along(r["folder"], r["who"])
        # One that may only send into its account's own folder doesn't get to send elsewhere because that was moved out
        if u and now != r["folder"] and (whole or sends_into(u, now) or not sends_into(u, r["folder"])):
            conn.execute("UPDATE device_keys SET folder = %s WHERE id = %s", (now, r["id"]))
    # What waits in Review, by where its file is and where it would go. Left as it was, one couldn't be approved any more, and
    # another would make the old folder again. Not one that would take a file into a private folder now, or out of it. (With
    # `whole` they have gone along already, _past_follows: once more, and of two folders that go on in one another's name, what's
    # for the first would go to the second)
    ins, wait = [] if whole else [_esc(old) + "/%" for old in went], []
    for r in conn.execute("""SELECT s.id, s.from_path, s.to_path, i.path AS now FROM suggestions s JOIN items i ON i.id = s.item_id
                             WHERE s.status = 'pending' AND (s.from_path LIKE ANY(%s) OR s.to_path LIKE ANY(%s))""", (ins, ins)).fetchall():
        was = r["from_path"], r["to_path"]
        goes = [_at(went, p) or p for p in was]
        if goes[0] in (was[0], r["now"]) and (not private or [home_in(p) for p in goes] == [home_in(p) for p in was]):
            wait.append((r["id"], *goes))
    if wait:                                    # all in one go: after a first look at a NAS there can be tens of thousands
        conn.execute("UPDATE suggestions s SET from_path = f.a, to_path = f.b FROM unnest(%s::bigint[], %s::text[], %s::text[]) AS f(id, a, b) WHERE s.id = f.id",
                     [list(col) for col in zip(*wait)])
    # A cloud drive's copy: all of it would come down once more, into the old folder
    if conn.execute("SELECT 1 FROM settings WHERE key = 'cloud_remotes' FOR UPDATE").fetchone():
        drives = cloud.remotes(conn)
        if any(along(d["dest"]) != d["dest"] for d in drives):
            cloud.save_remotes(conn, [{**d, "dest": along(d["dest"])} for d in drives])
    # Where each keeps a folder, the key when that's JSON, and whose it is: the household's go along as the owner's do. A
    # rule's pattern names a folder when there's a slash in it (routes/filing_rules.py)
    for table, col, key, by, only in (("rules", "target_folder", "", "'owner'", "true"),
                                      ("rules", "pattern", "", "'owner'", "match_type = 'contains' AND field IN ('any', 'path') AND strpos(pattern, '/') > 0"),
                                      ("automations", "match", "folder", "'owner'", "true"), ("automations", "actions", "folder", "'owner'", "true"),
                                      ("saved_searches", "params", "folder", "'owner'", "true"), ("albums", "smart", "folder", "owner", "true")):
        at = f"{col}->>'{key}'" if key else col
        for r in conn.execute(f"SELECT id, {at} AS was, {by} AS by FROM {table} WHERE {at} <> '' AND {only}").fetchall():
            if (now := along(r["was"], r["by"], typed=col == "pattern")) != r["was"]:
                conn.execute(f"UPDATE {table} SET {col} = " + (f"jsonb_set({col}, '{{{key}}}', to_jsonb(%s::text))" if key else "%s") + " WHERE id = %s", (now, r["id"]))
    for r in conn.execute("SELECT who, prefs FROM ui_prefs ORDER BY who FOR UPDATE").fetchall():
        said = {k: v for k, v in r["prefs"].items() if k in (*prefs.FOLDERS, "photos.exclude", "dupes.exclude")}
        opts = {k: [along(str(f), r["who"]) for f in v] if isinstance(v, list) else along(str(v), r["who"]) for k, v in said.items()}
        if opts != said:
            conn.execute("UPDATE ui_prefs SET prefs = prefs || %s::jsonb WHERE who = %s", (json.dumps(opts), r["who"]))
    # Lists in one piece. Written back only when there's something new in them: somebody may be changing them right now
    shut = locked.folders(conn)
    if {_at(went, f) or f for f in shut} != set(shut):
        locked._change(conn, lambda held: {_at(went, f) or f for f in held})
        # What add-ons made of the files in there stays the owner's alone: it goes by where those were (addon_kit.seen_sql)
        for r in conn.execute("SELECT item_id, path FROM gone_files").fetchall():
            if locked.is_locked(conn, r["path"], shut) and (is_now := _at(went, r["path"])):
                conn.execute("UPDATE gone_files SET path = %s WHERE item_id = %s", (is_now, r["item_id"]))
    with contextlib.suppress(ValueError):       # Review's saved views, as routes/review.py reads them
        views = json.loads(db.get_state(conn, "review_views") or "[]")
        src = lambda v: str(v.get("src") or "") if isinstance(v, dict) else ""
        if any(along(src(v), typed=True) != src(v) for v in views):
            db.set_state(conn, "review_views", json.dumps([{**v, "src": along(src(v), typed=True)} if src(v) else v for v in views]))
    rules.invalidate()


def _home_renamed(conn, old: str, new: str) -> None:
    """A home folder has another name now: what's written down of it and of the files that were in it follows, as the
    index does. By these paths an account is shown what it put in the Trash, moved, or has waiting in Review, and a
    folder is shared, linked to, filed into or locked. Left as they were, it would lose all that, and who gets the old
    name next would have it."""
    _past_follows(conn, old, new)
    folder_moved(conn, {old: new}, whole=True)


def _past_follows(conn, old: str, new: str) -> None:
    """What was put in the Trash from a private folder, moved, suggested, changed or made searchable there: it's private by where
    it was."""
    # What's kept about those in the Trash says where they were, too: that's how it's forgotten when a folder is locked
    # (locked.forget). It goes first: what's put back at this very moment is among the others by the time those follow
    conn.execute("UPDATE trash_kept SET item = jsonb_set(item, '{path}', to_jsonb(%s || substr(item->>'path', %s))) WHERE item->>'path' LIKE %s",
                 (new, len(old) + 1, _esc(old) + "/%"))
    # What was suggested for one comes back to Review with it
    was = {"new": new, "cut": len(old) + 1, "like": _esc(old) + "/%"}
    to = ", ".join(f"'{col}', CASE WHEN s->>'{col}' LIKE %(like)s THEN %(new)s || substr(s->>'{col}', %(cut)s) ELSE s->>'{col}' END" for col in ("from_path", "to_path"))
    conn.execute(f"""UPDATE trash_kept SET linked = jsonb_set(linked, '{{suggestions}}', (
                         SELECT jsonb_agg(s || jsonb_build_object({to}) ORDER BY n) FROM jsonb_array_elements(linked->'suggestions') WITH ORDINALITY AS e(s, n)))
                     WHERE EXISTS (SELECT 1 FROM jsonb_array_elements(linked->'suggestions') s WHERE s->>'from_path' LIKE %(like)s OR s->>'to_path' LIKE %(like)s)""", was)
    follow = (new, len(old) + 1, _esc(old) + "/%")
    for table, col in (("moves", "from_path"), ("moves", "to_path"), ("suggestions", "from_path"), ("suggestions", "to_path"), ("file_events", "path"),
                       ("conversions", "path"), ("gone_files", "path")):
        conn.execute(f"UPDATE {table} SET {col} = %s || substr({col}, %s) WHERE {col} || '/' LIKE %s", follow)


# ---------------------------------------------------------------- the owner manages accounts
def _owner_only():
    if not runs_it():
        raise HTTPException(403, "Only the owner can do that")


def not_an_admin(level: str | None) -> None:
    """Whoever runs OneNAS looks after the accounts, but Admins are the owner's to make, change and turn off, their own too."""
    if level == "admin" and not is_owner():
        raise HTTPException(403, "Only the owner can make an Admin, or change one")


def confirm_password(request: Request, pw: Any) -> None:
    """Asks whoever is signed in for their own password once more."""
    u, addr = CURRENT.get(), request.client.host if request.client else "?"
    if auth.locked_for(addr):
        raise HTTPException(429, "Too many wrong passwords. Try again later.")
    if u["id"] is None:
        stored = config.AUTH["hash"]
    else:
        with db.connect() as c:
            stored = (c.execute("SELECT pw_hash FROM users WHERE id = %s", (u["id"],)).fetchone() or {}).get("pw_hash")
    if not auth.check_password(pw, stored):
        auth.failed(addr)
        raise HTTPException(403, "Your password isn't right")


def _on_line(line: str, kept) -> list[str]:
    """The folders on one line of the web's form: one, or several with commas between them. A comma can be
    in a folder's own name, too: "Smith, John" taken for two would let the account into John's."""
    from . import organize
    rel = organize.picked(line, kept) if "," in line else None
    return [line] if rel and (rel in kept or os.path.isdir(os.path.join(config.DATA_ROOT, rel))) else line.split(",")


def _clean(body: dict[str, Any], old: dict[str, Any] | None = None) -> dict[str, Any]:
    """What's sent of an account, checked, as columns: what's new in it. `old` is its row; None for one that's being made."""
    new, kept = old is None, old["folders"] if old else ()         # kept: the folders the account has already
    out: dict[str, Any] = {}
    if new or "name" in body:
        name = str(body.get("name") or "").strip()
        if not NAME_OK.match(name):
            raise HTTPException(400, "Use a name of 1 to 40 letters, numbers, spaces, dots or dashes")
        if name.lower() == "owner":       # signing in takes that name for the owner (setup.login), so such an account never got in
            raise HTTPException(400, "Owner means the NAS's owner when signing in, so an account can't have that name. Pick another.")
        out["name"] = name
    if "display" in body:
        out["display"] = shown_name(body["display"])
    if "level" in body:
        if body["level"] not in rights.LEVELS:
            raise HTTPException(400, "level is viewer, contributor, editor or admin")
        out["level"], out["rights"] = body["level"], rights.ordered(rights.LEVELS[body["level"]])
    elif new or "role" in body:                  # an app from before there were switches: it knows these two, and sends the one it was given with every change
        role = body.get("role", "viewer")
        if role not in ROLES:
            raise HTTPException(400, "role is viewer or editor")
        if old is None or role != old["role"]:
            if old and old["level"] == "admin":
                raise HTTPException(400, "This account is an Admin. Change that on OneNAS's own Accounts page")
            out["level"], out["rights"] = rights.adopt(role, ())             # what it says they are: its viewers opened the add-ons' pages
    if "rights" in body and out.get("level", old and old["level"]) != "admin":        # an Admin has them all
        on = body["rights"]
        if not isinstance(on, list) or not all(isinstance(r, str) and r in rights.RIGHTS for r in on):
            raise HTTPException(400, "rights are " + ", ".join(rights.RIGHTS))
        out["rights"] = rights.ordered(on)
    if "ends_on" in body:
        try:
            out["ends_on"] = date.fromisoformat(body["ends_on"]) if body["ends_on"] else None
        except (TypeError, ValueError):
            raise HTTPException(400, "The last day is a date, like 2027-01-31")
    if new or "folders" in body:
        from . import organize
        raw = body.get("folders") or []
        if isinstance(raw, str):
            raw = [x for line in raw.split("\n") for x in _on_line(line, kept) if x.strip()]
        if not isinstance(raw, list) or len(raw) > 50:
            raise HTTPException(400, "up to 50 folders")
        folders = []
        for x in raw:
            rel = organize.picked(str(x), kept)
            if not rel:
                raise HTTPException(400, f"not a folder in OneNAS: {x}")
            folders.append(rel)
        out["folders"] = folders
        if new and "level" in body and not folders and body.get("everything") is not True:
            raise HTTPException(400, "Say what the account may see: everything, or some folders")
    admin = old is not None and old["level"] == "admin"             # who can't be kept to any, as is said below
    if "level" not in body and "role" in body and not admin and out.get("folders", kept) and ("level" in out or not kept):
        # that app says of an account that's kept to some folders that it can only look, and there it could (rights.adopt)
        out["level"], out["rights"] = "viewer", []
    if out.get("level", old and old["level"]) == "admin":
        if out.get("folders"):
            raise HTTPException(400, "An Admin sees everything, so it can't be kept to some folders")
        if old and old["folders"]:
            out["folders"] = []
    if "disabled" in body:
        out["turned_off"] = bool(body["disabled"])
    if not new and body.get("twofa") is False:       # their phone is lost, and the recovery codes too
        out["totp_secret"], out["totp_recovery"] = "", []
    if new or body.get("password"):
        pw = body.get("password")
        try:
            auth.check_strength(pw)
        except auth.PasswordError as e:
            raise HTTPException(400, str(e))
        out["pw_hash"] = auth.hash_password(pw)
    return out


COLS = WHAT + ", created_at, last_login, totp_secret <> '' AS twofa"


def _in_step(row: dict[str, Any]) -> dict[str, Any]:
    """What an older OneNAS is to see of an account that's kept like this."""
    role, disabled = rights.legacy(row["level"], row["rights"], row["folders"], row.get("ends_on"), row.get("turned_off", False))
    return {"role": role, "disabled": disabled}


def _shown(r: dict[str, Any]) -> dict[str, Any]:
    """An account as the pages get it. `role` is there for apps from before there were switches."""
    ended = bool(r["ends_on"] and r["ends_on"] < date.today())
    if r["level"] not in rights.LEVELS:             # an older OneNAS made it, and there was no start since (reconcile)
        u = as_account(r)
        r = {**r, "level": u["level"], "rights": rights.ordered(u["rights"]), "turned_off": r["disabled"]}
    return {**{k: v for k, v in r.items() if k != "turned_off"}, "disabled": r["turned_off"], "ended": ended}


@router.get("/api/accounts")
def list_accounts():
    _owner_only()
    with db.connect() as c:
        rows = c.execute(f"SELECT {COLS} FROM users ORDER BY lower(name)").fetchall()
        live = {r["user_id"]: r["n"] for r in c.execute(
            "SELECT user_id, count(*) AS n FROM sessions WHERE user_id IS NOT NULL AND expires_at > now() GROUP BY 1")}
        home = lambda name: f"{config.HOMES_FOLDER}/{home_name(name)}"
        for r in rows:
            r["signed_in"] = live.get(r["id"], 0)
            # Two from before such a name was refused: each can open the other's files. (Ann and ann. only where the disk takes
            # their folders for one: on most, each has its own)
            if same := [n for n in _same_home(c, r["name"], r["id"]) if organize._same_file(home(n), home(r["name"]))]:
                r["same_folder"] = same
    return [_shown(r) for r in rows]


@router.post("/api/accounts")
def add_account(request: Request, body: dict = Body(...)):
    _owner_only()
    v = _clean(body)
    not_an_admin(v["level"])
    v.update(_in_step(v))
    with db.connect() as c:
        if c.execute("SELECT count(*) AS n FROM users").fetchone()["n"] >= 50:
            raise HTTPException(400, "That's the most accounts OneNAS keeps (50)")
        _home_free(c, v["name"])
        _end_old_links(c, v["name"])
        try:
            r = c.execute(f"INSERT INTO users ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING {COLS}", list(v.values())).fetchone()
        except Exception as e:
            if "users_name_key" in str(e):
                raise HTTPException(409, "There's already an account with that name")
            raise
    ensure_home(v["name"])
    activity.log("security", f"Made an account for {v['name']} ({v['level']}" + (", some folders" if v["folders"] else "") + ")", request)
    return _shown(r)


@router.put("/api/accounts/{uid}")
def edit_account(uid: int, request: Request, body: dict = Body(...)):
    _owner_only()
    with db.connect() as c:
        had = c.execute(f"SELECT {COLS} FROM users WHERE id = %s", (uid,)).fetchone()
        if not had:
            raise HTTPException(404, "no such account")
        if had["level"] is None:
            reconcile(c)
            had = c.execute(f"SELECT {COLS} FROM users WHERE id = %s", (uid,)).fetchone()
    not_an_admin(had["level"])
    v = _clean(body, had)
    not_an_admin(v.get("level"))
    if not v and "role" not in body:
        raise HTTPException(400, "nothing to change")
    links: dict[str, list[int]] = {}
    left: str | None = None
    with db.connect() as c, contextlib.ExitStack() as turn:
        old = c.execute("SELECT * FROM users WHERE id = %s", (uid,)).fetchone()
        not_an_admin(old and old["level"])               # it can have become one since
        what, v = [k for k in v if not old or v[k] != old[k]], {**v, **_in_step({**(old or had), **v})}
        r: dict[str, Any] = {}
        was = now = ""
        if old and "name" in v and home_name(old["name"]) != home_name(v["name"]):
            # Its home folder will have another name: in its turn, and before anything is changed. What's being put back
            # from the Trash at this very moment would go into the one of the old name, which is nobody's then.
            was, now = (f"{config.HOMES_FOLDER}/{home_name(n)}" for n in (old["name"], v["name"]))
            try:
                turn.enter_context(organize.on_its_way(was, now, folder=True))
            except organize.MoveError as e:
                raise HTTPException(409, str(e)) from None
        if old and "name" in v and v["name"] != old["name"]:      # the form sends the name with every change: only a new one is looked at
            _home_free(c, v["name"], uid)
            _end_old_links(c, v["name"])
        sets = ", ".join(f"{k} = %s" for k in v)
        # The forms send what the account can do and its folders with every Save, so being sent isn't
        # being changed: a new name alone, or nothing new at all, leaves the person signed in.
        same = bool(old) and all(v.get(k, old[k]) == old[k] for k in ("level", "rights")) and set(v.get("folders", old["folders"])) == set(old["folders"])

        def save():
            with c.transaction():
                try:
                    it = c.execute(f"UPDATE users SET {sets} WHERE id = %s RETURNING {COLS}", (*v.values(), uid)).fetchone()
                except Exception as e:
                    if "users_name_key" in str(e):
                        raise HTTPException(409, "There's already an account with that name")
                    raise
                if not it:
                    raise HTTPException(404, "no such account")
                if old and it["name"] != old["name"]:          # the links it made are known by its name
                    for t in ("shares", "upload_links"):
                        links[t] = [x["id"] for x in c.execute(f"UPDATE {t} SET created_by = %s WHERE created_by = %s RETURNING id", (it["name"], old["name"]))]
            r.update(it)
        if was:                                                # the home folder follows the name
            a, b, *others = (os.path.join(config.DATA_ROOT, config.HOMES_FOLDER, home_name(n))
                             for n in (old["name"], v["name"], *_same_home(c, old["name"], uid)))
            # (two accounts made before a shared folder was refused may still have one between them:
            # it stays with the other, and this one gets a new, empty folder. One that's there under
            # the new name already may be this very folder, where only the spelling of the name is new)
            if os.path.isdir(a) and (not os.path.exists(b) or _one_folder(a, b)) and not any(_one_folder(a, o) for o in others):
                try:
                    # The new name is there with the note that says that the folder gets it too, whatever happens next, and all that goes by its
                    # name follows (_home_renamed). Neither is while the other container has something on its way there
                    organize.move(c, was, now, "home", unique=False, along=save)
                    r.update(c.execute(f"SELECT {COLS} FROM users WHERE id = %s", (uid,)).fetchone() or {})     # a folder in there that it's kept to, too
                except (organize.MoveError, OSError) as e:
                    if not r:
                        raise HTTPException(409, str(e)) from None
                    log.warning("couldn't rename the home folder: %s", e)
                    why = getattr(e, "strerror", None) or str(e)
                    # Its files are where they were. With the new name the account wouldn't see one of them, so it keeps the old one.
                    # (But when its move is still written down, that's finished as soon as it can be, and for the new name.)
                    if not c.execute("SELECT 1 FROM moving WHERE what = 'home' AND from_path = %s AND to_path = %s", (was, now)).fetchone():
                        with c.transaction():
                            c.execute(f"UPDATE users SET {sets} WHERE id = %s", (*(old[k] for k in v), uid))
                            for t, ids in links.items():
                                c.execute(f"UPDATE {t} SET created_by = %s WHERE id = ANY(%s)", (old["name"], ids))
                        raise HTTPException(409, f"The folder {was} couldn't be renamed on the NAS ({why}), so nothing was changed.") from None
                    left = f"The account is {v['name']} now, but its folder {was} couldn't be renamed on the NAS yet ({why}). OneNAS goes on trying."
        if not r:
            save()
        if was and not left:
            ensure_home(v["name"])
        if "pw_hash" in v or v.get("turned_off") or not same:
            c.execute("DELETE FROM sessions WHERE user_id = %s", (uid,))      # sign in again with the new rights
    words = {"pw_hash": "password", "turned_off": "turned " + ("off" if v.get("turned_off") else "on"), "level": f"now {v.get('level')}", "rights": "what it may do",
             "ends_on": f"last day {v['ends_on']}" if v.get("ends_on") else "no last day", "display": "name shown", "totp_secret": "two-step sign-in off", "totp_recovery": "its recovery codes gone"}
    if what:
        activity.log("security", f"Changed the account {r['name']} ({', '.join(words.get(k, k) for k in what)})", request)
    if left:
        raise HTTPException(409, left)
    return _shown(r)


@router.delete("/api/accounts/{uid}")
def delete_account(uid: int, request: Request):
    _owner_only()
    with db.connect() as c:
        not_an_admin((c.execute("SELECT level FROM users WHERE id = %s", (uid,)).fetchone() or {}).get("level"))
        r = c.execute("DELETE FROM users WHERE id = %s RETURNING name", (uid,)).fetchone()
        for t in ("shares", "upload_links") if r else ():      # so a new account with this name doesn't bring them back
            c.execute(f"UPDATE {t} SET revoked_at = now() WHERE created_by = %s AND revoked_at IS NULL", (r["name"],))
        c.execute("DELETE FROM folder_shares WHERE from_who = %s", (f"user:{uid}",))        # nor have its folder open to others
    if r:
        activity.log("security", f"Deleted the account {r['name']}", request)
    return {"ok": True}


# ---------------------------------------------------------------- an account's own page
@router.get("/api/me")
def me():
    """Who is signed in. `role` is one that apps from before there were Admins know; what they may do is in `rights`."""
    u = CURRENT.get()
    out = {"role": "editor" if u["role"] == "admin" else u["role"], "folders": u["folders"], "owner": is_owner(), "home": home_of(u),
           "admin": runs_it(), "level": u["level"], "rights": rights.ordered(u["rights"])}
    if not is_owner():
        with db.connect() as c:
            on = c.execute("SELECT totp_secret <> '' AS y FROM users WHERE id = %s", (u["id"],)).fetchone()
        return {**out, "name": u["display"] or u["name"], "login": u["name"], "email": "", "needs_profile": False, "twofa": bool(on and on["y"])}
    with db.connect() as c:
        p = owner_profile(c)
    return {**out, **p, "name": p["name"] or "Owner", "needs_profile": not (p["name"] and p["login"]), "twofa": bool(config.AUTH["totp"])}


@router.put("/api/me")
def edit_me(request: Request, body: dict = Body(...)):
    """One's own details: the owner's name, sign-in name and email; an account's name as it's shown. Nobody is signed out by it."""
    u = CURRENT.get()
    with db.connect() as c:
        if is_owner():
            save_profile(c, clean_profile(body, owner_profile(c)))
        elif "login" in body and body["login"] != u["name"] or body.get("email"):
            raise HTTPException(403, "Only whoever runs OneNAS can change the name you sign in with")       # one's private folder is called by it
        else:
            name = shown_name(body.get("name"))
            c.execute("UPDATE users SET display = %s WHERE id = %s", ("" if name == u["name"] else name, u["id"]))
            CURRENT.set({**u, "display": "" if name == u["name"] else name})
    activity.log("security", "Changed their own details", request)
    return me()


def _sessions(conn, uid: int | None, request: Request) -> list[dict[str, Any]]:
    here = auth._digest(request.cookies.get(auth.COOKIE, ""))
    return [{"id": r["token_hash"][:16], "created": r["created_at"], "last_seen": r["last_seen"], "ip": r["ip"], "agent": r["agent"], "current": r["token_hash"] == here}
            for r in conn.execute("SELECT token_hash, created_at, last_seen, ip, agent FROM sessions WHERE user_id IS NOT DISTINCT FROM %s AND expires_at > now() "
                                  "ORDER BY last_seen DESC", (uid,))]


@router.get("/api/me/sessions")
def my_sessions(request: Request):
    with db.connect() as c:
        return _sessions(c, CURRENT.get()["id"], request)


@router.post("/api/me/sessions/{sid}/end")
def end_my_session(sid: str, request: Request):
    """Sign out one of one's own browsers, or with "others" all but this one."""
    if sid != "others" and not re.fullmatch("[0-9a-f]{16}", sid):
        raise HTTPException(400, "bad session")
    with db.connect() as c:
        n = sum(r["live"] for r in c.execute("""DELETE FROM sessions WHERE user_id IS NOT DISTINCT FROM %s AND token_hash <> %s AND (%s = 'others' OR left(token_hash, 16) = %s)
                                                RETURNING expires_at > now() AS live""", (CURRENT.get()["id"], auth._digest(request.cookies.get(auth.COOKIE, "")), sid, sid)))
        if n:
            activity.log("security", f"Signed out {n} other browser{'s' if n != 1 else ''}", request, conn=c)
    return {"ended": n}


def _theirs(conn, uid: int) -> dict[str, Any]:
    r = conn.execute("SELECT name, level FROM users WHERE id = %s", (uid,)).fetchone()
    if not r:
        raise HTTPException(404, "no such account")
    not_an_admin(r["level"])
    return r


@router.get("/api/accounts/{uid}/sessions")
def account_sessions(uid: int, request: Request):
    _owner_only()
    with db.connect() as c:
        _theirs(c, uid)
        return _sessions(c, uid, request)


@router.post("/api/accounts/{uid}/signout")
def sign_out(uid: int, request: Request):
    """Sign an account out of every browser. It can sign in again."""
    _owner_only()
    with db.connect() as c:
        who = _theirs(c, uid)["name"]
        n = sum(r["live"] for r in c.execute("DELETE FROM sessions WHERE user_id = %s RETURNING expires_at > now() AS live", (uid,)))
        activity.log("security", f"Signed {who} out everywhere", request, conn=c)
    return {"ended": n}


@router.post("/api/me/password", dependencies=[Depends(auth.one_try)])
def my_password(request: Request, body: dict = Body(...)):
    u = CURRENT.get()
    if u["role"] == "owner":
        raise HTTPException(400, "Change the owner's password in Settings → Accounts")
    addr = request.client.host if request.client else "?"
    if auth.locked_for(addr):
        raise HTTPException(429, "Too many wrong passwords. Try again later.")
    with db.connect() as c:
        row = c.execute("SELECT pw_hash FROM users WHERE id = %s", (u["id"],)).fetchone()
        if not row or not auth.check_password(body.get("current_password"), row["pw_hash"]):
            auth.failed(addr)
            raise HTTPException(403, "Your current password isn't right")
        try:
            auth.check_strength(body.get("password"))
        except auth.PasswordError as e:
            raise HTTPException(400, str(e))
        c.execute("UPDATE users SET pw_hash = %s WHERE id = %s", (auth.hash_password(body["password"]), u["id"]))
        from .setup import COOKIE
        token = request.cookies.get(COOKIE, "")
        c.execute("DELETE FROM sessions WHERE user_id = %s AND token_hash <> %s", (u["id"], auth._digest(token)))
    activity.log("security", "Changed their password", request)
    return {"ok": True}


# ---------------------------------------------------------------- two-step sign-in, for Admins as for the owner
def _own_two_steps() -> int | None:
    """The account whose two-step sign-in this is about; None for the owner, whose own is in setup.py."""
    return CURRENT.get()["id"]


@router.post("/api/me/2fa/start", dependencies=[Depends(auth.one_try)])
def twofa_start(request: Request, body: dict = Body(...)):
    """Step 1 of turning it on: a new secret to scan (not active until confirmed)."""
    from . import setup, twofa
    if (uid := _own_two_steps()) is None:
        return setup.twofa_start(request, body)
    confirm_password(request, body.get("password"))
    secret = twofa.new_secret()
    with db.connect() as c:
        db.set_state(c, f"totp_pending:{uid}", json.dumps({"secret": secret, "at": time.time()}))
    u = twofa.uri(secret, CURRENT.get()["name"])
    return {"secret": secret, "uri": u, "qr": twofa.qr_svg(u)}


@router.post("/api/me/2fa/confirm")
def twofa_confirm(request: Request, body: dict = Body(...)):
    """Step 2: a code from the app proves it's set up. Returns the recovery codes, shown once."""
    from . import setup, twofa
    if (uid := _own_two_steps()) is None:
        return setup.twofa_confirm(request, body)
    with db.connect() as c:
        p = json.loads(db.get_state(c, f"totp_pending:{uid}") or "null")
        if not p or time.time() - p["at"] > 900:
            raise HTTPException(409, "Start again: that setup expired")
        step = twofa.step_of(p["secret"], body.get("code"), 0)
        if step is None:
            raise HTTPException(400, "That code isn't right. Check the time on your phone is set automatically, and try the newest code")
        codes, hashes = twofa.new_recovery_codes()
        c.execute("UPDATE users SET totp_secret = %s, totp_recovery = %s, totp_last = %s WHERE id = %s", (p["secret"], hashes, step, uid))
        db.set_state(c, f"totp_pending:{uid}", None)
    activity.log("security", "Two-step sign-in turned on", request)
    return {"ok": True, "recovery_codes": codes}


@router.post("/api/me/2fa/recovery", dependencies=[Depends(auth.one_try)])
def twofa_recovery(request: Request, body: dict = Body(...)):
    from . import setup, twofa
    if (uid := _own_two_steps()) is None:
        return setup.twofa_new_recovery(request, body)
    confirm_password(request, body.get("password"))
    codes, hashes = twofa.new_recovery_codes()
    with db.connect() as c:
        if not c.execute("UPDATE users SET totp_recovery = %s WHERE id = %s AND totp_secret <> ''", (hashes, uid)).rowcount:
            raise HTTPException(409, "Two-step sign-in is off")
    activity.log("security", "New recovery codes made; the old ones stopped working", request)
    return {"recovery_codes": codes}


@router.post("/api/me/2fa/disable", dependencies=[Depends(auth.one_try)])
def twofa_disable(request: Request, body: dict = Body(...)):
    from . import setup
    if (uid := _own_two_steps()) is None:
        return setup.twofa_disable(request, body)
    confirm_password(request, body.get("password"))
    with db.connect() as c:
        c.execute("UPDATE users SET totp_secret = '', totp_recovery = '{}' WHERE id = %s", (uid,))
    activity.log("security", "Two-step sign-in turned off", request)
    return {"ok": True}


def second_step(conn, uid: int, code: Any) -> str:
    """The second step of an account's sign-in: "" when it's right (it's used up then) or not asked for, else what's wrong."""
    from . import twofa
    with conn.transaction():                    # two sign-ins with the one code: the second waits here, and finds it used
        r = conn.execute("SELECT totp_secret, totp_recovery, totp_last FROM users WHERE id = %s FOR UPDATE", (uid,)).fetchone()
        if not r or not r["totp_secret"]:
            return ""
        code = str(code or "").strip()
        if not code:
            return "Enter the code from your authenticator app"
        if (step := twofa.step_of(r["totp_secret"], code, r["totp_last"])) is not None:
            conn.execute("UPDATE users SET totp_last = %s WHERE id = %s", (step, uid))
            return ""
        if (left := twofa.without(r["totp_recovery"], code)) is not None:
            conn.execute("UPDATE users SET totp_recovery = %s WHERE id = %s", (left, uid))
            return ""
    return "That code isn't right. Check your authenticator app's time is correct, or use a recovery code."


def find_user(conn, name):
    """The account with this name (any case), or None. `live`: whether it may be used now."""
    return conn.execute(f"SELECT id, name, pw_hash, {live_sql()} AS live FROM users WHERE lower(name) = lower(%s)",
                        (str(name or "").strip()[:40],)).fetchone()


def has_accounts(conn):
    return bool(conn.execute(f"SELECT 1 FROM users WHERE {live_sql()} LIMIT 1").fetchone())


def has_homes(conn) -> bool:
    """Whether what's in Users are people's private folders. An account that's turned off for a while keeps its own."""
    return bool(conn.execute("SELECT 1 FROM users LIMIT 1").fetchone())


def _unshare_homes(conn, homes: str = "") -> None:
    """End what accounts shared of the folder all private folders are in before that was refused (check_whole), or before that
    came into the one they shared (`homes`: where it is now): a link to it, or sharing it with another account, opened
    everybody's. What the owner shared stays."""
    holds = "left(%s::text, length(path) + 1) = path || '/'"         # the folder itself, or one around it
    top = ((homes or config.HOMES_FOLDER) + "/",)
    n = conn.execute(f"UPDATE shares SET revoked_at = now() WHERE revoked_at IS NULL AND created_by <> '' AND {holds}", top).rowcount
    n += conn.execute(f"DELETE FROM folder_shares WHERE from_who <> 'owner' AND {holds}", top).rowcount
    if n:
        activity.log("security", f"Ended {n} share{'s' if n != 1 else ''} of the folder everybody's private folders are in", conn=conn, who="")


def homes_elsewhere(conn, to: str) -> None:
    """The setting says from now on that the private folders are in `to`. There are no files in them then (left_open). What's left
    of those that were in one, in the Trash and in History, stays its account's."""
    was = config.HOMES_FOLDER
    if organize._same_file(was, to):            # the page sends it with every Save
        return
    for r in conn.execute("SELECT name FROM users ORDER BY id").fetchall():
        _home_renamed(conn, f"{was}/{home_name(r['name'])}", f"{to}/{home_name(r['name'])}")


def volumes_chosen(conn, was: list[dict[str, str]], now: list[dict[str, str]]) -> None:
    """There's another list of volumes in Drives & folders. When the one that all private folders are on has another name on it,
    or is taken off it, it's remembered by the name it had (homes_volume): once OneNAS has started again those folders are there
    under the new one, and everybody could open them (follow_homes)."""
    from . import storage
    homes = config.HOMES_FOLDER
    top = homes.split("/")[0]
    on = next((v for v in [*was, *storage.configured(conn, "homes_volume")] if v["name"] == top), None)
    name = next((d["name"] for d in now if on and storage.same_volume(on, d)), None)
    # It comes back, and everybody has had a new private folder at its old place meanwhile
    if on and name and name != top and not any(storage.same_volume(on, v) for v in was) \
            and not storage._is_mounted(os.path.join(config.DATA_ROOT, top)) and has_homes(conn) and _has_files(conn, homes):
        raise HTTPException(409, f"Everybody's private folders were on {on['path']} when it was taken off the list, and since then there are files in {homes} again. "
                                 f"Only one of the two can be private. Move what's in {homes} somewhere else first, a locked folder for example.")
    db.set_state(conn, "homes_volume", json.dumps([on] if on and name != top else []))


def _on_its_volume(conn, folder: str) -> str:
    """Where a folder is that was on a volume which has another name now (volumes_chosen), as soon as it's there by that."""
    from . import storage
    v = next(iter(json.loads(db.get_state(conn, "homes_volume") or "[]")), None)
    if not v or not f"{folder}/".startswith(v["name"] + "/"):
        return folder
    waits = set(storage.swapped(conn)) - set(storage.swapped_in(conn))      # another volume has that name until OneNAS starts again
    for name in [d["name"] for d in storage.configured(conn) if storage.same_volume(v, d) and d["name"] not in waits]:
        now = name + folder[len(v["name"]):]
        if storage._is_mounted(os.path.join(config.DATA_ROOT, name)) and os.path.isdir(os.path.join(config.DATA_ROOT, now)):
            return now
    return folder


def follow_homes(conn) -> None:
    """Goes by the name that the folder with all private ones in it has on the disk. That can be users for Users, where the
    disk takes the two for one: it was there as that, or somebody calls it so by now. Scans list by that name what's in it,
    and only what's in the folder by the name that's in Settings is kept from the other accounts' lists. Or the volume it's
    on has another name since OneNAS was started."""
    was = config.HOMES_FOLDER
    if (now := spelled(_on_its_volume(conn, was))) == was:
        return
    with conn.transaction():
        # A file can be listed by both names: a scan found it, and it came in by the page. The one that was listed first stays,
        # with the tags it has. (_did_folder keeps the one by the earlier name: that's the first when a folder has moved)
        conn.execute("DELETE FROM items d USING items i WHERE d.path LIKE %s AND i.path = %s || substr(d.path, %s) AND i.id < d.id",
                     (_esc(was) + "/%", now, len(was) + 1))
        organize._did_folder(conn, {"what": "folder", "from_path": was, "to_path": now, "gone": False, "part": False})
    config.refresh(conn, max_age=0)
    log.info("the folder for private files is called %s on the disk, not %s", now, was)


def ensure_homes() -> None:
    """Every account's home folder (at start, for accounts made before home folders existed)."""
    try:
        with db.connect() as c:
            config.refresh(c, max_age=0)        # where they are is a setting, and none has been read yet at that moment
            follow_homes(c)
            _unshare_homes(c)
            for r in c.execute(f"SELECT name FROM users WHERE {live_sql()}"):
                ensure_home(r["name"])
    except Exception as e:
        log.warning("home folders: %s", e)
