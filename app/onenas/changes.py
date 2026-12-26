"""What changed: each scan records files added, changed (new size or date) and gone; moves and
renames come from OneNAS's own move log. The page shows them by day and by folder, newest first.

When a lot changes or disappears within an hour (MASS_CHANGE files), or files start getting names
ransomware uses (.locked, .encrypted, "HOW_TO_DECRYPT"), you get an alert: that's how encrypting
malware or a sync gone wrong looks, and the sooner you know the more your backups can save.

The same alert puts OneNAS on hold (hold()): the off-site copy, clearing out old versions and
emptying the Trash all wait, so the good copies aren't replaced by damaged ones, until you say on
What changed (or Home) that the changes were yours.
"""
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from . import accounts, activity, config, db, locked

log = logging.getLogger("onenas.changes")
router = APIRouter()
KEEP_DAYS = 90
RANSOM = re.compile(r"\.(locked|encrypted|enc|crypt|crypted|crypto|locky|cerber|wncry|wcry|ryk|ransom|pay2key|djvu|lockbit)$|"
                    r"(how[_ -]?to[_ -]?(decrypt|restore|recover)|readme[_ -]?(decrypt|restore|for[_ -]?decrypt)|decrypt[_ -]?instructions|restore[_ -]?files)",
                    re.I)
ODD_NAMES = "files got names ransomware uses"        # in what's said of such a hold, by which waits() knows it


def record_scan(conn, start, gone, swapped=()) -> None:
    """After a scan: what it added, changed and found gone. `swapped`: volumes that are another one than before under the
    same name (storage.swapped_in), where what's gone or different isn't anybody's doing."""
    first = not db.get_state(conn, "changes_since")
    if first:              # the very first scan (or the first since this came in) "adds" everything: not news
        db.set_state(conn, "changes_since", start.isoformat())
    else:
        conn.execute("""INSERT INTO file_events (kind, path, size, at)
                        SELECT 'added', path, size, coalesce(added_at, now()) FROM items WHERE seen_at = %s AND added_at >= %s""", (start, start))
    conn.execute("""INSERT INTO file_events (kind, path, size, at)
                    SELECT 'changed', path, size, changed_at FROM items WHERE seen_at = %s AND changed_at >= %s
                      AND (added_at IS NULL OR added_at < %s) AND split_part(path, '/', 1) <> ALL(%s)""", (start, start, start, list(swapped)))
    gone = [g for g in gone if g["path"].split("/")[0] not in swapped]
    if gone and not first:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO file_events (kind, path, size) VALUES ('deleted', %s, %s)", [(g["path"], g["size"]) for g in gone])
    conn.execute("DELETE FROM file_events WHERE at < now() - %s * interval '1 day'", (KEEP_DAYS,))


def held(conn) -> dict[str, Any] | None:
    """Why OneNAS is on hold ({at, text, by}), or None when it isn't."""
    try:
        v = json.loads(db.get_state(conn, "safety_hold") or "null")
        return v if isinstance(v, dict) else None
    except ValueError:
        return None


def waits(h: dict[str, Any]) -> str:
    """For the pages of what waits for a hold (held()): why it's there, and the way on."""
    if h.get("by") == "move":
        return "On hold until you've said your files are here, after the restore: press Finish the move on Home."
    if h.get("by") == "main":
        return "On hold: the main folder came up empty, or nearly, at the last scan. It carries on when the files are back, or when you say on What changed that you took them out."
    why = ("you put it on hold yourself" if h.get("by") == "owner" else       # (those pages are the owner's)
           "files got names that ransomware uses" if ODD_NAMES in (h.get("text") or "") else "a lot of files changed at once")
    return f"On hold: {why}. Say it's fine on What changed, and it carries on."


def hold(conn, text: str, by: str = "changes") -> None:
    """Stop everything that could replace or clear out good copies, until release()."""
    if not held(conn):
        db.set_state(conn, "safety_hold", json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "text": text, "by": by}))
        activity.log("system", "Put off-site copies and clean-ups on hold: " + text[:200], conn=conn, who="")


def release(conn) -> None:
    db.set_state(conn, "safety_hold", None)
    # what's happened up to now is accounted for, so it doesn't set the alarm off again
    db.set_state(conn, "changes_ok_at", datetime.now(timezone.utc).isoformat())


def lift(conn, by: str, why: str) -> None:
    """Take off a hold whose reason is over by itself, if that's the one that's on. Nobody has looked at what changed
    meanwhile, so nothing is accounted for (release): the alarm for that still goes off."""
    if (held(conn) or {}).get("by") == by:
        db.set_state(conn, "safety_hold", None)
        activity.log("system", f"Took off-site copies and clean-ups off hold: {why}", conn=conn, who="")


def watch(conn) -> str | None:
    """The mass-change and ransomware-name alert (worker, after scans). Returns what it said."""
    if not config.MASS_CHANGE:
        return None
    ok_at = db.get_state(conn, "changes_ok_at") or "2000-01-01"
    since = "at > greatest(now() - interval '1 hour', %s::timestamptz)"
    r = conn.execute(f"""SELECT count(*) FILTER (WHERE kind IN ('changed', 'deleted')) AS n,
                                count(*) FILTER (WHERE kind = 'deleted') AS gone FROM file_events WHERE {since}""", (ok_at,)).fetchone()
    odd = [x["path"] for x in conn.execute(f"""SELECT path FROM file_events WHERE {since} AND kind IN ('added', 'changed')
                                               ORDER BY id DESC LIMIT 5000""", (ok_at,)) if RANSOM.search(x["path"])]
    text = None
    if len(odd) >= 5:
        text = f"{len(odd)} {ODD_NAMES} in the last hour (like {odd[0]}). Check that computer, and don't let your backups overwrite the good copies."
    elif r["n"] >= config.MASS_CHANGE:
        text = f"{r['n']} files changed or disappeared in the last hour ({r['gone']} gone). If you didn't do this, it could be ransomware or a sync gone wrong."
    if not text:
        return None
    from . import notify
    db.set_state(conn, "changes_alert", datetime.now(timezone.utc).isoformat(timespec="seconds") + " " + text)
    if config.HOLD_ON_CHANGE:
        hold(conn, text)
        text += " Off-site copies and clean-ups are on hold until you say it's fine."
    if notify.enabled() and "disk" in config.NOTIFY_EVENTS and notify._once(conn, "changes:mass", 6):
        notify.tell("Lots of files changed at once", text, "#/changes", "disk", "high")
    return text


def _unnamed(text: str, shut: list[str] | None = None) -> str:
    """The warning without the file it gives as an example, which may be in someone else's private folder. With `shut`,
    only when it's in one of these."""
    like = re.search(r" \(like (.*)\)\.", text, flags=re.S)
    if not like or shut is not None and not locked.is_locked(None, like[1], shut):
        return text
    return text[:like.start()] + "." + text[like.end():]


def _top(path: str, depth: int) -> str:
    parts = path.split("/")[:-1]
    return "/".join(parts[:depth]) or "(top level)"


@router.get("/api/changes")
def get_changes(request: Request, days: int = Query(7, ge=1, le=KEEP_DAYS), kind: str = Query("", pattern="^(|added|changed|deleted|moved)$"),
                folder: str = Query("", max_length=500), limit: int = Query(200, ge=1, le=1000)):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with db.connect() as c:
        es, eargs = locked.view_sql(c, request, "path")
        ms, margs = locked.view_sql(c, request, "from_path", "to_path")
        rows = c.execute(f"""SELECT at, kind, path, NULL::text AS to_path, size FROM file_events WHERE at >= %s{es}
                             UNION ALL
                             SELECT moved_at AS at, CASE WHEN to_path LIKE '\\_to\\_delete/%%' THEN 'deleted' ELSE 'moved' END,
                                    from_path, to_path, NULL FROM moves WHERE moved_at >= %s AND undone_at IS NULL{ms}
                             ORDER BY at DESC""", (since, *eargs, since, *margs)).fetchall()
        alert = db.get_state(c, "changes_alert")
        on_hold = held(c)
        shut = locked.closed(c, request) if accounts.runs_it() else None
    if folder:
        f = folder.strip("/") + "/"
        rows = [r for r in rows if r["path"].startswith(f) or (r["to_path"] or "").startswith(f)]
    by_day: dict[str, dict[str, int]] = {}
    by_folder: dict[str, dict[str, int]] = {}
    for r in rows:
        d = r["at"].astimezone().date().isoformat()
        by_day.setdefault(d, {"added": 0, "changed": 0, "deleted": 0, "moved": 0})[r["kind"]] += 1
        by_folder.setdefault(_top(r["path"], 2), {"added": 0, "changed": 0, "deleted": 0, "moved": 0})[r["kind"]] += 1
    shown = [r for r in rows if not kind or r["kind"] == kind][:limit]
    if alert:
        when = alert.split(" ", 1)[0]
        try:
            fresh = datetime.fromisoformat(when) > since
        except ValueError:
            fresh = False
        alert = alert.split(" ", 1)[1] if fresh and " " in alert else None
    alert = _unnamed(alert, shut) if alert else None
    if on_hold:
        theirs = on_hold.get("by") == "owner" and not accounts.is_owner()        # the owner's own words are for the owner
        on_hold = {**on_hold, "text": "The owner put it on hold." if theirs else _unnamed(on_hold["text"], shut)}
    return {"days": [{"day": d, **v} for d, v in sorted(by_day.items(), reverse=True)],
            "folders": [{"folder": f, **v} for f, v in sorted(by_folder.items(), key=lambda kv: -sum(kv[1].values()))][:20],
            "events": [{"at": r["at"].isoformat(), "kind": r["kind"], "path": r["path"], "to_path": r["to_path"], "size": r["size"]} for r in shown],
            "total": len(rows), "alert": alert, "hold": on_hold}


@router.post("/api/changes/hold")
def set_hold(request: Request, body: dict = Body(...)):
    """The owner says it's fine (on: false), or puts things on hold by hand (on: true)."""
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can do that")
    with db.connect() as c:
        if body.get("on"):
            me = accounts.current()
            hold(c, "You put it on hold.", by="owner") if accounts.is_owner() else hold(c, f"{me['display'] or me['name']} put it on hold.", by=f"user:{me['id']}")
        else:
            h = held(c)
            if h and h.get("by") == "move" and db.get_state(c, "move_waiting") == "1":      # asked by a page from before the restore: the files may not all be here yet
                raise HTTPException(409, waits(h))
            release(c)
            activity.log("system", "Took off-site copies and clean-ups off hold", request)
        on = held(c)
        return {"hold": {**on, "text": _unnamed(on["text"], locked.closed(c, request))} if on else None}
