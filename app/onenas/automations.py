"""Automations: when a file arrives that matches, do these things. And reminders about a file.

A filing rule (rules.py) decides where the AI should put something. An automation acts by itself:
it can move the file, set its category and tags, remind you some days before it ends (a lease, a
policy), and send you an alert. It looks at each new file once, after its text has been read; it
doesn't need the AI unless it asks for a category. Moves are in History and can be undone.

The intake container does the work (the only background one that may write to your files).
"""
from __future__ import annotations

import logging
import posixpath
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

import psycopg
from fastapi import APIRouter, Body, HTTPException, Request
from psycopg.types.json import Jsonb

from . import accounts, activity, config, db, locked, organize, rules, scanner, sensitive, storage

log = logging.getLogger("onenas.automations")
router = APIRouter()
BATCH = 200
EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)


# ---------------------------------------------------------------- what one looks like
def _clean(body: dict[str, Any], kept: tuple[str, ...] = ()) -> tuple[str, bool, dict[str, Any], dict[str, Any]]:      # kept: the folders it has already
    m, a = body.get("match") or {}, body.get("actions") or {}
    looks = str(m.get("folder") or "")
    match = {"field": m.get("field") or "any", "match_type": m.get("match_type") or "contains", "pattern": str(m.get("pattern") or "").strip(),
             "folder": organize.picked(looks, kept) or "", "category": m.get("category") or ""}
    if not match["folder"] and posixpath.normpath(looks.replace("\\", "/").strip().lstrip("/")) != ".":
        raise HTTPException(400, "The folder must be inside OneNAS")      # "..", "../x": without a folder it would be for all of the NAS, as "/" and "." are
    if match["pattern"]:
        try:
            rules.validate(match)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if not (match["pattern"] or match["folder"] or match["category"]):
        raise HTTPException(400, "Say which files it's for: words to look for, a folder, or a category")
    said = str(a.get("folder") or "")
    act: dict[str, Any] = {}
    if said.strip().strip("/"):
        folder = organize.picked(said, kept)
        if not folder:
            raise HTTPException(400, "The folder must be inside OneNAS")
        if folder not in kept:              # nor the Trash or the NAS's recycle bin, as for a rule (routes/filing_rules.py)
            with db.connect() as c:
                if why := organize.refused(c, posixpath.join(folder, "x"), itself=True) or organize.cant_make(c, folder):
                    raise HTTPException(400, why)
        act.update(folder=folder, review=bool(a.get("review")))
    for cat in (match["category"], a.get("category")):
        if cat and cat not in config.CATEGORIES:
            raise HTTPException(400, "unknown category")
    if a.get("category"):
        act["category"] = a["category"]
    tags = [str(t).strip().lower()[:40] for t in a.get("add_tags") or [] if str(t).strip()][:12]
    if tags:
        act["add_tags"] = tags
    for k in ("remind_before", "remind_after"):
        if a.get(k) not in (None, ""):
            try:
                act[k] = max(0, min(3650, int(a[k])))
            except (TypeError, ValueError):
                raise HTTPException(400, "Reminder days must be a number")
    if a.get("notify"):
        act["notify"] = True
    if not act:
        raise HTTPException(400, "Pick at least one thing to do")
    if a.get("note"):
        act["note"] = str(a["note"]).strip()[:200]
    return (str(body.get("name") or "").strip() or "Automation")[:100], body.get("enabled", True) is not False, match, act


def matches(match: dict[str, Any], item: dict[str, Any]) -> bool:
    if match.get("folder") and not item["path"].startswith(match["folder"] + "/"):
        return False
    if match.get("category") and item.get("category") != match["category"]:
        return False
    if not match.get("pattern"):
        return True
    try:
        return rules.matches(match, item)
    except re.error:
        return False


def _where(match: dict[str, Any]) -> tuple[str, list[Any]]:
    w, p = ["true"], []
    if match.get("pattern"):
        q, qp = rules.sql_where(match)
        w.append(q)
        p += qp
    if match.get("folder"):
        w.append("path LIKE %s")
        p.append(match["folder"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%")
    if match.get("category"):
        w.append("category = %s")
        p.append(match["category"])
    return " AND ".join(w), p


# ---------------------------------------------------------------- doing it (the intake container)
def next_batch(conn) -> int:
    done = 0
    for a in conn.execute("SELECT * FROM automations WHERE enabled ORDER BY id").fetchall():
        if a["actions"].get("folder") and storage.not_there(conn, a["actions"]["folder"]):
            continue                              # to a drive that isn't connected: that may be for weeks, and it goes on when it's back
        # a category comes from the AI, so one that asks for it waits until the file is tagged
        ready = ("done", "error") if a["match"].get("category") else ("done", "error", "extracted")
        # one that moves files does so once they're here, and out of nobody else's hands. Tags and the like don't need the file for that
        here = scanner.reachable_sql(conn, "i.") if a["actions"].get("folder") else ""
        # a file from before 0.10 doesn't say when it came: only "Run on files already here", which goes back to EPOCH, is for it
        rows = conn.execute(f"""SELECT i.id, i.path, i.name, i.ext, i.kind, i.category, i.tags, i.title, i.doc_date, i.expires, i.status,
                                      coalesce(i.added_at, i.mtime) AS added_at, left(i.text_content, 200000) AS text_content
                               FROM items i WHERE coalesce(i.added_at, %s) >= %s AND i.status = ANY(%s)
                                 AND NOT EXISTS (SELECT 1 FROM automation_runs r WHERE r.automation_id = %s AND r.item_id = i.id){here}
                               ORDER BY i.id LIMIT %s""", (EPOCH, a["since"], list(ready), a["id"], BATCH)).fetchall()
        for it in rows:
            hit = matches(a["match"], it)
            said = ""
            if hit:
                try:
                    said = perform(conn, a, it)
                    done += 1
                except Later:                     # nothing is written down for it: it has its turn at the next round
                    continue
                except Exception as e:
                    log.warning("automation %s on %s: %s", a["name"], it["path"], e)
                    said = f"Didn't work: {e}"[:300]
            conn.execute("""INSERT INTO automation_runs (automation_id, item_id, matched, said) VALUES (%s, %s, %s, %s)
                            ON CONFLICT DO NOTHING""", (a["id"], it["id"], hit, said))
    return done


class Later(Exception):
    """Not now: somebody is deciding on this file's suggestion in Review at this moment, or has since this round began. Or its
    folder, or the one it's to go into, is on its way elsewhere, which can take hours."""


def _make_way(conn, it: dict[str, Any], taken: list[dict[str, Any]]) -> None:
    """Take away what waits in Review for a file, for the automation's own move: into `taken`. Each under the suggestion's
    own lock (organize._deciding): one that somebody is approving at this moment, a long copy to another drive, was taken
    away under them. Their approval ended in a server error although the file had moved, with no line in History to undo it."""
    for s in conn.execute("SELECT id FROM suggestions WHERE item_id = %s AND status = 'pending'", (it["id"],)).fetchall():
        try:
            with organize._deciding(conn, s["id"]):
                taken += conn.execute("DELETE FROM suggestions WHERE id = %s AND status = 'pending' RETURNING *", (s["id"],)).fetchall()
        except organize.MoveError:                # it is being approved or rejected right now
            raise Later() from None
    # A round reads up to two hundred files at its start. One that was approved while it was at those before it isn't where it
    # was then: a move from there can't be made, and stayed in Review, where nobody could approve it
    if not conn.execute("SELECT 1 FROM items WHERE id = %s AND path = %s", (it["id"], it["path"])).fetchone():
        raise Later()


def _why_not(conn, act: dict[str, Any], it: dict[str, Any], target: str, to: str | None) -> str:
    """What stood in the way of a move that organize.propose didn't suggest."""
    if why := organize.missing(target):
        return why
    if not to:                                    # what it lies in has gone since: a folder in there would be made, that one isn't
        return organize.not_there(target.split("/")[0])
    if act.get("review") and locked.is_locked(conn, target):
        return "that folder is locked, and Review can't put anything there"
    if why := organize.refused(conn, posixpath.join(target, it["name"]), itself=True):
        return why
    if config.in_library(it["path"]):
        return "that's part of an app library (like a Lightroom catalog); moving it would break the app"
    if not organize.allowed(conn, it["path"], f"{target}/x", by_rule=True, itself=True):
        return "a file in somebody's private folder stays in there"
    return "that was rejected in Review before"


def perform(conn, a: dict[str, Any], it: dict[str, Any]) -> str:
    act, said = a["actions"], []
    d = it["doc_date"] or it["added_at"] or datetime.now()
    target = (act.get("folder") or "").replace("{year}", f"{d:%Y}").replace("{month}", f"{d:%m}")
    taken: list[dict[str, Any]] = []              # what waited in Review for it
    sid = None
    if target:                                    # first of all: when the file has to wait, nothing has been done to it yet
        moving = organize.noted(conn)
        if moving(it["path"]) or moving(posixpath.join(target, it["name"])) or scanner.moved_on(conn, it):
            raise Later()                         # the last of these also when the drive it's on has gone just now: it would be done with the file
        wants: dict[str, Any] = {"confidence": 1.0, "suggested_folder": target, "suggested_name": "", "tags": [], "reason": f"Automation: {a['name']}",
                                 "by_rule": True, "itself": not act.get("review")}
        to = organize.build_target(it, wants)
        if to == it["path"]:
            _make_way(conn, it, taken)            # it's where it belongs, and isn't asked to go elsewhere
        else:
            sid = organize.propose(conn, it, wants, make_way=lambda: _make_way(conn, it, taken))
            if not sid:                           # what waits in Review for it goes on waiting. Said first: after_ai goes by it
                said.append(f"no move: {_why_not(conn, act, it, target, to)}")
    if act.get("category") or act.get("add_tags"):
        conn.execute("""UPDATE items SET category = coalesce(%s, category), tags = (SELECT array(SELECT DISTINCT unnest(tags || %s::text[]))),
                        updated_at = now() WHERE id = %s""", (act.get("category"), act.get("add_tags") or [], it["id"]))
        said.append(" and ".join(filter(None, [act.get("category") and f"category {act['category']}",
                                               act.get("add_tags") and "tags " + " ".join("#" + t for t in act["add_tags"])])))
    note = act.get("note") or ""
    if act.get("remind_before") is not None:
        conn.execute("INSERT INTO reminders (item_id, text, before_days) VALUES (%s, %s, %s)", (it["id"], note, act["remind_before"]))
        said.append(f"a reminder {act['remind_before']} days before it ends")
    if act.get("remind_after") is not None:
        on = date.today() + timedelta(days=act["remind_after"])
        conn.execute("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, %s, %s)", (it["id"], note, on))
        said.append(f"a reminder on {on:%b %-d, %Y}")
    if sid and not act.get("review"):
        try:
            said.append(f"moved to {organize.approve(conn, sid).rsplit('/', 1)[0]}")
        except Exception:                         # a full disk, say: what waited in Review for it waits there again
            _back_in_review(conn, taken)
            raise
    elif sid:
        said.append("a move waiting in Review")
    if act.get("notify"):
        from . import notify
        if notify.enabled():
            why = notify.tell(a["name"], f"{it['title'] or it['name']}" + (f": {note}" if note else "") + (f" ({'; '.join(said)})" if said else ""),
                              f"#/search?open={it['id']}", "automation")
            said.append(f"the alert didn't go out yet ({why})" if why else "an alert")
    text = "; ".join(said) or "nothing left to do"
    activity.log("move", f"Automation “{a['name']}” on {it['path']}: {text}"[:400], conn=conn, who="")
    return text[:300]


def _back_in_review(conn, taken: list[dict[str, Any]]) -> None:
    for s in taken:
        conn.execute("""INSERT INTO suggestions (id, item_id, from_path, to_path, reason, confidence, created_at)
                        SELECT %(id)s, %(item_id)s, %(from_path)s, %(to_path)s, %(reason)s, %(confidence)s, %(created_at)s
                        WHERE EXISTS (SELECT 1 FROM items WHERE id = %(item_id)s AND path = %(from_path)s)
                          AND NOT EXISTS (SELECT 1 FROM suggestions WHERE item_id = %(item_id)s AND status = 'pending')""", s)


# How `said` begins for a file that an automation didn't get to its folder: it couldn't, or something went wrong
NOT_FILED = ("no move: ", "Didn't work: ")


def after_ai(conn, item_id: int, result: dict[str, Any]) -> dict[str, Any]:
    """The AI finished a file an automation already handled: what the automation set stays, and a
    file it moved isn't suggested somewhere else. One that it couldn't move still is."""
    for r in conn.execute("""SELECT a.actions, r.said FROM automation_runs r JOIN automations a ON a.id = r.automation_id
                             WHERE r.item_id = %s AND r.matched""", (item_id,)):
        act = r["actions"]
        if act.get("category"):
            result["category"] = act["category"]
        result["tags"] = list(dict.fromkeys([*(act.get("add_tags") or []), *(result.get("tags") or [])]))[:12]
        if act.get("folder") and not (r["said"] or "").startswith(NOT_FILED):
            result["confidence"] = 0.0
    return result


# ---------------------------------------------------------------- reminders
DUE = "coalesce(r.on_date, i.expires - r.before_days)"


def coming_up(conn, days: int, past: int) -> list[dict[str, Any]]:
    """Reminders as rows for Coming up."""
    rows = conn.execute(f"""SELECT i.id, i.path, i.name, i.title, i.doc_type, i.correspondent, NULL::numeric AS amount, i.doc_date, i.category, i.ext, i.kind,
                                   {DUE} AS expires, r.id AS reminder_id, r.text
                            FROM reminders r JOIN items i ON i.id = r.item_id
                            WHERE NOT r.dismissed AND {DUE} BETWEEN current_date - %s::int AND current_date + %s::int ORDER BY 12""", (past, days)).fetchall()
    return [{**{k: v for k, v in r.items() if k != "text"}, "source": "document", "what": "reminder", "label": r["text"] or "Reminder", "warn_days": 0} for r in rows]


def alerts(conn) -> list[tuple[str, str, str, str, str]]:
    out = []
    for r in conn.execute(f"""SELECT r.id, r.text, r.before_days, i.id AS item, i.name, i.title, i.expires FROM reminders r JOIN items i ON i.id = r.item_id
                              WHERE r.sent_at IS NULL AND NOT r.dismissed AND {DUE} <= current_date""").fetchall():
        conn.execute("UPDATE reminders SET sent_at = now() WHERE id = %s", (r["id"],))
        what = r["title"] or r["name"]
        tail = f" It ends {r['expires']:%b %-d, %Y}." if r["before_days"] is not None and r["expires"] else ""
        out.append((r["text"] or f"Reminder: {what}", (what + "." if r["text"] else "You asked to be reminded about this.") + tail,
                    f"#/search?open={r['item']}", "due", "default"))
    return out


def _item(c, iid) -> dict[str, Any]:
    try:
        it = c.execute("SELECT id, path, expires FROM items WHERE id = %s", (int(iid),)).fetchone()
    except (TypeError, ValueError):
        it = None
    if not it or not accounts.in_scope(it["path"]):
        raise HTTPException(404, "no such file")
    sensitive.check_details(c, it["id"])
    return it


@router.get("/api/items/{item_id}/reminders")
def item_reminders(item_id: int):
    with db.connect() as c:
        _item(c, item_id)
        return c.execute(f"""SELECT r.id, r.text, r.on_date, r.before_days, r.sent_at, {DUE} AS due FROM reminders r JOIN items i ON i.id = r.item_id
                             WHERE r.item_id = %s AND NOT r.dismissed ORDER BY due NULLS LAST, r.id""", (item_id,)).fetchall()


@router.post("/api/items/{item_id}/reminders")
def add_reminder(item_id: int, body: dict = Body(...)):
    on, before = body.get("on_date") or None, body.get("before_days")
    try:
        on_d = date.fromisoformat(on) if on else None
        before_n = None if on_d or before in (None, "") else max(0, min(3650, int(before)))
    except (TypeError, ValueError):
        raise HTTPException(400, "Pick a day")
    with db.connect() as c:
        it = _item(c, item_id)
        accounts.need("organize", it["path"])
        if on_d is None and (before_n is None or not it["expires"]):
            raise HTTPException(400, "Pick a day" if before_n is None else "This file has no end date yet; set one, or pick a day")
        c.execute("INSERT INTO reminders (item_id, text, on_date, before_days) VALUES (%s, %s, %s, %s)", (item_id, str(body.get("text") or "").strip()[:200], on_d, before_n))
    return item_reminders(item_id)


@router.delete("/api/reminders/{rid}")
def drop_reminder(rid: int):
    with db.connect() as c:
        r = c.execute("SELECT item_id FROM reminders WHERE id = %s", (rid,)).fetchone()
        if r:
            accounts.need("organize", _item(c, r["item_id"])["path"])
            c.execute("UPDATE reminders SET dismissed = true WHERE id = %s", (rid,))
    return {"ok": True}


# ---------------------------------------------------------------- the Automations page
def _owner() -> None:
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can do that")


@router.get("/api/automations")
def list_automations():
    _owner()
    with db.connect() as c:
        rows = c.execute("""SELECT a.*, (SELECT count(*) FROM automation_runs r WHERE r.automation_id = a.id AND r.matched) AS times
                            FROM automations a ORDER BY a.id""").fetchall()
        for a in rows:
            a["recent"] = c.execute("""SELECT r.at, r.said, i.id, i.name FROM automation_runs r JOIN items i ON i.id = r.item_id
                                       WHERE r.automation_id = %s AND r.matched ORDER BY r.at DESC LIMIT 5""", (a["id"],)).fetchall()
        # An Admin isn't told of a locked folder: without the whole automation that names one. With the folder left empty it
        # would be about every file, once it's saved again
        shut = locked.folders(c)
        return [a for a in rows if all(a[k] == locked.unsaid(c, a[k], shut) for k in ("name", "match", "actions"))]


@router.post("/api/automations")
def make(request: Request, body: dict = Body(...)):
    _owner()
    name, on, match, act = _clean(body)
    with db.connect() as c:
        r = c.execute("INSERT INTO automations (name, enabled, match, actions) VALUES (%s, %s, %s, %s) RETURNING id", (name, on, Jsonb(match), Jsonb(act))).fetchone()
    activity.log("settings", f"Made the automation “{name}”", request)
    return r


@router.put("/api/automations/{aid}")
def change(aid: int, request: Request, body: dict = Body(...)):
    _owner()
    with db.connect() as c:
        had = c.execute("SELECT match->>'folder' AS folder, actions->>'folder' AS target FROM automations WHERE id = %s", (aid,)).fetchone()
    name, on, match, act = _clean(body, tuple((had or {}).values()))
    with db.connect() as c:
        # "Run on files already here" put `since` back to the year 2000 (run_existing). It stops counting
        # with the next change: otherwise the changed automation would go over every file on the NAS,
        # and the form says they stay as they are. Only that button reaches the older files.
        r = c.execute("""UPDATE automations SET name = %s, enabled = %s, match = %s, actions = %s,
                         since = CASE WHEN (%s AND NOT enabled) OR since <= %s THEN now() ELSE since END WHERE id = %s RETURNING id""",
                      (name, on, Jsonb(match), Jsonb(act), on, EPOCH, aid)).fetchone()
        if not r:
            raise HTTPException(404)
        # files it looked at and passed over may match now, but only ones that arrived after `since`
        c.execute("DELETE FROM automation_runs WHERE automation_id = %s AND NOT matched AND at > now() - interval '1 day'", (aid,))
    activity.log("settings", f"Changed the automation “{name}”", request)
    return r


@router.delete("/api/automations/{aid}")
def remove(aid: int, request: Request):
    _owner()
    with db.connect() as c:
        r = c.execute("DELETE FROM automations WHERE id = %s RETURNING name", (aid,)).fetchone()
    if r:
        activity.log("settings", f"Deleted the automation “{r['name']}”", request)
    return {"ok": True}


@router.post("/api/automations/test")
def test(body: dict = Body(...)):
    """How many files already here match."""
    _owner()
    with db.connect() as c:                               # a saved one keeps its folder while that's away (change), and nobody says here which one it is
        kept = tuple(r["folder"] for r in c.execute("SELECT DISTINCT match->>'folder' AS folder FROM automations"))
    match = _clean({**body, "actions": {"notify": True}}, kept)[2]
    w, p = _where(match)
    with db.connect() as c:
        try:
            with c.transaction():
                c.execute("SET LOCAL statement_timeout = '15s'")
                n = c.execute(f"SELECT count(*) AS n FROM items WHERE {w}", p).fetchone()["n"]
                sample = c.execute(f"SELECT id, path, name FROM items WHERE {w} ORDER BY mtime DESC NULLS LAST LIMIT 6", p).fetchall()
        except psycopg.errors.QueryCanceled:
            raise HTTPException(400, "That took too long to check. Make the pattern simpler")
    return {"matched": n, "sample": sample}


@router.post("/api/automations/{aid}/existing")
def run_existing(aid: int, request: Request):
    """Do it for the files already here too."""
    _owner()
    with db.connect() as c:
        r = c.execute("UPDATE automations SET since = %s WHERE id = %s AND enabled RETURNING name", (EPOCH, aid)).fetchone()
        if not r:                                     # one that's off does nothing, and turning it on starts from then (change)
            off = c.execute("SELECT name FROM automations WHERE id = %s", (aid,)).fetchone()
            if not off:
                raise HTTPException(404)
            raise HTTPException(409, f"“{off['name']}” is switched off. Turn it on first, then run it on the files already here.")
        c.execute("DELETE FROM automation_runs WHERE automation_id = %s AND NOT matched", (aid,))
    activity.log("move", f"Started the automation “{r['name']}” on the files already here", request)
    return {"ok": True}
