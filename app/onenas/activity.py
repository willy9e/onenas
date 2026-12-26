"""The activity log: sign-ins (and failed ones), downloads, file moves, deletions, settings and
security changes, each with the address and a short browser name. Kept for a year."""
import random
import re
import time
from typing import Any

from fastapi import APIRouter, Query, Request

from . import db

router = APIRouter()
KINDS = ("signin", "signin_failed", "signout", "security", "download", "edit", "move", "delete", "settings", "system")
KEEP_DAYS = 365
IN_LOCKED = "Something in a locked folder (open the folder to see what)"
_recent: dict[tuple, float] = {}                       # (kind, detail, ip) -> time, so a song played twice isn't two rows


def agent(ua):
    """'Safari on iPhone' from a User-Agent header."""
    ua = ua or ""
    dev = next((n for p, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Mac OS X", "Mac"),
                                ("Windows", "Windows"), ("CrOS", "ChromeOS"), ("Linux", "Linux")) if p in ua), "")
    app = next((n for p, n in (("Edg/", "Edge"), ("Firefox/", "Firefox"), ("OPR/", "Opera"), ("Chrome/", "Chrome"),
                                ("Safari/", "Safari"), ("curl/", "curl"), ("python", "a script")) if p in ua), "")
    return " on ".join(x for x in (app, dev) if x) or (ua[:40] or "unknown")


def client(request):
    if request is None:
        return None, None
    ip = request.client.host if request.client else None
    return ip, agent(request.headers.get("user-agent"))


def log(kind, detail="", request=None, conn=None, dedupe=0, who=None):
    """Record one thing that happened. Never fails the action it records."""
    ip, ag = client(request)
    if who is None:
        from . import accounts
        who = accounts.current()["name"]
    detail = re.sub(r"[\x00-\x1f]", " ", str(detail))[:400]
    if dedupe:
        key, now = (kind, detail, ip), time.time()
        if now - _recent.get(key, 0) < dedupe:
            return
        _recent[key] = now
        if len(_recent) > 5000:
            _recent.clear()
    try:
        def write(c):
            c.execute("INSERT INTO activity (kind, detail, ip, agent, who) VALUES (%s, %s, %s, %s, %s)", (kind, detail, ip, ag, who[:40]))
            if random.random() < 0.005:
                c.execute("DELETE FROM activity WHERE at < now() - make_interval(days => %s)", (KEEP_DAYS,))
        if conn is not None:
            write(conn)
        else:
            with db.connect() as c:
                write(c)
    except Exception:
        pass


@router.get("/api/activity")
def list_activity(request: Request, kind: str = Query("", max_length=40), q: str = Query("", max_length=200),
                  limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0, le=1_000_000)):
    from . import accounts, locked
    where: list[str] = ["true"]
    params: list[Any] = []
    if kind:
        where.append("kind = ANY(%s)")
        params.append([k for k in kind.split(",") if k in KINDS] or ["none"])
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(detail ILIKE %s OR ip ILIKE %s OR agent ILIKE %s OR who ILIKE %s)")
        params += [like] * 4
    w = " AND ".join(where)
    with db.connect() as c:
        # Much of this is about files, by name, also those in a folder that's locked by now. While that's closed the lines
        # stay, as this is where one looks after a break-in, but not what they say, nor can it be found out by a search.
        shut = ["% " + locked._like(f) for f in locked.closed(c, request)]
        if not accounts.is_owner():
            # An Admin isn't told that there are any: without the lines about them, by whatever name one had
            names = [r"(?<!\w)" + re.escape(f) + r"(?!\w)" for f in locked.folders(c)]
            w += " AND NOT detail ~* ANY(%s::text[])"
            params.append([*names, "^Locked .* [(]forgot", "^Stopped locking ", "locked folder", "[(]locked[)]$"])
        lines = "(SELECT id, at, kind, CASE WHEN detail LIKE ANY(%s::text[]) THEN %s ELSE detail END AS detail, ip, agent, who FROM activity) AS lines"
        rows = c.execute(f"SELECT * FROM {lines} WHERE {w} ORDER BY at DESC, id DESC LIMIT %s OFFSET %s",
                         (shut, IN_LOCKED, *params, limit, offset)).fetchall()
        total = c.execute(f"SELECT count(*) AS n FROM {lines} WHERE {w}", (shut, IN_LOCKED, *params)).fetchone()["n"]
        fails = c.execute("SELECT count(*) AS n FROM activity WHERE kind='signin_failed' AND at > now() - interval '7 days'").fetchone()["n"]
    return {"rows": rows, "total": total, "failed_7d": fails}
