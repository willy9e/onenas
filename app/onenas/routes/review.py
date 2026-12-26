"""Review: filing suggestions, saved views, rules made from a correction, History and undo."""
import json
import os
import posixpath
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from .. import accounts, activity, config, db, files, films, locked, organize, rename, rules
from .common import conn
from .filing_rules import check_folder, sees_typed

router = APIRouter()

# ---------------------------------------------------------------- review queue
# How Review can group pending suggestions. Only these fixed SQL expressions are ever used.
GROUP_BY = {
    "to": "regexp_replace(s.to_path, '/?[^/]*$', '')",          # the folder they'd move to
    "from": "regexp_replace(s.from_path, '/?[^/]*$', '')",      # the folder they're in now
    "category": "coalesce(nullif(i.category, ''), '(no category)')",
}


KINDS = ("document", "image", "video", "other")
KIND_GROUPS = {"document": ["pdf", "document", "spreadsheet", "presentation", "finance", "ebook", "email", "calendar", "contact"],
               "image": ["image", "design"], "video": ["video"]}


def _view_filter(f):
    """Review's extra filters, from a saved view or the query string: max_conf, kind, src (text in the
    folder it's in now) and q (text in the file name). Returns SQL and parameters."""
    sql = ""
    params: list[Any] = []
    try:
        mx = float(f.get("max_conf") if f.get("max_conf") not in (None, "") else 1)
    except (TypeError, ValueError):
        raise HTTPException(400, "bad max_conf")
    if mx < 1:
        sql += " AND s.confidence < %s - 1e-6"
        params.append(max(0.0, mx))
    kind = f.get("kind") or ""
    if kind:
        if kind not in KINDS:
            raise HTTPException(400, "unknown kind")
        if kind == "other":
            sql += " AND coalesce(i.kind, '') <> ALL(%s)"
            params.append([k for g in KIND_GROUPS.values() for k in g])
        else:
            sql += " AND i.kind = ANY(%s)"
            params.append(KIND_GROUPS[kind])
    if f.get("found"):
        sql += " AND s.folder AND s.found = %s"
        params.append(str(f["found"]))
    for k, col in (("src", "regexp_replace(s.from_path, '/?[^/]*$', '')"), ("q", "regexp_replace(s.from_path, '^.*/', '')")):
        v = str(f.get(k) or "").strip()[:200]
        if v:
            sql += f" AND {col} ILIKE %s"
            params.append("%" + v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    return sql, params


def _seen(c):
    """SQL and parameters that keep a list of suggestions (s, with their files i) to those this account may see:
    where the file was when it was suggested, where it would go, and where it is now."""
    return accounts.view_sql(c, "s.from_path", "s.to_path", "i.path")


def _number(c, sid):
    """The number of a suggestion, or 0, which none ever has, when this account may not see it: whatever is
    asked of it then gets the answer it would get if there were no such suggestion."""
    s = c.execute("SELECT s.from_path, s.to_path, i.path AS now FROM suggestions s JOIN items i ON i.id = s.item_id WHERE s.id=%s", (sid,)).fetchone()
    if not s or not accounts.in_view(c, s["from_path"], s["to_path"], s["now"]):
        return 0
    accounts.need("organize", s["from_path"], s["to_path"], s["now"])
    return sid


def _group_filter(c, by, key, min_conf, extra=None):
    """SQL and parameters for "pending suggestions in this group" (by must be a GROUP_BY key)."""
    sql: str
    params: list[Any]
    sql, params = "s.status = 'pending' AND s.confidence >= %s - 1e-6", [min_conf]   # REAL: 0.9 is 0.8999…
    sc, sp = _seen(c)
    sql += sc
    params += sp
    if extra:
        x, xp = _view_filter(extra)
        sql += x
        params += xp
    if by:
        if by not in GROUP_BY:
            raise HTTPException(400, "unknown grouping")
        if key is not None:
            sql += f" AND {GROUP_BY[by]} = %s"
            params.append(key)
    return sql, params


@router.get("/api/suggestions")
def suggestions(status: str = "pending", limit: int = Query(200, ge=1, le=1000),
                by: str = "", key: str | None = None, min_conf: float = Query(0, ge=0, le=1),
                max_conf: float = Query(1, ge=0, le=1), kind: str = "", src: str = Query("", max_length=200),
                q: str = Query("", max_length=200)):
    extra = {"max_conf": max_conf, "kind": kind, "src": src, "q": q}
    with conn() as c:
        if by or min_conf or any(extra[k] for k in ("kind", "src", "q")) or max_conf < 1:
            where, params = _group_filter(c, by, key, min_conf, extra)
        else:
            sc, sp = _seen(c)
            where, params = "s.status = %s" + sc, [status, *sp]
        # sensitive: the page shows a file's picture, and blurs a marked one for an account that blurs those. One that
        # hides them gets the row all the same, without the picture: the file still has to be filed
        return c.execute(
            f"""SELECT s.*, i.summary, i.category, i.tags, i.size, i.ext, i.kind, i.correspondent, i.doc_type,
                       coalesce(i.sensitive, false) AS sensitive
                FROM suggestions s JOIN items i ON i.id = s.item_id
                WHERE {where} ORDER BY s.confidence DESC, s.created_at DESC LIMIT %s""",
            (*params, limit)).fetchall()


@router.get("/api/suggestions/groups")
def suggestion_groups(by: str = "to", min_conf: float = Query(0, ge=0, le=1), max_conf: float = Query(1, ge=0, le=1),
                      kind: str = "", src: str = Query("", max_length=200), q: str = Query("", max_length=200)):
    """Pending suggestions grouped, so a whole group can be approved or rejected at once."""
    if by not in GROUP_BY:
        raise HTTPException(400, "unknown grouping")
    with conn() as c:
        where, params = _group_filter(c, "", None, min_conf, {"max_conf": max_conf, "kind": kind, "src": src, "q": q})
        groups = c.execute(
            f"""SELECT {GROUP_BY[by]} AS key, count(*) AS n, count(*) FILTER (WHERE s.folder) AS folders, round(avg(s.confidence)::numeric, 2)::float AS avg_conf,
                       count(*) FILTER (WHERE NOT s.folder AND {GROUP_BY["to"]} = {GROUP_BY["from"]}) AS renames,
                       (array_agg(regexp_replace(s.from_path, '^.*/', '') ORDER BY s.confidence DESC))[1:3] AS examples
                FROM suggestions s JOIN items i ON i.id = s.item_id
                WHERE {where}
                GROUP BY 1 ORDER BY n DESC, key LIMIT 200""", params).fetchall()
        # all that fit, also those in groups past the 200 sent: what "Approve all" takes (bulk, below), and the
        # newest of them, for it to stop at
        fit = c.execute(f"SELECT count(*) AS n, max(s.id) AS newest FROM suggestions s JOIN items i ON i.id = s.item_id WHERE {where}",
                        params).fetchone()
        total, found = waiting(c), films.found(c, _seen(c))
    return {"total": total, "matching": fit["n"], "newest": fit["newest"], "groups": groups, "found": found}


def waiting(c) -> int:
    """How many suggestions wait in Review, of those this account may see: the number beside its name in the menu."""
    sc, sp = _seen(c)
    return c.execute(f"SELECT count(*) AS n FROM suggestions s JOIN items i ON i.id = s.item_id WHERE s.status = 'pending'{sc}",
                     sp).fetchone()["n"]


# ---------------------------------------------------------------- saved Review views
VIEW_KEYS = {"by": str, "min": float, "max": float, "kind": str, "src": str, "q": str}


def _views(c):
    """The household's saved views, as they are kept, and which of them this account is given. The owner all of them;
    another account not one that looks in a folder it can't see, somebody's private one or a locked one: the view
    names that folder, and mostly is named after it."""
    try:
        kept = json.loads(db.get_state(c, "review_views") or "[]")
    except ValueError:
        kept = []
    typed = sees_typed(c)
    return kept if isinstance(kept, list) else [], lambda v: not isinstance(v, dict) or typed(str(v.get("src") or ""))


@router.get("/api/review/views")
def review_views():
    with conn() as c:
        kept, given = _views(c)
        return [v for v in kept if given(v)]


@router.put("/api/review/views")
def save_review_views(body: list = Body(...)):
    """The named filter sets shown above Review (at most 30). The pages send the whole list as they have it: the
    views this account isn't given (_views) stay as they are and where they are, and count among the thirty.
    One more than that is refused, and not left out without a word."""
    full = "There's room for 30 saved views, everybody's together. Delete one first, then save this one again"
    if len(body) > 30:
        raise HTTPException(400, full)
    out = clean_review_views(body)
    with conn() as c:
        kept, given = _views(c)
        rest = [(at, v) for at, v in enumerate(kept) if not given(v)]
        out = [v for v in out if given(v)]
        if len(out) + len(rest) > 30:
            raise HTTPException(400, full)
        kept = list(out)
        for at, v in rest:
            kept.insert(min(at, len(kept)), v)
        db.set_state(c, "review_views", json.dumps(kept))
    return out


def clean_review_views(body):
    out = []
    for v in body[:30]:
        if not isinstance(v, dict) or not str(v.get("name") or "").strip():
            raise HTTPException(400, "each view needs a name")
        view: dict[str, Any] = {"name": str(v["name"]).strip()[:60]}
        for k, t in VIEW_KEYS.items():
            if v.get(k) not in (None, ""):
                try:
                    view[k] = t(v[k]) if t is float else str(v[k])[:200]
                except (TypeError, ValueError):
                    raise HTTPException(400, f"bad {k}")
        if view.get("by", "to") not in GROUP_BY or view.get("kind", "") not in ("", *KINDS):
            raise HTTPException(400, "bad grouping or kind")
        for k in ("min", "max"):
            if k in view:
                view[k] = min(1.0, max(0.0, view[k]))
        out.append(view)
    return out


# ---------------------------------------------------------------- rules from Review
# Folders everything lands in: "every file in here goes to X" would be wrong
CATCH_ALL = {"downloads", "download", "desktop", "inbox", "scans", "scan", "scanned", "documents", "docs", "misc",
             "unsorted", "temp", "tmp", "new folder", "camera uploads", "dcim", "camera roll", "uploads", "_inbox", "to sort"}


def _rule_from(c, sid, folder):
    """A rule that files files like this suggestion's into `folder` (None: the one that's suggested), matched on
    the sender the AI found or else the folder the file is in now. Returns (rule, description)."""
    if folder is not None and not folder.strip(" /"):        # the box was emptied: that doesn't mean the suggested one
        raise HTTPException(400, "Pick a folder for the rule first")
    s = c.execute("""SELECT s.*, i.correspondent, i.name FROM suggestions s JOIN items i ON i.id = s.item_id
                     WHERE s.id = %s""", (_number(c, sid),)).fetchone()
    if not s:
        raise HTTPException(404, "no such suggestion")
    if s["folder"]:
        raise HTTPException(400, "That's a whole folder, and rules are for files")
    suggested = posixpath.dirname(s["to_path"])
    folder = organize.picked(folder or suggested, (suggested,))
    if not folder or not os.path.isdir(os.path.join(config.DATA_ROOT, folder.split("/")[0])):
        raise HTTPException(400, "pick a folder inside an existing top-level folder")
    check_folder(c, folder, typed=folder != suggested)
    who = (s["correspondent"] or "").strip()
    src = posixpath.dirname(s["from_path"])
    if len(who) >= 3:
        rule = {"name": f"{who} → {folder}", "field": "any", "match_type": "contains", "pattern": who}
        describe = f"files from {who}"
    elif src and posixpath.basename(src).lower() not in CATCH_ALL:
        rule = {"name": f"{src} → {folder}", "field": "path", "match_type": "contains", "pattern": src + "/"}
        describe = f"files in {src}"
    else:
        raise HTTPException(400, "this file has no sender to match on, and it's in a catch-all folder, so a rule "
                                 "would catch too much. Make one in Rules instead")
    if len(rule["pattern"]) > rules.MAX_PATTERN:        # cut to fit, it would also catch what merely begins the same
        what = "the name of this file's sender" if rule["field"] == "any" else "the path of the folder this file is in"
        raise HTTPException(400, f"{what} is longer than the {rules.MAX_PATTERN} characters a rule can match on. "
                                 "Make one in Rules instead, on a part of it")
    rule.update(target_folder=folder, enabled=True, priority=100, add_tags=[], set_category=None)
    return rule, describe


def _stays(c, target: str) -> tuple[str, list]:
    """SQL that leaves out the files a rule for `target` may not take along: one that's in somebody's private folder by
    now stays in there (organize.allowed)."""
    if not accounts.has_homes(c):
        return "", []
    like = lambda f: accounts._esc(f) + "/%"
    return " AND (path NOT LIKE %s OR path LIKE %s)", [like(config.HOMES_FOLDER) + "/%", like(accounts.home_in(target + "/x") or "")]


@router.get("/api/suggestions/{sid}/rule")
def rule_preview(sid: int, folder: str | None = Query(None, max_length=500), to: str | None = Query(None, max_length=4096)):
    """What a rule that files files like this one into `folder` would be. Or `to`, all that is in Review's box: the
    folder Approve would put the file in then, as only the NAS knows whether that names a folder or a file."""
    with conn() as c:
        if to is not None:
            try:
                folder = posixpath.dirname(_destination(c, sid, to) or "")
            except (organize.MoveError, OSError) as e:
                raise HTTPException(409, str(e))
        rule, describe = _rule_from(c, sid, folder)
        where, params = rules.sql_where(rule)
        (sc, sp), (stay, home) = _seen(c), _stays(c, rule["target_folder"])
        n = c.execute(f"""SELECT count(*) AS n FROM suggestions s JOIN items i ON i.id = s.item_id WHERE s.status = 'pending' AND s.id <> %s
                          AND s.item_id IN (SELECT id FROM items WHERE {where}{stay}){sc}""", (sid, *params, *home, *sp)).fetchone()["n"]
    return {"rule": rule, "describe": describe, "folder": rule["target_folder"], "waiting": n}


@router.post("/api/suggestions/{sid}/rule")
def rule_create(sid: int, body: dict = Body(default={})):
    """Make the rule, and point the other waiting suggestions it matches at its folder."""
    with conn() as c:
        folder = body.get("folder")
        rule, _ = _rule_from(c, sid, None if folder is None else str(folder))
        rules.validate(rule)
        with c.transaction():
            rules.one_at_a_time(c)
            # A rule that does the same will do. One that's switched off doesn't, nor one that comes after others.
            there = c.execute("""SELECT id, name FROM rules WHERE enabled AND field = %(field)s AND match_type = %(match_type)s
                                 AND pattern = %(pattern)s AND target_folder = %(target_folder)s AND priority <= %(priority)s
                                 ORDER BY priority, id LIMIT 1""", rule).fetchone()
            if there:
                rid, rule["name"] = there["id"], there["name"]
            else:
                rid = c.execute("""INSERT INTO rules (name, field, match_type, pattern, target_folder, priority)
                                   VALUES (%(name)s, %(field)s, %(match_type)s, %(pattern)s, %(target_folder)s, %(priority)s)
                                   RETURNING id""", rule).fetchone()["id"]
        rules.invalidate()
        where, params = rules.sql_where(rule)
        stay, home = _stays(c, rule["target_folder"])
        ids = [r["id"] for r in c.execute(f"""SELECT s.id FROM suggestions s WHERE s.status = 'pending' AND NOT s.folder
                                               AND s.item_id IN (SELECT id FROM items WHERE {where}{stay}) ORDER BY s.id""", (*params, *home))]
        # One that the rule sends somewhere else is put there as a new suggestion, under a number of its own,
        # instead of being changed where it stands: a Review page read before the rule still has the old
        # number, and approving that must not move the file to a place the page never showed. The one the
        # rule was made from keeps its number (its card is where the folder was chosen), and so does one that
        # goes there anyway. One that's being approved or rejected at this very moment is left to that: the
        # lock is organize's, taken for a few hundred at a time, as the database has room for only so many.
        # One whose file is in the rule's folder already has nothing left to suggest, and goes.
        moved = 0
        for i in range(0, len(ids), 500):
            moved += c.execute(f"""
                WITH hit AS MATERIALIZED (
                    SELECT id, %(folder)s || '/' || regexp_replace(to_path, '^.*/', '') AS dest
                    FROM suggestions WHERE id = ANY(%(ids)s) AND status = 'pending'
                ), free AS MATERIALIZED (
                    SELECT id, dest FROM hit WHERE pg_try_advisory_xact_lock({organize.DECIDING}, (id %% 2147483648)::int)
                ), there AS (
                    DELETE FROM suggestions s USING free f
                    WHERE s.id = f.id AND s.status = 'pending' AND s.from_path = f.dest
                ), kept AS (
                    UPDATE suggestions s SET to_path = f.dest, reason = %(why)s, confidence = 1.0 FROM free f
                    WHERE s.id = f.id AND s.status = 'pending' AND s.from_path <> f.dest AND (s.to_path = f.dest OR s.id = %(sid)s)
                    RETURNING s.id
                ), old AS (
                    DELETE FROM suggestions s USING free f
                    WHERE s.id = f.id AND s.status = 'pending' AND s.from_path <> f.dest AND s.to_path <> f.dest AND s.id <> %(sid)s
                    RETURNING s.item_id, s.from_path, f.dest, s.created_at
                ), new AS (
                    INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence, created_at)
                    SELECT item_id, from_path, dest, %(why)s, 1.0, created_at FROM old
                    RETURNING id
                )
                SELECT (SELECT count(*) FROM kept) + (SELECT count(*) FROM new) AS n""",
                {"folder": rule["target_folder"], "ids": ids[i:i + 500], "why": f"Rule: {rule['name']}", "sid": sid}).fetchone()["n"]
    return {"id": rid, "name": rule["name"], "retargeted": moved}


def _makeable(rel, suggested):
    """The folders on the way to `rel` that aren't there yet are made by the move. Each is checked as New folder in
    Browse checks a name, and the way mustn't run through a file: said here, before anything is tried, it's said in
    OneNAS's words and the suggestion goes on waiting. A folder that's there is taken under whatever name it has
    (over the network share more can be written), and so is one on the way to the place that was `suggested`: a rule's
    folder can be called "Tax: 2024", and whoever changes only the file's name hasn't typed that."""
    *folders, name = rel.split("/")
    ours = suggested.split("/")[:-1]
    there = files._root()
    for n, folder in enumerate(folders):
        full = os.path.join(there, folder)
        if not os.path.lexists(full):
            for deep, new in enumerate(folders[n:], n + 1):
                files._fits(there, new if folders[:deep] == ours[:deep] else files._name(new))
            break
        if not os.path.isdir(full):
            raise HTTPException(400, f"{'/'.join(folders[:n + 1])} is a file, and files can only go into a folder")
        there = full
    files._fits(there, name)


def _destination(c, sid, to_path=None):
    """Where approving this suggestion may take its file: the place it suggests (None), or `to_path`, what
    somebody put there instead. Either way it's a move like one in Browse and follows its rules: not into a
    locked folder, someone else's private one, the Trash or an app's library. A folder means into it, under
    the name suggested, and a name typed without the file's ending, or with another, gets it added: no app
    could tell any more what's in the file."""
    s = c.execute("SELECT from_path, to_path, folder FROM suggestions WHERE id=%s AND status='pending'", (_number(c, sid),)).fetchone()
    if not s:
        raise organize.MoveError("suggestion not pending")
    typed = str(to_path or "").strip()
    rel, full = files._abs(organize.picked(str(to_path), (s["to_path"],)) if typed else s["to_path"])
    other = bool(typed) and rel != s["to_path"]
    if other:
        now, suggested = (posixpath.basename(s[k]) for k in ("from_path", "to_path"))
        if typed.endswith("/") or os.path.isdir(full):
            rel = posixpath.join(rel, suggested)
            accounts.check_path(rel)            # Users itself may be seen by all, what's right in it may not
        else:
            ending = "" if s["folder"] else os.path.splitext(now)[1]
            if not rel.lower().endswith(ending.lower()):
                rel += ending
            if posixpath.basename(rel) not in (now, suggested):
                files._name(posixpath.basename(rel))
    files._not_ours(rel)        # also what's on the card itself: a rule from before may still name one of OneNAS's own folders
    files._not_the_nas(c, rel, folder=s["folder"])
    files._guard(c, rel)
    accounts.need("organize", rel)
    if s["folder"]:         # as when it's moved in Browse
        files._whole(c, s["from_path"])
        files._not_a_home(c, s["from_path"])
        files._not_drive(c, s["from_path"])
    if other:               # after the lock was looked at: what's in a locked folder isn't told to anyone
        _makeable(rel, s["to_path"])
    return rel if typed else None


@router.post("/api/suggestions/{sid}/approve")
def approve(sid: int, body: dict = Body(default={})):
    with conn() as c:
        try:
            return {"to_path": organize.approve(c, sid, _destination(c, sid, body.get("to_path")))}
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))


@router.post("/api/suggestions/{sid}/reject")
def reject(sid: int):
    with conn() as c:
        try:
            organize.reject(c, _number(c, sid))
        except organize.MoveError as e:
            raise HTTPException(409, str(e))
    return {"ok": True}


@router.post("/api/suggestions/bulk")
def bulk(request: Request, body: dict = Body(...)):
    """Approve or reject the given ids, or a whole group: {"group": {"by", "key", "min_conf"}}. With "upto" (the
    groups' `newest`), only what was waiting when they were counted: files go on coming in while Review is open.
    With "places" ({a file's number: a path}), a file among them goes to the place given for it, as when it's
    approved by itself: Review sends what was typed for files that aren't on the page."""
    action, ids = body.get("action"), body.get("ids") or []
    if action not in ("approve", "reject"):
        raise HTTPException(400, "action must be approve or reject")
    places = body.get("places") or {}
    if not isinstance(places, dict):
        raise HTTPException(400, "“places” is where each file is to go, by its number")
    done, failed = [], []
    with conn() as c:
        g = body.get("group")
        if isinstance(g, dict):
            try:
                min_conf = min(1.0, max(0.0, float(g.get("min_conf") or 0)))
            except (TypeError, ValueError):
                raise HTTPException(400, "bad min_conf")
            if g.get("key") is None and not g.get("all"):
                raise HTTPException(400, "pick a group")
            where, params = _group_filter(c, g.get("by") or "to", None if g.get("all") else str(g["key"]), min_conf,
                                          {k: g.get(k) for k in ("max_conf", "kind", "src", "q", "found")})
            if g.get("upto") is not None:
                try:
                    params.append(int(g["upto"]))
                except (TypeError, ValueError, OverflowError):
                    raise HTTPException(400, "bad upto")
                where += " AND s.id <= %s"
            ids = [r["id"] for r in c.execute(
                f"SELECT s.id FROM suggestions s JOIN items i ON i.id = s.item_id WHERE {where} "
                "ORDER BY s.confidence DESC LIMIT 5000", params)]
        for sid in ids:
            try:
                if action == "approve":
                    s = c.execute("SELECT item_id FROM suggestions WHERE id = %s", (int(sid),)).fetchone() if places else None
                    organize.approve(c, int(sid), _destination(c, int(sid), places.get(str(s["item_id"])) if s else None))
                elif action == "reject":
                    organize.reject(c, _number(c, int(sid)))
                done.append(sid)
            except Exception as e:
                failed.append({"id": sid, "error": str(getattr(e, "detail", e))})
    if done:
        activity.log("move", f"{'Approved' if action == 'approve' else 'Rejected'} {len(done):,} filing suggestion{'s' if len(done) != 1 else ''}", request)
    return {"done": done, "failed": failed}


HISTORY_STATUSES = ("", "approved", "rejected", "failed")


def _history_where(c, request, status, q):
    """The WHERE clause for Review's History: a status (or every decision) and text in either path, of the
    decisions this account may see."""
    if status not in HISTORY_STATUSES:
        raise HTTPException(400, "unknown status")
    where, params = ["s.status = %s" if status else "s.status <> 'pending'"], [status] if status else []
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(s.from_path ILIKE %s OR s.to_path ILIKE %s)")
        params += [like, like]
    sc, sp = locked.view_sql(c, request, "s.from_path", "s.to_path")
    return " AND ".join(where) + sc, [*params, *sp]


@router.get("/api/suggestions/history")
def suggestion_history(request: Request, status: str = "", q: str = Query("", max_length=300),
                       limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0)):
    """Decisions made in Review, newest first, each with whether it can be undone."""
    with conn() as c:
        where, params = _history_where(c, request, status, q)
        rows = c.execute(
            f"""SELECT s.id, s.item_id, s.from_path, s.to_path, s.status, s.error, s.decided_at, s.confidence, s.folder,
                       i.ext, i.kind, i.path AS now, coalesce(i.sensitive, false) AS sensitive, m.id AS move_id, m.undone_at,
                       EXISTS (SELECT 1 FROM suggestions p WHERE p.item_id = s.item_id AND p.status = 'pending') AS has_pending
                FROM suggestions s LEFT JOIN items i ON i.id = s.item_id
                LEFT JOIN LATERAL (SELECT id, undone_at FROM moves WHERE suggestion_id = s.id ORDER BY id DESC LIMIT 1) m ON true
                WHERE {where} ORDER BY s.decided_at DESC NULLS LAST, s.id DESC LIMIT %s OFFSET %s""",
            (*params, limit, offset)).fetchall()
        sc, sp = locked.view_sql(c, request, "from_path", "to_path")
        counts = {r["status"]: r["n"] for r in c.execute(
            f"SELECT status, count(*) AS n FROM suggestions WHERE status <> 'pending'{sc} GROUP BY status", sp)}
        total = c.execute(f"SELECT count(*) AS n FROM suggestions s WHERE {where}", params).fetchone()["n"]
        sees = accounts.sight(c)
        for r in rows:
            r["can_undo"] = sees(r.pop("now")) and not r["has_pending"] and r["item_id"] is not None
    return {"rows": rows, "counts": counts, "total": total}


BULK_UNDO_MAX = 5000


@router.post("/api/suggestions/undo")
def undo_decisions(request: Request, body: dict = Body(...)):
    """Undo many Review decisions: {"ids": [...]} or {"filter": {"status", "q"}} (everything History
    shows for that filter). Newest first; one that can't be undone is skipped, not fatal. One that somebody else has
    undone meanwhile (pressed on two devices at once, or again because the answer was slow) is undone, not skipped."""
    ids, flt = body.get("ids"), body.get("filter")
    with conn() as c:
        if isinstance(ids, list) and ids and not flt:
            if len(ids) > BULK_UNDO_MAX or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
                raise HTTPException(400, f"ids must be up to {BULK_UNDO_MAX} numbers")
            sc, sp = accounts.view_sql(c, "s.from_path", "s.to_path")
            where, params = "s.id = ANY(%s) AND s.status <> 'pending'" + sc, [ids, *sp]
        elif isinstance(flt, dict) and not ids:
            where, params = _history_where(c, request, str(flt.get("status") or ""), str(flt.get("q") or "")[:300])
        else:
            raise HTTPException(400, "send ids or a filter")
        now, np = accounts.view_sql(c, "i.path")          # nor of a file that has gone where this account can't see it
        # `away`: its file is where the yes put it, going by its last move, as organize.reopen does. All in one go: looked up for
        # one after the other, that's every move there ever was, once for each that was rejected
        order = c.execute(f"""SELECT s.id, s.from_path, s.to_path, i.path AS now, m.id IS NOT NULL AND m.undone_at IS NULL AS away
                              FROM suggestions s JOIN items i ON i.id = s.item_id
                              LEFT JOIN (SELECT DISTINCT ON (suggestion_id) suggestion_id, id, undone_at FROM moves
                                         WHERE suggestion_id IS NOT NULL ORDER BY suggestion_id, id DESC) m ON m.suggestion_id = s.id
                              WHERE {where}{now}
                              ORDER BY s.decided_at DESC NULLS LAST, s.id DESC LIMIT %s""", (*params, *np, BULK_UNDO_MAX)).fetchall()
        done = moved = theirs = 0
        skipped = []
        for r in order:
            if why := accounts.why_not("organize", r["from_path"], r["to_path"], r["now"]):
                skipped.append({"id": r["id"], "reason": why})
                continue
            try:
                # By turns for each: a file is back a moment before that's written down, and would be in the other's way
                with rename._one_at_a_time(c, f"review {r['id']}") as free:
                    if not free:
                        raise organize.MoveError(organize.BUSY)
                    if organize.reopen(c, r["id"]).startswith("moved back"):
                        moved += 1
                    done += 1
            except (organize.MoveError, OSError) as e:
                if c.execute("SELECT 1 FROM suggestions WHERE id = %s AND status = 'pending'", (r["id"],)).fetchone():
                    theirs += 1
                    moved += r["away"]
                else:
                    skipped.append({"id": r["id"], "reason": str(e)})
    if done:
        activity.log("move", f"Undid {done:,} Review decision{'s' if done != 1 else ''}", request)
    return {"ok": True, "done": done + theirs, "moved_back": moved, "skipped": len(skipped), "why": skipped[:5]}


@router.post("/api/suggestions/{sid}/undo")
def undo_decision(sid: int):
    with conn() as c:
        try:
            return {"ok": True, "result": organize.reopen(c, _number(c, sid))}
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))


@router.get("/api/moves")
def moves(request: Request, limit: int = Query(300, ge=1, le=2000), days: int = Query(3650, ge=1, le=3650),
          before: int | None = Query(None, ge=1), whole: bool = False):
    """The moves of the last `days` days, the newest first, `limit` at most. With `before`, the ones older than that
    move: how History asks for its next part, however many moves are made meanwhile. With `whole`, what was renamed
    or moved in one go (the moves that share a batch) counts as one towards `limit`, where its newest move is, and
    comes with every one of its moves: History shows it as one row. Counted move by move, one big rename was all
    of the list, and every move before it was out of reach."""
    with conn() as c:
        sc, sp = locked.view_sql(c, request, "from_path", "to_path")
        since, older, op = "moved_at > now() - make_interval(days => %s)", "", []
        if before is not None:
            at = c.execute("SELECT moved_at FROM moves WHERE id = %s", (before,)).fetchone()
            # two moves can be of the same moment: then the one made later comes first. (One that's gone: by number alone.)
            older, op = (" AND (moved_at, id) < (%s, %s)", [at["moved_at"], before]) if at else (" AND id < %s", [before])
        if not whole:
            return c.execute(f"SELECT * FROM moves WHERE {since}{sc}{older} ORDER BY moved_at DESC, id DESC LIMIT %s",
                             (days, *sp, *op, limit)).fetchall()
        # The newest move of each row, of the moves this account may see: its place in the list, and what `before` names
        rows = c.execute(f"""
            WITH seen AS (SELECT id, batch, moved_at FROM moves WHERE {since}{sc}),
                 newest AS (SELECT id, batch, moved_at FROM seen WHERE batch IS NULL
                            UNION ALL
                            (SELECT DISTINCT ON (batch) id, batch, moved_at FROM seen WHERE batch IS NOT NULL
                             ORDER BY batch, moved_at DESC, id DESC))
            SELECT id, batch FROM newest WHERE true{older} ORDER BY moved_at DESC, id DESC LIMIT %s""",
                         (days, *sp, *op, limit)).fetchall()
        return c.execute(f"SELECT * FROM moves WHERE (id = ANY(%s) OR batch = ANY(%s)){sc} ORDER BY moved_at DESC, id DESC",
                         ([r["id"] for r in rows], [r["batch"] for r in rows if r["batch"]], *sp)).fetchall()


@router.post("/api/moves/{mid}/undo")
def undo(mid: int):
    with conn() as c:
        m = c.execute("SELECT from_path, to_path FROM moves WHERE id=%s", (mid,)).fetchone()
        sees = bool(m) and accounts.in_view(c, m["from_path"], m["to_path"])
        if sees:
            accounts.need(*accounts.undoing(m["from_path"], m["to_path"]))
        try:
            # one this account may not see gets the answer of one that isn't there, which is what number 0 is
            return {"path": organize.undo(c, mid if sees else 0)}
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))
