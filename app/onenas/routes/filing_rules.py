"""Filing rules: make, change, test and apply them."""

import posixpath
import re

import psycopg
from fastapi import APIRouter, Body, HTTPException

from .. import accounts, config, locked, organize, rules
from .common import conn

router = APIRouter()

# ---------------------------------------------------------------- rules
RULE_FIELDS = ("name", "enabled", "field", "match_type", "pattern", "set_category",
               "add_tags", "target_folder", "priority")


def _priority(v):
    """A rule's place in the order: lower runs first, and 0 or less is a place like any other. Only a
    rule sent without one gets 100. The web form and the iPhone app send it as text."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return 100
    n = None
    if isinstance(v, int) and not isinstance(v, bool):
        n = v
    elif isinstance(v, float) and v.is_integer():
        n = int(v)
    elif isinstance(v, str) and re.fullmatch(r"\s*[+-]?\d+\s*", v):
        try:
            n = int(v)
        except ValueError:                              # more digits than Python will read
            pass
    if n is None:
        raise HTTPException(400, "Priority must be a whole number")
    if not -2 ** 31 <= n < 2 ** 31:                     # what the column holds
        raise HTTPException(400, f"Priority must be between {-2 ** 31:,} and {2 ** 31 - 1:,}")
    return n


def _rule_body(c, body, kept=()):        # kept: the folder it has already
    said = str(body.get("target_folder") or "")
    r = {
        "name": (body.get("name") or "").strip()[:100] or "Untitled rule",
        "enabled": bool(body.get("enabled", True)),
        "field": body.get("field") or "any",
        "match_type": body.get("match_type") or "contains",
        "pattern": (body.get("pattern") or "").strip(),
        "set_category": body.get("set_category") or None,
        "add_tags": [str(t).strip().lower()[:40] for t in body.get("add_tags") or [] if str(t).strip()],
        "target_folder": organize.picked(said, kept),
        "priority": _priority(body.get("priority")),
    }
    # "..", "../Bills": something was typed and nothing is left of it. Saved without a folder, and without a word, the
    # rule only tagged and filed nothing. An empty box, or just a slash, still means that it files nowhere.
    if not r["target_folder"] and said.replace("\\", "/").strip(organize.ENDS):
        raise HTTPException(400, "The folder must be inside OneNAS")
    if r["set_category"] and r["set_category"] not in config.CATEGORIES:
        raise HTTPException(400, "unknown category")
    try:
        rules.validate(r)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if r["target_folder"] and r["target_folder"] not in kept:
        check_folder(c, r["target_folder"])
    return r


def check_folder(c, folder, typed=True):
    """Refuses, in Browse's words, a folder that no rule may file into (organize.refused). One of OneNAS's own or the
    NAS's: what a rule put into the Trash or the NAS's recycle bin was emptied with it, and what it put among the
    originals of scans dropped out of every list at the next scan. A locked one, or an app's library: Review can't put
    anything there, so the rule found its files and suggested nothing, without a word why, and one made from Review
    sent the waiting cards where Approve refuses each of them.
    Not asked of the folder a rule has had since before this was refused, or since before the folder was locked: it
    can still be switched off, or given another one, and files nothing there (organize.propose).
    Nor a folder that isn't there yet and that New folder wouldn't make: the rule's first file would have it made. Asked
    only of one that was typed: Approve makes the folder a card suggests (routes/review.py's _makeable), so a rule can too."""
    if why := organize.refused(c, posixpath.join(folder, "x")) or typed and organize.cant_make(c, folder):            # a file in it
        raise HTTPException(400, why)


def _from(r):
    """The folders a rule files from, when it matches on one: "Users/Dad/Clinic letters/", as Review's "Always file files
    like this" writes it, or as it was typed in Rules. The form there looks in "Name, path or text" unless somebody
    picks another: a slash says that a folder is meant, as no file's name has one. What a regex has around a folder is
    none of its name: "^(Users\\/Dad|Scans)\\/". None for a rule on words."""
    said = r["pattern"]
    if r["match_type"] == "ext" or not (r["field"] == "path" or r["field"] == "any" and "/" in said):
        return []
    if r["match_type"] == "regex":
        said = re.sub(r"\\(\W)|\\\w|[\^$|()\[\]{}*+?]", lambda m: m[1] or "\n", said)
    return said.split("\n")


def sees_typed(c):
    """accounts.sight for a folder as somebody typed it to find files by: a rule's pattern on the path, Review's "In
    folder" box. Those find files whatever the capitals, so users/dad/letters names Dad's folder as Users/Dad/Letters
    does: what's typed is read with the capitals of the private or locked place it lies in."""
    sees = accounts.sight(c)
    if accounts.is_owner():
        return sees
    places = sorted({config.HOMES_FOLDER, accounts.home_of() or config.HOMES_FOLDER, *locked.folders(c)}, key=len, reverse=True)

    def ok(typed):
        typed = typed.strip(organize.ENDS)          # the files are found without the white space around it, too (_view_filter)
        for p in places:
            head = "/".join(typed.split("/")[:p.count("/") + 1])
            if accounts._alike(head) == accounts._alike(p):
                return sees(p + typed[len(head):])
        return sees(typed)
    return ok


@router.get("/api/rules")
def list_rules():
    with conn() as c:
        # A rule names the folder it files into. One that isn't there for this account, being locked or somebody
        # else's own, isn't told by this list either. Nor is a folder that a rule files from: it's the rule's pattern,
        # and the one made from Review has it in its name too.
        sees, typed = accounts.sight(c), sees_typed(c)
        return [r for r in c.execute("SELECT * FROM rules ORDER BY priority, id") if sees(r["target_folder"]) and all(map(typed, _from(r)))]


@router.post("/api/rules")
def create_rule(body: dict = Body(...)):
    with conn() as c:
        r = _rule_body(c, body)
    fields, marks, values = ", ".join(RULE_FIELDS), ", ".join(["%s"] * len(RULE_FIELDS)), [r[k] for k in RULE_FIELDS]
    with conn() as c, c.transaction():
        rules.one_at_a_time(c)
        # Saved twice, it's stored once
        row = c.execute(f"SELECT * FROM rules WHERE ({fields}) IS NOT DISTINCT FROM ({marks}) ORDER BY id LIMIT 1", values).fetchone()
        if not row:
            row = c.execute(f"INSERT INTO rules ({fields}) VALUES ({marks}) RETURNING *", values).fetchone()
    rules.invalidate()
    return row


@router.put("/api/rules/{rid}")
def update_rule(rid: int, body: dict = Body(...)):
    with conn() as c:
        had = c.execute("SELECT target_folder FROM rules WHERE id=%s", (rid,)).fetchone()
        r = _rule_body(c, body, tuple((had or {}).values()))
        row = c.execute(
            f"UPDATE rules SET {', '.join(k + '=%s' for k in RULE_FIELDS)} WHERE id=%s RETURNING *",
            [*[r[k] for k in RULE_FIELDS], rid]).fetchone()
    rules.invalidate()
    if not row:
        raise HTTPException(404)
    return row


@router.delete("/api/rules/{rid}")
def delete_rule(rid: int):
    with conn() as c:
        c.execute("DELETE FROM rules WHERE id=%s", (rid,))
    rules.invalidate()
    return {"ok": True}


@router.post("/api/rules/test")
def test_rule(body: dict = Body(...)):
    with conn() as c:
        # The form of a rule that's there counts too, as soon as it opens, and nobody says here which rule it is: the
        # folders that rules have by now aren't refused, as on saving, or one whose folder has been locked since would
        # show that sentence in place of what it matches
        r = _rule_body(c, body, tuple(x["target_folder"] for x in c.execute("SELECT DISTINCT target_folder FROM rules WHERE target_folder IS NOT NULL")))
        where, params = rules.sql_where(r)
        try:
            with c.transaction():
                c.execute("SET LOCAL statement_timeout = '15s'")     # a slow pattern can't tie up the database
                n = c.execute(f"SELECT count(*) AS n FROM items WHERE {where}", params).fetchone()["n"]
                sample = c.execute(f"SELECT id, path, name FROM items WHERE {where} "
                                   "ORDER BY mtime DESC NULLS LAST LIMIT 8", params).fetchall()
        except psycopg.errors.QueryCanceled:
            raise HTTPException(400, "That pattern took too long to check. Make it simpler")
    return {"matched": n, "sample": sample}


@router.post("/api/rules/{rid}/apply")
def apply_rule(rid: int):
    with conn() as c:
        r = c.execute("SELECT * FROM rules WHERE id=%s", (rid,)).fetchone()
        if not r:
            raise HTTPException(404)
        if why := organize.missing(r["target_folder"]):
            raise HTTPException(409, why)
        try:
            with c.transaction():
                c.execute("SET LOCAL statement_timeout = '60s'")
                return rules.apply_now(c, r)
        except psycopg.errors.QueryCanceled:
            raise HTTPException(400, "That rule took too long to apply. Make its pattern simpler")
