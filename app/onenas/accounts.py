"""More people on one OneNAS: the owner (the first password) plus accounts the owner makes.

  editor   sees everything and can file things (Review, moves, renames, playlists, and what add-ons allow)
  viewer   sees everything, changes nothing
  folders  either role can be limited to some folders; then only search, browse and opening
           files work, and only inside those folders

Settings, accounts, security, updates, backups, connections and the activity log stay the owner's.
What each account may call is an allowlist: anything not listed is refused, so a new route is
closed to other accounts until it is added here."""
import contextvars
import logging
import os
import re
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from . import activity, auth, config, db

router = APIRouter()
log = logging.getLogger("onenas.accounts")

OWNER: dict[str, Any] = {"id": None, "name": "", "role": "owner", "folders": []}
CURRENT = contextvars.ContextVar("onenas_user", default=OWNER)
ROLES = ("viewer", "editor")
NAME_OK = re.compile(r"^[\w .'-]{1,40}$", re.UNICODE)

# Reads every signed-in account may make (unless limited to folders)
READ = [r"/api/(stats|sidebar|config|facets|folders|deadlines|map/points|analytics|intake|addons|changes|suggest)$",
        r"/api/(search|browse|photos|photos/timeline|photos/nas|duplicates|moves|suggestions|suggestions/groups|suggestions/history)$",
        r"/api/(items|file|thumb)/\d+$", r"/api/immich/(asset|thumb|video)/[\w-]+$",
        r"/api/music/.*", r"/api/saved$", r"/api/review/views$",
        r"/api/rules$", r"/api/suggestions/\d+/rule$", r"/api/me$", r"/api/auth/state$", r"/api/shares$", r"/api/passkeys$",
        r"/api/trash$", r"/api/similar$", r"/api/items/\d+/versions(/\d+/file)?$", r"/api/prefs$",
        r"/api/(people|albums|shared|storage/forecast|duplicates/folders)$", r"/api/people/\d+$", r"/api/items/\d+/faces$",
        r"/api/faces/\d+/thumb$", r"/api/albums/\d+$", r"/api/albums/\d+/(thumb|file)/\d+$",
        *(LIB := [r"/api/library$", r"/api/library/(movies|shows|books|audiobooks)/(list|one)$", r"/api/library/cover/\d+$", r"/api/library/(epub|comic)/.*",
                  r"/api/play/\d+$", r"/api/play/\d+/subs/\w+$", r"/api/play/s/.*", r"/api/pictures/search$", r"/api/phone$"]),
        r"/api/pictures$", r"/api/upload-links$", r"/api/items/\d+/reminders$", r"/api/pdf/\d+(/page/\d+|/form)?$", r"/api/locked-pdfs$"]
# Changes every account may make: their own place in a movie or book, and keys for their own phone
MINE = [r"/api/library/progress/\d+$", r"/api/library/seen$", r"/api/play/\d+/start$", r"/api/play/s/[\w-]+$", r"/api/phone(/\d+)?$"]
ALWAYS = [*MINE, r"/api/albums(/\d+(/share)?)?$", r"/api/shared/folders(/\d+)?$", r"/api/prefs$", r"/api/ask$", r"/api/logout$", r"/api/me/password$", r"/api/music/position/\d+$", r"/api/passkeys/register/(start|finish)$", r"/api/passkeys/\d+$"]
# Changes an editor may make
EDIT = [r"/api/suggestions/(\d+/)?(approve|reject|undo|bulk)$", r"/api/suggestions/undo$", r"/api/moves/\d+/undo$",
        r"/api/moves/batch/[\w-]+/undo$", r"/api/items/bulk$", r"/api/items/\d+$", r"/api/rename/(preview|apply)$",
        r"/api/duplicates/resolve$", r"/api/music/playlists(/\d+(/add)?)?$", r"/api/saved(/\d+(/watch)?)?$",
        r"/api/review/views$", r"/api/capture(/.*)?$", r"/api/shares$", r"/api/shares/\d+/(end)$",
        r"/api/fs/(folder|rename|move|trash|upload)$", r"/api/trash/restore$", r"/api/similar/keep$",
        r"/api/ask/(plan|apply)$", r"/api/items/\d+/sensitive$", r"/api/immich/asset/[\w-]+/sensitive$", r"/api/ask/actions/\d+/undo$", r"/api/items/\d+/versions/\d+/restore$",
        r"/api/people/\d+(/merge)?$", r"/api/faces/\d+$", r"/api/duplicates/folders/resolve$",
        r"/api/upload-links(/\d+/end)?$", r"/api/items/\d+/reminders$", r"/api/reminders/\d+$", r"/api/pdf/(save|split|fill)$", r"/api/items/\d+/pdf-password$", r"/api/locked-pdfs/skip$"]
# All a folder-limited account can do
LIMITED = [r"/api/(config|me|auth/state|search|browse|passkeys|prefs|suggest)$", r"/api/(items|file|thumb)/\d+$", r"/api/items/\d+/versions(/\d+/file)?$",
           r"/api/(people|albums|shared)$", r"/api/people/\d+$", r"/api/items/\d+/faces$", r"/api/faces/\d+/thumb$",
           r"/api/albums/\d+$", r"/api/albums/\d+/(thumb|file)/\d+$", *LIB]
LIMITED_WRITE = [*MINE, r"/api/albums(/\d+(/share)?)?$", r"/api/shared/folders(/\d+)?$", r"/api/prefs$", r"/api/logout$", r"/api/me/password$", r"/api/passkeys/register/(start|finish)$", r"/api/passkeys/\d+$"]

_rx = lambda pats: re.compile("|".join(f"(?:{p})" for p in pats))
R_READ, R_ALWAYS, R_EDIT, R_LIMITED, R_LIMITED_W = map(_rx, (READ, ALWAYS, EDIT, LIMITED, LIMITED_WRITE))


def add_paths(read=(), edit=(), limited=()):
    """An add-on's own paths (addons.py): what viewers may read and editors may change."""
    global R_READ, R_EDIT, R_LIMITED
    for lst, add in ((READ, read), (EDIT, edit), (LIMITED, limited)):
        lst.extend(p for p in add if p not in lst)
    R_READ, R_EDIT, R_LIMITED = _rx(READ), _rx(EDIT), _rx(LIMITED)


def allowed(user, method, path):
    if user["role"] == "owner":
        return True
    reading = method in ("GET", "HEAD")
    if user["folders"]:
        return bool((R_LIMITED if reading else R_LIMITED_W).fullmatch(path))
    if reading:
        return bool(R_READ.fullmatch(path))
    if R_ALWAYS.fullmatch(path):
        return True
    return user["role"] == "editor" and bool(R_EDIT.fullmatch(path))


def current():
    return CURRENT.get()


def is_owner():
    return CURRENT.get()["role"] == "owner"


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


def ensure_home(name: str) -> None:
    """Make an account's home folder (the web container can write; it's fine if it already exists)."""
    try:
        os.makedirs(os.path.join(config.DATA_ROOT, config.HOMES_FOLDER, home_name(name)), exist_ok=True)
    except OSError as e:
        log.warning("couldn't make the home folder for %s: %s", name, e)


def shared_with(u) -> list[str]:
    """Folders other accounts shared with this one (albums.py; loaded with the session)."""
    return list(u.get("shared") or [])


def _in(path: str, folders: list[str]) -> bool:
    return any(path == f or path.startswith(f + "/") for f in folders)


def before_moved(path: str) -> str:
    """Where a file in the Trash or among the kept originals came from: a private one is still private there."""
    for top in ("_to_delete/", "_originals/"):
        if path.startswith(top):
            return path[len(top):]
    return path


# The same, of a column in SQL
BEFORE_MOVED = "regexp_replace({}, '^_(to_delete|originals)/', '')"


def home_in(path: str) -> str | None:
    """The home folder (Users/<name>) this file is inside, if it's in one."""
    p = (path or "").split("/")
    h = config.HOMES_FOLDER.split("/")
    return "/".join(p[:len(h) + 1]) if p[:len(h)] == h and len(p) > len(h) + 1 else None


def _others_home(path: str, u) -> bool:
    """Inside another account's home folder (and not a folder of it shared with this one)?"""
    path = before_moved(path)
    if u["role"] == "owner" or _in(path, shared_with(u)):
        return False
    homes = config.HOMES_FOLDER + "/"
    if not path.startswith(homes):
        return False
    rest = path[len(homes):]
    if "/" not in rest and not rest:
        return False
    first = rest.split("/", 1)[0]
    return first != home_name(u["name"])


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
    r = conn.execute(f"""SELECT id, name, role, folders, ARRAY(SELECT path FROM folder_shares WHERE user_id = users.id) AS shared
                         FROM users WHERE {where} AND NOT disabled""", (v,)).fetchone()
    return dict(r) if r else None


def without_shares(u: dict[str, Any]) -> dict[str, Any]:
    """The account without what others shared with it: that isn't its own to pass on."""
    return {**u, "shared": []}


def link_stands(conn, made_by: str, path: str, making: str) -> bool:
    """Whether a link still holds: whoever made it could make it today (`making` is where that's asked)."""
    u = by_name(conn, made_by)
    return u is not None and allowed(u, "POST", making) and in_scope(path, u)


def scope_sql(col="path", u=None):
    """SQL (and parameters) that keeps an account to what it may see: its folders if it's limited to
    some, and never another account's home folder. Empty for the owner."""
    u = u or CURRENT.get()
    if u["role"] == "owner":
        return "", []
    sql, args = "", []
    f = my_folders(u)
    if f:
        sql += " AND (" + " OR ".join(f"{col} LIKE %s" for _ in f) + ")"
        args += [_esc(x) + "/%" for x in f]
    sh = shared_with(u)
    sql += f" AND (NOT ({col} LIKE %s AND {col} NOT LIKE %s)" + "".join(f" OR {col} LIKE %s" for _ in sh) + ")"
    args += [_esc(config.HOMES_FOLDER) + "/%/%", _esc(home_of(u) or "") + "/%"] + [_esc(x) + "/%" for x in sh]
    return sql, args


def in_scope(path, u=None):
    u = u or CURRENT.get()
    if _others_home(path or "", u):
        return False
    f = my_folders(u)
    return not f or any(path == x or path.startswith(x + "/") for x in f)


def scope_items() -> tuple[str, list]:
    """Put before a query (and its parameters first), makes `items` in it only what this account may see:
    for counts and totals over everything. Empty for the owner."""
    sc, sp = scope_sql()
    return (f"WITH items AS (SELECT * FROM items WHERE true{sc}) ", sp) if sc else ("", [])


def own_ids(conn, ids) -> list[int]:
    """Of these files, the ones this account may see: check before changing any by number."""
    sc, sp = scope_sql()
    if not sc:
        return list(ids)
    ok = {r["id"] for r in conn.execute(f"SELECT id FROM items WHERE id = ANY(%s){sc}", (list(ids), *sp))}
    return [i for i in ids if i in ok]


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


def check_folder(path: str) -> None:
    """For doing something with a whole folder: it can't be one that others' private files are in too."""
    check_path(path)
    p = before_moved(path or "")
    if not is_owner() and (p in ("", "_to_delete", "_originals") or f"{config.HOMES_FOLDER}/".startswith(p + "/")):
        raise HTTPException(403, "Other people's private folders are in there, so only the owner can do that")


def check_own(path: str) -> None:
    """For passing something on: not what someone else shared with this account."""
    if not in_scope(path, without_shares(CURRENT.get())):
        raise HTTPException(403, "That was shared with you. Only whose it is can share it further")


# ---------------------------------------------------------------- the owner manages accounts
def _owner_only():
    if not is_owner():
        raise HTTPException(403, "Only the owner can do that")


def _clean(body, new):
    out: dict[str, Any] = {}
    if new or "name" in body:
        name = str(body.get("name") or "").strip()
        if not NAME_OK.match(name):
            raise HTTPException(400, "Use a name of 1 to 40 letters, numbers, spaces, dots or dashes")
        out["name"] = name
    if new or "role" in body:
        if body.get("role", "viewer") not in ROLES:
            raise HTTPException(400, "role is viewer or editor")
        out["role"] = body.get("role", "viewer")
    if new or "folders" in body:
        from . import organize
        raw = body.get("folders") or []
        if isinstance(raw, str):
            raw = [x for x in re.split(r"[\n,]", raw) if x.strip()]
        if not isinstance(raw, list) or len(raw) > 50:
            raise HTTPException(400, "up to 50 folders")
        folders = []
        for x in raw:
            rel = organize.safe_rel(str(x).strip().strip("/"))
            if not rel:
                raise HTTPException(400, f"not a folder in OneNAS: {x}")
            folders.append(rel)
        out["folders"] = folders
    if "disabled" in body:
        out["disabled"] = bool(body["disabled"])
    if new or body.get("password"):
        pw = body.get("password")
        try:
            auth.check_strength(pw)
        except auth.PasswordError as e:
            raise HTTPException(400, str(e))
        out["pw_hash"] = auth.hash_password(pw)
    return out


COLS = "id, name, role, folders, disabled, created_at, last_login"


@router.get("/api/accounts")
def list_accounts():
    _owner_only()
    with db.connect() as c:
        rows = c.execute(f"SELECT {COLS} FROM users ORDER BY lower(name)").fetchall()
        live = {r["user_id"]: r["n"] for r in c.execute(
            "SELECT user_id, count(*) AS n FROM sessions WHERE user_id IS NOT NULL AND expires_at > now() GROUP BY 1")}
    for r in rows:
        r["signed_in"] = live.get(r["id"], 0)
    return rows


@router.post("/api/accounts")
def add_account(request: Request, body: dict = Body(...)):
    _owner_only()
    v = _clean(body, True)
    with db.connect() as c:
        if c.execute("SELECT count(*) AS n FROM users").fetchone()["n"] >= 50:
            raise HTTPException(400, "That's the most accounts OneNAS keeps (50)")
        try:
            r = c.execute(f"INSERT INTO users (name, role, folders, pw_hash) VALUES (%s, %s, %s, %s) RETURNING {COLS}",
                          (v["name"], v["role"], v["folders"], v["pw_hash"])).fetchone()
        except Exception as e:
            if "users_name_key" in str(e):
                raise HTTPException(409, "There's already an account with that name")
            raise
    ensure_home(v["name"])
    activity.log("security", f"Made an account for {v['name']} ({v['role']}" + (", some folders" if v["folders"] else "") + ")", request)
    return r


@router.put("/api/accounts/{uid}")
def edit_account(uid: int, request: Request, body: dict = Body(...)):
    _owner_only()
    v = _clean(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        old = c.execute("SELECT name FROM users WHERE id = %s", (uid,)).fetchone()
        sets = ", ".join(f"{k} = %s" for k in v)
        try:
            r = c.execute(f"UPDATE users SET {sets} WHERE id = %s RETURNING {COLS}", (*v.values(), uid)).fetchone()
        except Exception as e:
            if "users_name_key" in str(e):
                raise HTTPException(409, "There's already an account with that name")
            raise
        if not r:
            raise HTTPException(404, "no such account")
        if "pw_hash" in v or v.get("disabled") or "role" in v or "folders" in v:
            c.execute("DELETE FROM sessions WHERE user_id = %s", (uid,))      # sign in again with the new rights
        if old and "name" in v and home_name(old["name"]) != home_name(v["name"]):    # the home folder follows the name
            a, b = (os.path.join(config.DATA_ROOT, config.HOMES_FOLDER, home_name(n)) for n in (old["name"], v["name"]))
            try:
                if os.path.isdir(a) and not os.path.exists(b):
                    os.rename(a, b)
                    c.execute("UPDATE items SET path = %s || substr(path, %s) WHERE path LIKE %s",
                              (f"{config.HOMES_FOLDER}/{home_name(v['name'])}", len(f"{config.HOMES_FOLDER}/{home_name(old['name'])}") + 1,
                               _esc(f"{config.HOMES_FOLDER}/{home_name(old['name'])}") + "/%"))
            except OSError as e:
                log.warning("couldn't rename the home folder: %s", e)
            ensure_home(v["name"])
        if old and "name" in v and old["name"] != v["name"]:                 # their links go by name
            for t in ("shares", "upload_links"):
                c.execute(f"UPDATE {t} SET created_by = %s WHERE created_by = %s", (v["name"], old["name"]))
    what = ", ".join({"pw_hash": "password", "disabled": "turned " + ("off" if v.get("disabled") else "on")}.get(k, k) for k in v)
    activity.log("security", f"Changed the account {r['name']} ({what})", request)
    return r


@router.delete("/api/accounts/{uid}")
def delete_account(uid: int, request: Request):
    _owner_only()
    with db.connect() as c:
        r = c.execute("DELETE FROM users WHERE id = %s RETURNING name", (uid,)).fetchone()
        for t in ("shares", "upload_links") if r else ():      # so a new account with this name doesn't bring them back
            c.execute(f"UPDATE {t} SET revoked_at = now() WHERE created_by = %s AND revoked_at IS NULL", (r["name"],))
    if r:
        activity.log("security", f"Deleted the account {r['name']}", request)
    return {"ok": True}


# ---------------------------------------------------------------- an account's own page
@router.get("/api/me")
def me():
    u = CURRENT.get()
    return {"name": u["name"] or "Owner", "role": u["role"], "folders": u["folders"], "owner": u["role"] == "owner", "home": home_of(u)}


@router.post("/api/me/password", dependencies=[Depends(auth.one_try)])
def my_password(request: Request, body: dict = Body(...)):
    u = CURRENT.get()
    if u["role"] == "owner":
        raise HTTPException(400, "Change the owner's password in Settings → Security")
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


def find_user(conn, name):
    """The account with this name (any case), or None."""
    return conn.execute("SELECT id, name, role, folders, disabled, pw_hash FROM users WHERE lower(name) = lower(%s)",
                        (str(name or "").strip()[:40],)).fetchone()


def has_accounts(conn):
    return bool(conn.execute("SELECT 1 FROM users WHERE NOT disabled LIMIT 1").fetchone())


def ensure_homes() -> None:
    """Every account's home folder (at start, for accounts made before home folders existed)."""
    try:
        with db.connect() as c:
            for r in c.execute("SELECT name FROM users WHERE NOT disabled"):
                ensure_home(r["name"])
    except Exception as e:
        log.warning("home folders: %s", e)
