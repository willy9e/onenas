"""More people on one OneNAS: the owner (the first password) plus accounts the owner makes.

  editor   sees everything and can file things (Review, moves, renames, playlists, and what extras allow)
  viewer   sees everything, changes nothing
  folders  either role can be limited to some folders; then only search, browse and opening
           files work, and only inside those folders

Settings, accounts, security, updates, backups, connections and the activity log stay the owner's.
What each account may call is an allowlist: anything not listed is refused, so a new route is
closed to other accounts until it is added here."""
import contextvars
import re
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import activity, auth, db

router = APIRouter()

OWNER: dict[str, Any] = {"id": None, "name": "", "role": "owner", "folders": []}
CURRENT = contextvars.ContextVar("onenas_user", default=OWNER)
ROLES = ("viewer", "editor")
NAME_OK = re.compile(r"^[\w .'-]{1,40}$", re.UNICODE)

# Reads every signed-in account may make (unless limited to folders)
READ = [r"/api/(stats|sidebar|config|facets|folders|deadlines|map/points|analytics|intake|extras)$",
        r"/api/(search|browse|photos|photos/timeline|duplicates|moves|suggestions|suggestions/groups|suggestions/history)$",
        r"/api/(items|file|thumb)/\d+$", r"/api/immich/(asset|thumb|video)/[\w-]+$",
        r"/api/music/.*", r"/api/saved$", r"/api/review/views$",
        r"/api/rules$", r"/api/suggestions/\d+/rule$", r"/api/me$", r"/api/auth/state$", r"/api/shares$", r"/api/passkeys$",
        r"/api/trash$", r"/api/similar$", r"/api/items/\d+/versions(/\d+/file)?$"]
# Changes every account may make
ALWAYS = [r"/api/ask$", r"/api/logout$", r"/api/me/password$", r"/api/music/position/\d+$", r"/api/passkeys/register/(start|finish)$", r"/api/passkeys/\d+$"]
# Changes an editor may make
EDIT = [r"/api/suggestions/(\d+/)?(approve|reject|undo|bulk)$", r"/api/suggestions/undo$", r"/api/moves/\d+/undo$",
        r"/api/moves/batch/[\w-]+/undo$", r"/api/items/bulk$", r"/api/items/\d+$", r"/api/rename/(preview|apply)$",
        r"/api/duplicates/resolve$", r"/api/music/playlists(/\d+(/add)?)?$", r"/api/saved(/\d+(/watch)?)?$",
        r"/api/review/views$", r"/api/capture(/.*)?$", r"/api/shares$", r"/api/shares/\d+/(end)$",
        r"/api/fs/(folder|rename|move|trash|upload)$", r"/api/trash/restore$", r"/api/similar/keep$", r"/api/items/\d+/versions/\d+/restore$"]
# All a folder-limited account can do
LIMITED = [r"/api/(config|me|auth/state|search|browse|passkeys)$", r"/api/(items|file|thumb)/\d+$", r"/api/items/\d+/versions(/\d+/file)?$"]
LIMITED_WRITE = [r"/api/logout$", r"/api/me/password$", r"/api/passkeys/register/(start|finish)$", r"/api/passkeys/\d+$"]

_rx = lambda pats: re.compile("|".join(f"(?:{p})" for p in pats))
R_READ, R_ALWAYS, R_EDIT, R_LIMITED, R_LIMITED_W = map(_rx, (READ, ALWAYS, EDIT, LIMITED, LIMITED_WRITE))


def add_paths(read=(), edit=(), limited=()):
    """An extra's own paths (extras.py): what viewers may read and editors may change."""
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


def scope_sql(col="path"):
    """SQL (and parameters) that keeps a folder-limited account inside its folders; empty otherwise."""
    f = CURRENT.get()["folders"]
    if not f:
        return "", []
    return " AND (" + " OR ".join(f"{col} LIKE %s" for _ in f) + ")", [_esc(x) + "/%" for x in f]


def in_scope(path):
    f = CURRENT.get()["folders"]
    return not f or any(path == x or path.startswith(x + "/") for x in f)


def check_path(path):
    if not in_scope(path or ""):
        raise HTTPException(404, "not found")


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
    activity.log("security", f"Made an account for {v['name']} ({v['role']}" + (", some folders" if v["folders"] else "") + ")", request)
    return r


@router.put("/api/accounts/{uid}")
def edit_account(uid: int, request: Request, body: dict = Body(...)):
    _owner_only()
    v = _clean(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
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
    what = ", ".join({"pw_hash": "password", "disabled": "turned " + ("off" if v.get("disabled") else "on")}.get(k, k) for k in v)
    activity.log("security", f"Changed the account {r['name']} ({what})", request)
    return r


@router.delete("/api/accounts/{uid}")
def delete_account(uid: int, request: Request):
    _owner_only()
    with db.connect() as c:
        r = c.execute("DELETE FROM users WHERE id = %s RETURNING name", (uid,)).fetchone()
    if r:
        activity.log("security", f"Deleted the account {r['name']}", request)
    return {"ok": True}


# ---------------------------------------------------------------- an account's own page
@router.get("/api/me")
def me():
    u = CURRENT.get()
    return {"name": u["name"] or "Owner", "role": u["role"], "folders": u["folders"], "owner": u["role"] == "owner"}


@router.post("/api/me/password")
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
