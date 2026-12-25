"""Doing things by asking: "move all 2024 Duke bills into Bills/Duke", "tag everything from State
Farm as insurance", "set the category of the Home Depot receipts to Home". Ask reads the request,
finds the files it means, and shows them first; nothing changes until you approve. Moves are a
batch in History (undo puts every file back), and tag and category changes keep what each file had
so they can be undone too.

Requests are read with plain patterns, so it works without the AI and does the same every time.
"""
import json
import os
import posixpath
import re
import unicodedata
import uuid
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from psycopg.types.json import Jsonb

from . import accounts, activity, config, db, files, livephoto, locked, organize, scanner, sensitive

router = APIRouter()
LIMIT = 2000
SHOW = 50
LEAD = r"^(?:please |can you |could you |ok |okay )*"
ALL = r"(?:all (?:of )?(?:the |my )?|every |each |my |the )?"
PUT = r"(?:put(?! together\b)|file) "       # "put together a list of what I paid to Duke" is a question
# Where they go. A name in quotes stands in the sentence as one mark (see parse). "The" or "my" before the name may be
# a word of the sentence ("to the Taxes folder") or the name's own first word (My Documents, The Beatles): see _target
FOLDER = r"(?P<the>the |my )?(?P<folder>folder )?(?P<target>[\w ./&'()+,-]+?|\")"
NAME = r"(?P<target>[\w &'+-]{1,40}?|\")"
PATTERNS = [
    # The first that fits is taken. Categories come before moves: "put the receipts in the category Home"
    # fits a move as well, into a folder called "category Home".
    ("category", re.compile(LEAD + r"(?:set|change|make) (?:the )?category (?:of|for) " + ALL + r"(?P<what>.+?) (?:to|as) " + NAME + r"[.!]?$", re.I)),
    ("category", re.compile(LEAD + PUT + ALL + r"(?P<what>.+?) (?:in|under) (?:the )?category " + NAME + r"[.!]?$", re.I)),
    ("move", re.compile(LEAD + r"(?:move |" + PUT + ")" + ALL + r"(?P<what>.+?) (?:in ?to|under|in) " + FOLDER + r"(?: folder)?[.!]?$", re.I)),
    ("tag", re.compile(LEAD + r"(?:tag|label|mark) " + ALL + r"(?P<what>.+?) (?:as|with)(?: a tag| the tag)? " + NAME + r"[.!]?$", re.I)),
    # "move all 2024 bills to Taxes". Last, so it only gets what none of the others took, and the
    # folder is what follows the last "to": the files may have one too ("the letters to grandma").
    ("move", re.compile(LEAD + r"(?:move |" + PUT + ")" + ALL + r"(?P<what>.+) to " + FOLDER + r"(?: folder)?[.!]?$", re.I)),
]
QUOTES = str.maketrans("“”„‟«»″‘’‚‛′", '"' * 7 + "'" * 5)          # the ones a phone types, as a keyboard has them
QUOTED = re.compile(r'"([^"]+)"(?=(?: folder)?[.!]?$)', re.I)       # a name in quotes, at the end
THANKS = re.compile(r"(?:(?:[,.!]| [-–])? (?:please|pls|thanks|thx|thank you(?: very much)?))+[.!]*$", re.I)
STOP = {"all", "the", "my", "of", "from", "files", "file", "documents", "document", "docs", "everything", "anything", "stuff",
        "things", "and", "for", "to", "that", "are", "is", "in", "on", "with", "any", "every", "each", "ones", "which", "those"}
YEAR = re.compile(r"\b(19[89]\d|20\d\d)\b")
# "from 2019 to 2021", "2019-2021", "between 2019 and 2021": 2020 is meant too. So it is with a day or a month in
# figures: "from 1/2019 to 3/2021", "from 2019-01-01 to 2021-03-31"
DAY, DAY_AFTER = r"(?:\d\d?[/.]){0,2}", r"(?:-\d\d?){0,2}"
SPAN = re.compile(YEAR.pattern + DAY_AFTER + r",?(?: and)?(?: up)? ?(?:to|till|until|through|-|–) ?" + DAY + YEAR.pattern
                  + r"|\bbetween " + DAY + YEAR.pattern + DAY_AFTER + " (?:and|&) " + DAY + YEAR.pattern, re.I)
# and so are the years after, or before: "since 2020", "before 2020", "no older than 2020", "from 2020 on"
LATER = ("since", "after", "newer than", "later than")
OPEN = re.compile(r"\b(not? )?(" + "|".join(LATER) + "|before|older than|earlier than|prior to|until|till|up to) " + YEAR.pattern, re.I)
ONWARDS = re.compile(r"(?:\bfrom )?" + YEAR.pattern + r" (?:onwards?|(?:up )?(?:to|till|until) (?:now|today|date|this year))\b"
                     r"|\bfrom " + YEAR.pattern + r" on(?=[,.?!]|$)", re.I)         # "in 2020 on the roof" is that year


def parse(text: str) -> dict[str, str] | None:
    """{"kind", "what", "target"} for a request to change files, or None for an ordinary question."""
    p = _asked(text)
    return {k: p[k] for k in ("kind", "what", "target")} if p else None


def _asked(text: str) -> dict[str, str] | None:
    """What parse() says, and "whole": a folder's name with the "the" or "my" that stands right before it ("My Documents"),
    or "" where that can only be a word of the sentence: before "folder", before a name in quotes, and for a tag."""
    said = " ".join(unicodedata.normalize("NFC", str(text or "")).split())      # é copied from a Mac is an e and an accent, which is no letter
    plain = said.translate(QUOTES)                      # as long as what was said, letter by letter
    if plain.endswith("?"):
        return None
    for t in (THANKS.sub("", plain), plain):            # as it was said when nothing fits without: a tag may be called "thanks"
        quoted = QUOTED.search(t)
        if quoted:                                      # that's the name, whatever is in it: "Taxes in 2024"
            t = t[:quoted.start()] + '"' + t[quoted.end():]
        for kind, rx in PATTERNS:
            m = rx.match(t)
            if not m:
                continue
            a, b = quoted.span(1) if quoted else m.span("target")
            what, target = said[m.start("what"):m.end("what")].strip(), said[a:b].strip()
            whole = said[m.start("the"):b].strip() if kind == "move" and m["the"] and not m["folder"] and not quoted else ""
            if not quoted and len(target) > 1 and target[0].translate(QUOTES) == target[-1].translate(QUOTES) == "'":
                target, whole = target[1:-1].strip(), ""        # in single quotes. One by itself belongs to the name: '90s music, Our Parents’
            if quoted and kind == "tag" and not re.fullmatch(r"[\w &'+-]{1,40}", target.translate(QUOTES)):
                continue                                # a tag is made of the same letters with quotes round it
            if what and target:
                return {"kind": kind, "what": what, "target": target, "whole": whole}
    return None


def years_in(text: str) -> tuple[set[int], str]:
    """The years a sentence means (none: it doesn't say), and the sentence without them. Also what a total in Ask
    goes by (addons/ai), so that "from 2019 to 2021" is the same three years there."""
    years: set[int] = set()
    text = ONWARDS.sub(lambda m: f"since {m[1] or m[2]}", " ".join(text.split()))
    for m in SPAN.finditer(text):
        first, last = sorted(int(y) for y in m.groups() if y)
        years.update(range(first, last + 1))
    text = SPAN.sub(" ", text)
    since: list[int] = []
    until: list[int] = []
    for m in OPEN.finditer(text):
        word = m[2].lower()
        turn = int(m[3]) + (word in ("after", "newer than", "later than", "until", "till", "up to"))         # the first year on its later side
        if (word in LATER) != bool(m[1]):               # "not before 2020" is since then
            since.append(turn)
        else:
            until.append(turn - 1)
    text = OPEN.sub(" ", text)
    if since and until and min(since) <= max(until):    # "after 2018 but before 2021": what lies between, not all there is
        years.update(range(min(since), max(until) + 1))
    else:
        for y in since:
            years.update(range(y, max(y, date.today().year) + 1))       # one still to come is a year too, not "any"
        for y in until:
            years.update(range(1900, y + 1))
    return years | {int(y) for y in YEAR.findall(text)}, YEAR.sub(" ", text)


def _folder(body: dict) -> str | None:
    """The folder a change is kept to ("Only in ..." on the Ask page), or None for the whole NAS."""
    said = str(body.get("folder") or "")
    folder = organize.picked(said)
    if not folder and said.strip().strip("/"):      # a question falls back to everything; a change mustn't reach further than was said
        raise HTTPException(400, f"“{said}” isn't a folder OneNAS can use")
    return folder


def _ids(said: Any) -> set[int]:
    """The files on a change's list, by their numbers."""
    try:
        if not isinstance(said, list):
            raise TypeError
        ids = {int(i) for i in said[:LIMIT]}
        if not all(0 < i < 2 ** 63 for i in ids):       # no file has one like that
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(400, "“ids” is a list of file numbers")
    return ids


def _match(c, what: str, kind: str, target: str, folder: str | None = None, ids: set[int] | None = None) -> list[dict[str, Any]]:
    """The files a phrase like "2024 Duke bills" or "everything from State Farm" means: all of them, or
    those in one folder (and below), or those among `ids`. More than LIMIT of them when there are more. Those that
    are as asked already (they have the tag, the category, or are in that folder) are left out here, before
    the limit: counted in, the first LIMIT would be found again each time, and "ask again for the rest"
    would never get past them."""
    years, rest = years_in(what)
    rest = re.sub(r"\b(from|by|sent by)\b", " ", rest, flags=re.I)
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9]{2,}", rest) if w.lower() not in STOP]
    if not words and not years:
        return []
    sc, sp = accounts.scope_sql()
    sql = "SELECT id, path, name, tags, category, locked FROM items WHERE path NOT LIKE '\\_to\\_delete/%%'" + sc + sensitive.sql()
    args: list[Any] = [*sp]
    if folder:
        sql += " AND path LIKE %s"
        args.append(accounts._esc(folder) + "/%")
    if ids is not None:
        sql += " AND id = ANY(%s)"
        args.append(list(ids))
    if words:
        sql += " AND (tsv @@ to_tsquery('english', %s) OR meta_tsv @@ to_tsquery('english', %s) OR lower(path) LIKE %s)"
        q = " & ".join(words)
        args += [q, q, "%" + "%".join(words) + "%"]
    if years:
        sql += " AND extract(year FROM coalesce(doc_date, mtime::date)) = ANY(%s)"
        args.append(sorted(years))
    # the same three tests as _preview's
    if kind == "move":
        sql += " AND path <> (%s::text || name)"
        args.append(target + "/")
    elif kind == "tag":
        sql += " AND NOT (coalesce(tags, '{}') @> ARRAY[%s]::text[])"
        args.append(target)
    else:
        sql += " AND category IS DISTINCT FROM %s"
        args.append(target)
    # An app's own catalog files are never touched, so they don't take up any of the limit either: on to the next ones
    rows: list[dict[str, Any]] = []
    after = ""
    while len(rows) <= LIMIT:
        some = c.execute(sql + " AND path > %s ORDER BY path LIMIT %s", (*args, after, LIMIT + 1)).fetchall()
        rows += [r for r in some if not config.in_library(r["path"])]
        if len(some) <= LIMIT:
            break
        after = some[-1]["path"]
    return rows


def _alike(name: str) -> str:
    """A name without what people write differently: its capitals, its kind of quotes, a full stop at the end, and é, which
    a Mac may have written as an e and an accent."""
    return " ".join(unicodedata.normalize("NFC", name).translate(QUOTES).split()).casefold().rstrip(".")


def _there(folder: str) -> str:
    """The folder by the name it has on the disk, where what was typed is only written differently (a phone makes it
    Mom’s papers, a computer Mom's papers). What isn't there yet stays as it was typed."""
    found = ""
    for part in folder.split("/"):
        try:
            names = [e.name for e in os.scandir(os.path.join(config.DATA_ROOT, found)) if e.is_dir()]
        except OSError:                                 # it isn't there itself
            names = []
        like = [n for n in names if _alike(n) == _alike(part)]
        found = posixpath.join(found, like[0] if len(like) == 1 and part not in names else part)
    return found


def _open_to_moves(c, folder: str) -> None:
    """Refuses, in Browse's words, a folder that a move in Browse doesn't go to either: the Trash (which empties
    itself), a locked folder, an app's own library, OneNAS's own folders, a place outside the NAS, or a folder that
    Browse never shows (docker, a NAS's own recycle bin). The next scan would drop the files from the index, for everybody."""
    from . import storage
    files._abs(folder)
    files._guard(c, folder + "/x")          # a file in it: of a library's own folder _guard says nothing
    parts, volumes = folder.split("/"), {d["name"] for d in storage.configured(c)}
    for n, name in enumerate(parts):
        at = "/".join(parts[:n + 1])
        files._not_ours(at)
        if scanner.excluded(name) or scanner.system_here("/".join(parts[:n]), name, volumes):
            raise HTTPException(400, f"OneNAS doesn't look inside a folder called “{name}”, so the files wouldn't be found there any more")
        full = os.path.join(config.DATA_ROOT, at)
        if os.path.isdir(full):
            continue
        if os.path.lexists(full):
            raise HTTPException(400, f"“{at}” is a file, and files can only go into a folder")
        files._name(name)                   # it would be made: by a name Browse makes too
        files._guard(c, at)


def _target(c, kind: str, target: str, whole: str = "") -> str:
    """The folder, tag or category a change is to. `whole`: the folder's name with the "the" or "my" before it."""
    if kind == "move":
        folder = organize.safe_rel(target.strip().strip("/"))
        if not folder:
            raise HTTPException(400, f"“{target}” isn't a folder OneNAS can use")
        # "To My Documents", "to The Beatles": the folder called so when there is one. "To my Taxes" is Taxes when there isn't.
        # A locked one is there for the owner only: to another account "the Vault" is Vault, though The Vault is there too
        named = organize.safe_rel(whole.strip().strip("/")) if whole else None
        top = _there(named).split("/")[0] if named else ""
        if named and os.path.isdir(os.path.join(config.DATA_ROOT, top)) and (accounts.is_owner() or not locked.is_locked(c, top)):
            folder = named
        folder = _there(folder)
        if not os.path.isdir(os.path.join(config.DATA_ROOT, folder.split("/")[0])):
            raise HTTPException(400, f"There's no folder called “{folder.split('/')[0]}” at the top of the NAS. Use a folder that's there, like Documents/{folder}.")
        if not accounts.in_scope(folder + "/x"):
            raise HTTPException(403, "Your account can't put files there")
        _open_to_moves(c, folder)
        return folder
    if kind == "category":
        for name in config.CATEGORIES:
            if _alike(name) == _alike(target):
                return name
        raise HTTPException(400, f"“{target}” isn't a category. The categories are: {', '.join(config.CATEGORIES)}")
    tag = re.sub(r"\s+", " ", target.lower()).strip()[:40]
    if not tag:
        raise HTTPException(400, "no tag")
    return tag


def _preview(kind: str, target: str, rows) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        if kind == "move":
            to = posixpath.join(target, r["name"])
            if to == r["path"]:
                continue
            out.append({"id": r["id"], "path": r["path"], "to": to})
        elif kind == "tag":
            if target in (r["tags"] or []):
                continue
            out.append({"id": r["id"], "path": r["path"], "to": target})
        elif r["category"] != target:
            out.append({"id": r["id"], "path": r["path"], "to": target})
    return out


GONE = "A file that was on the list isn't there any more"


def _left_alone(c, kind: str, target: str, ids: set[int]) -> list[str]:
    """What to say of the files on a change's list that aren't changed after all. Nothing of those that are as asked
    by now: the same change is asked for again when its answer got lost."""
    rows = c.execute("SELECT id, path, name, tags, category FROM items WHERE id = ANY(%s) AND path NOT LIKE '\\_to\\_delete/%%' ORDER BY path",
                     (accounts.seen(c, ids),)).fetchall()
    return [f"{x['path']}: changed since the list was made, so it was left as it is" for x in _preview(kind, target, rows)] + [GONE] * (len(ids) - len(rows))


def _files(n: int) -> str:
    return f"{n:,} file{'' if n == 1 else 's'}"


def _allowed() -> None:
    """Ask's options can turn off changing files by asking (prefs.py: ask.changes)."""
    from . import prefs
    with db.connect() as c:
        if prefs.effective(c)["ask.changes"] == "off":
            raise HTTPException(403, "Changing files by asking is off in Ask's options")


@router.post("/api/ask/plan")
def plan(body: dict = Body(...)):
    """What a request would change, without changing anything. {"action": null} if it isn't one
    (or changing files by asking is turned off: then it's answered as a question). "folder" keeps it
    to the files in one folder (left out or "": the whole NAS), and the action names it."""
    from . import prefs
    with db.connect() as c:
        if prefs.effective(c)["ask.changes"] == "off":
            return {"action": None}
    p = _asked(str(body.get("text") or "")[:500])
    if not p:
        return {"action": None}
    folder = _folder(body)
    with db.connect() as c:
        target = _target(c, p["kind"], p["target"], p["whole"])
        rows = _match(c, p["what"], p["kind"], target, folder)
    more = len(rows) > LIMIT
    changes = _preview(p["kind"], target, rows[:LIMIT])
    return {"action": {"kind": p["kind"], "what": p["what"], "target": target, "folder": folder, "count": len(changes), "too_many": more,
                       "ids": [x["id"] for x in changes], "items": changes[:SHOW]}}


@router.post("/api/ask/apply")
def apply(request: Request, body: dict = Body(...)):
    """{"text", "ids", "folder"}: do what the request says to the files shown in its preview
    (with the folder its plan was kept to, if it was). "errors" names the first 20 files that
    couldn't be changed, or aren't what they were when the list was made; "failed" counts them all."""
    _allowed()
    p = _asked(str(body.get("text") or "")[:500])
    if not p:
        raise HTTPException(400, "That isn't a request OneNAS can carry out")
    want = _ids(body.get("ids") or [])
    folder = _folder(body)
    with db.connect() as c:
        target = _target(c, p["kind"], p["target"], p["whole"])
        changes = _preview(p["kind"], target, _match(c, p["what"], p["kind"], target, folder, want))
        errors = _left_alone(c, p["kind"], target, want - {x["id"] for x in changes})
        done, before = 0, []
        batch = None
        if p["kind"] == "move":
            batch = "ask-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
            landed: dict[str, str] = {}         # where a Live Photo's photo went, its clip goes, without a look into both
            for x in changes:
                stem, end = posixpath.splitext(x["path"])
                try:
                    to = landed[stem] + end if stem in landed and livephoto.is_half(end) else livephoto.place(x["path"], x["to"])
                    final = organize.move(c, x["path"], to, item_id=x["id"], batch=batch)
                except (organize.MoveError, OSError) as e:
                    errors.append(f"{x['path']}: {e}")
                    continue
                if livephoto.is_half(end):
                    landed[stem] = posixpath.splitext(final)[0]
                before.append({"id": x["id"], "path": final})
                done += 1
        else:
            col = "tags" if p["kind"] == "tag" else "category"
            for x in changes:
                old = c.execute("SELECT tags, category, locked, updated_at FROM items WHERE id = %s", (x["id"],)).fetchone()
                if not old:
                    errors.append(GONE)
                    continue
                if p["kind"] == "tag":
                    c.execute("UPDATE items SET tags = array_append(coalesce(tags, '{}'), %s), locked = true, updated_at = now() WHERE id = %s",
                              (target, x["id"]))
                else:
                    c.execute("UPDATE items SET category = %s, locked = true, updated_at = now() WHERE id = %s", (target, x["id"]))
                before.append({"id": x["id"], "path": x["path"], col: old[col], "locked": old["locked"], "stamp": old["updated_at"].isoformat()})
                done += 1
        aid = None
        if done:
            aid = c.execute("INSERT INTO ask_actions (request, kind, target, items, batch) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                            (str(body.get("text"))[:500], p["kind"], target, Jsonb(before), batch)).fetchone()["id"]
    verb = {"move": f"Moved {_files(done)} into {target}", "tag": f"Tagged {_files(done)} “{target}”",
            "category": f"Set {_files(done)} to the category {target}"}[p["kind"]]
    if done:
        activity.log("move" if p["kind"] == "move" else "settings", f"Ask: {verb}", request)
    elif not errors:
        verb = "Nothing was left to do: the files are as you asked"
    return {"done": done, "errors": errors[:20], "failed": len(errors), "action_id": aid, "batch": batch, "message": verb}


def _pass_on(c, a: dict[str, Any], items: list[dict[str, Any]]) -> None:
    """Changes made by asking can be undone in any order. A later one that's still there kept what it
    found in each file: where that was the doing of this one (`a`, being undone), it's what this one
    found from now on, or undoing the later one would bring this one's category and mark back."""
    found = {x["id"]: x for x in items}
    cats = dict(found) if a["kind"] == "category" else {}
    for b in c.execute("SELECT id, kind, items FROM ask_actions WHERE id > %s AND kind <> 'move' AND undone_at IS NULL ORDER BY id", (a["id"],)).fetchall():
        theirs = [dict(y) for y in b["items"]]
        for y in theirs:
            x = cats.pop(y["id"], None) if b["kind"] == "category" else None      # only the next category change found this one's
            if x and y.get("category") == a["target"]:
                y["category"] = x.get("category")
            x = found.get(y["id"])
            if x and x.get("stamp") and y.get("stamp") and datetime.fromisoformat(y["stamp"]) <= a["created_at"]:      # nothing in between
                y.update(locked=x["locked"], stamp=x["stamp"])
        if theirs != b["items"]:
            c.execute("UPDATE ask_actions SET items = %s WHERE id = %s", (Jsonb(theirs), b["id"]))


@router.post("/api/ask/actions/{aid}/undo")
def undo(aid: int, request: Request):
    """Take a change made by asking back. {"undone": how many files went back, "skipped": [{"id",
    "reason"}]}: a moved file whose old place has been taken since (or that is gone) stays where it
    is, by its move's number in History. While any did, the change can be undone again for those.
    A tag or a category is only taken back where it's still what the change set: a file that was
    given another by hand since is left as it is, and isn't counted."""
    with db.connect() as c:
        a = c.execute("SELECT * FROM ask_actions WHERE id = %s AND undone_at IS NULL", (aid,)).fetchone()
        if not a:
            raise HTTPException(404, "Nothing to undo")
        n = mine = 0            # how many files went back, and how many of them now: somebody else may be undoing it too
        skipped: list[dict[str, Any]] = []
        # What of it is out of this account's sight stays as it is, and can be taken back by who may see it
        if a["kind"] == "move":
            from . import rename
            back = rename.undo_batch(a["batch"])       # only the moves not yet undone, so a second try does just the rest
            n, mine, skipped = back["done"], back["mine"], back["skipped"]
            left = bool(c.execute("SELECT 1 FROM moves WHERE batch = %s AND undone_at IS NULL LIMIT 1", (a["batch"],)).fetchone())
        else:
            # Only what the change did goes back: the one tag it added (the rest of the list may have been
            # changed by hand since), the category it replaced. The mark that keeps the AI from overwriting
            # a hand-edited file goes back to what it was only on a file nothing has touched since: the
            # change stamped each file, and was written down itself just after. The stamp goes back with
            # it, so that a change made before this one, undone next, finds its files as it left them.
            mark = ("locked = CASE WHEN updated_at <= %s THEN %s ELSE locked END, "
                    "updated_at = CASE WHEN updated_at <= %s THEN coalesce(%s::timestamptz, updated_at) ELSE updated_at END")
            items = a["items"] if isinstance(a["items"], list) else json.loads(a["items"])
            there = c.execute("SELECT id, path, sensitive FROM items WHERE id = ANY(%s)", ([x["id"] for x in items],)).fetchall()
            # In somebody's private folder, or a sensitive picture that the account is made to hide. Who hides those by an option
            # of their own, the owner too, takes back all of it: they can have them shown again, and are offered the Undo once
            kept = sensitive.made_to_hide(c)
            hidden = {r["id"] for r in there} - {r["id"] for r in accounts.visible(there) if not (kept and r["sensitive"])}
            left = bool(hidden)
            rest, items = [x for x in items if x["id"] in hidden], [x for x in items if x["id"] not in hidden]
            for x in items:
                was = (a["created_at"], bool(x.get("locked")), a["created_at"], x.get("stamp"))
                if a["kind"] == "tag":
                    cur = c.execute(f"UPDATE items SET tags = array_remove(tags, %s), {mark} WHERE id = %s AND tags @> ARRAY[%s]::text[]",
                                    (a["target"], *was, x["id"], a["target"]))
                else:
                    cur = c.execute(f"UPDATE items SET category = %s, {mark} WHERE id = %s AND category IS NOT DISTINCT FROM %s",
                                    (x.get("category"), *was, x["id"], a["target"]))
                n += cur.rowcount
            mine = n
            _pass_on(c, a, items)
            if left:                # what's still to be taken back, so that a second go leaves these alone
                c.execute("UPDATE ask_actions SET items = %s WHERE id = %s", (Jsonb(rest), aid))
        if not left:
            c.execute("UPDATE ask_actions SET undone_at = now() WHERE id = %s", (aid,))
    if mine:
        activity.log("move" if a["kind"] == "move" else "settings",
                     f"Undid an Ask change ({n:,} of {_files(n + len(skipped))})" if skipped else f"Undid an Ask change ({_files(n)})", request)
    return {"undone": n, "skipped": skipped}
