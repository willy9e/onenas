"""Emergency binder: what someone would need if something happened to you.

Sections you fill in (who to call, where things are, accounts, money, insurance, medical, wishes),
each entry with an optional document. Accounts say which accounts exist and where their sign-in is
kept (a password manager, the safe); a password typed into an entry is refused, because the binder
is meant to be printed and shared.

It also pulls in, when those add-ons are there: each person and pet from Family & pets (birthdays,
the notes for their summary, and which IDs they have, with end dates but no numbers), and from Household
the inventory's total and its most valuable things. "Key documents" suggests wills, policies, deeds
and titles already on the NAS.

"Save to the NAS" writes the binder as Emergency binder/Emergency binder.html with copies of the
linked documents under Emergency binder/Documents, replacing the last copy, so the folder can be
shared with someone you trust with a share link (Browse → the folder → Share). Only the copies it
wrote itself are replaced: what somebody else put into that folder is left as it is. A page that
somebody has written something into is kept before the new one takes its place."""
import contextlib
import html
import json
import os
import re
import shutil
import stat
import tempfile
import threading
from datetime import date
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse

from onenas import activity, config, db, locked, organize, versions
from onenas.addon_kit import number, text

router = APIRouter()
FOLDER = "Emergency binder"
SECTIONS = [("contacts", "Who to call", "Family, a lawyer, an accountant, the insurance agent, the doctor, a neighbor with a key."),
            ("places", "Where things are", "The safe and its key, the spare house key, the car titles, the deed, the passports."),
            ("accounts", "Accounts", "Banks, retirement, email, phone, utilities: which ones exist and where the sign-in is kept. Never the password itself."),
            ("money", "Money and bills", "What gets paid automatically, from which account, and what to cancel."),
            ("insurance", "Insurance", "Each policy, the company and how to claim."),
            ("medical", "Medical", "Doctors, medicines, allergies, and where the health care directive is."),
            ("wishes", "Wishes", "The will and who has it, guardians for the children, care for the pets, the funeral."),
            ("other", "Anything else", "")]
LABEL = {k: lbl for k, lbl, _ in SECTIONS}
# "password: hunter2", "the password is hunter2", "PIN 4821" — but not "the password is in 1Password"
SECRET = re.compile(r"\b(password|passcode|passwd|pwd)\b\s*(:|=|\bis\b(?!\s+(in|on|kept|stored|saved|at|with|under|written|the same)\b))\s*\S"
                    r"|\bpin\b\s*(:|=|is)?\s*\d{4,}", re.I)
KEY_DOCS = r"\m(will|testament|trust|power of attorney|directive|deed|title|insurance|policy|beneficiar|life insurance|annuity|pension|401k|ira|mortgage|passport|birth certificate|marriage certificate|social security)"


def _has(c, table: str) -> bool:
    return bool(c.execute("SELECT to_regclass(%s) AS t", (table,)).fetchone()["t"])


def _clean(body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    if new or "section" in body:
        if body.get("section") not in LABEL:
            raise HTTPException(400, "unknown section")
        v["section"] = body["section"]
    if new or "title" in body:
        v["title"] = text(body.get("title"), 200)
        if not v["title"]:
            raise HTTPException(400, "A title, please")
    if "body" in body:
        v["body"] = text(body.get("body"), 6000)
    for k in ("title", "body"):
        if k in v and SECRET.search(v[k]):
            raise HTTPException(400, "That looks like a password. The binder is printed and shared, so say where it's kept instead "
                                     "(\"in 1Password, under Family\", \"on the card in the safe\").")
    if "item_id" in body:
        v["item_id"] = int(body["item_id"]) if body.get("item_id") else None
    if "sort" in body:
        v["sort"] = number(body.get("sort"), "order", -1000, 1000)
    return v


def gather(c) -> dict[str, Any]:
    rows = c.execute("""SELECT b.*, i.path, i.name AS file_name, i.title AS file_title FROM binder_entries b LEFT JOIN items i ON i.id = b.item_id
                        ORDER BY b.sort, b.id""").fetchall()
    sections = [{"key": k, "label": lbl, "hint": hint, "entries": [r for r in rows if r["section"] == k]} for k, lbl, hint in SECTIONS]
    family: list[dict[str, Any]] = []
    if _has(c, "family_people"):
        cols = {r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'family_people'")}
        kind = "p.kind" if "kind" in cols else "'person'"
        extra = ", p.species, p.vet" if "species" in cols else ", '' AS species, '' AS vet"
        for p in c.execute(f"SELECT p.id, p.name, p.birthday, p.notes, {kind} AS kind{extra} FROM family_people p ORDER BY {kind} = 'pet', p.birthday NULLS LAST"):
            ids = c.execute("""SELECT title, expires FROM family_records WHERE person_id = %s AND kind IN ('id', 'insurance')
                               ORDER BY title""", (p["id"],)).fetchall()
            family.append({**p, "ids": ids})
    home: dict[str, Any] | None = None
    if _has(c, "inventory"):
        t = c.execute("SELECT count(*) AS n, coalesce(sum(price), 0) AS total FROM inventory").fetchone()
        top = c.execute("SELECT name, price, room FROM inventory WHERE price IS NOT NULL ORDER BY price DESC LIMIT 8").fetchall()
        home = {"items": t["n"], "total": float(t["total"]), "top": [{**r, "price": float(r["price"])} for r in top]}
    linked = {r["item_id"] for r in rows if r["item_id"]}
    from onenas import accounts
    sc, sp = accounts.scope_sql()
    sugg = c.execute(f"""SELECT id, path, name, title, doc_type FROM items
                         WHERE (coalesce(title, '') || ' ' || name || ' ' || coalesce(doc_type, '')) ~* %s
                         AND path NOT LIKE '\\_to\\_delete/%%' AND path NOT LIKE %s{sc}
                         ORDER BY coalesce(doc_date, mtime::date) DESC NULLS LAST LIMIT 60""", (KEY_DOCS, FOLDER + "/%", *sp)).fetchall()
    return {"sections": sections, "family": family, "home": home, "suggested": [s for s in sugg if s["id"] not in linked][:30],
            "updated": max((r["updated_at"] for r in rows), default=None), "saved": _saved()}


def _saved() -> str | None:
    p = os.path.join(config.DATA_ROOT, FOLDER, f"{FOLDER}.html")
    try:
        return date.fromtimestamp(os.path.getmtime(p)).isoformat()
    except OSError:
        return None


@router.get("/api/binder")
def get_binder():
    with db.connect() as c:
        return gather(c)


@router.post("/api/binder")
def add(body: dict = Body(...)):
    v = _clean(body, True)
    with db.connect() as c:
        return c.execute(f"INSERT INTO binder_entries ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()


@router.put("/api/binder/{eid}")
def edit(eid: int, body: dict = Body(...)):
    v = _clean(body, False)
    with db.connect() as c:
        r = c.execute(f"UPDATE binder_entries SET {', '.join(f'{k} = %s' for k in v)}, updated_at = now() WHERE id = %s RETURNING *",
                      (*v.values(), eid)).fetchone() if v else None
    if not r:
        raise HTTPException(404, "No such entry")
    return r


@router.delete("/api/binder/{eid}")
def remove(eid: int):
    with db.connect() as c:
        c.execute("DELETE FROM binder_entries WHERE id = %s", (eid,))
    return {"ok": True}


def _safe(s: str) -> str:
    """A name for a copy: 120 characters of it at most, and no more than a disk takes. A long one is cut before its
    ending: by that a computer knows what opens the file."""
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(s)).strip(" .")
    whole, ext = os.path.splitext(s)
    if len(ext) > 12 or " " in ext:             # a point somewhere in the name, and no ending
        whole, ext = s, ""
    stem = whole
    while len(stem + ext) > 120 or len((stem + ext).encode("utf-8", "surrogatepass")) > 200:
        stem = stem[:-1]
    return (stem if stem == whole else stem.rstrip(" .")) + ext or "document"


def render(d: dict[str, Any], docs: dict[int, str] | None = None) -> str:
    """The binder as one page of HTML (docs: item id → its copy's path beside the page)."""
    e = html.escape
    out = [f"<!doctype html><meta charset=utf-8><title>{FOLDER}</title>",
           "<style>body{font:15px/1.45 system-ui,sans-serif;max-width:780px;margin:24px auto;padding:0 16px;color:#18181b}"
           "h1{margin-bottom:2px}h2{border-bottom:1px solid #ddd;padding-bottom:4px;margin-top:28px}.m{color:#666;font-size:13px}"
           ".e{margin:10px 0}.e b{display:block}.b{white-space:pre-wrap}table{border-collapse:collapse}td{padding:3px 10px 3px 0;vertical-align:top}"
           "@media print{a{color:inherit}}</style>",
           f"<h1>{FOLDER}</h1><div class=m>Made with OneNAS on {date.today():%B %-d, %Y}. Keep it somewhere safe; it says where important things are.</div>"]
    for s in d["sections"]:
        if not s["entries"]:
            continue
        out.append(f"<h2>{e(s['label'])}</h2>")
        for r in s["entries"]:
            doc = ""
            if r["item_id"]:
                name = r["file_title"] or r["file_name"] or "the document"
                doc = f"<div class=m>Document: <a href=\"{e(_link(docs[r['item_id']]))}\">{e(name)}</a></div>" if docs and r["item_id"] in docs \
                    else f"<div class=m>Document on the NAS: {e(r['path'] or name)}</div>"
            out.append(f"<div class=e><b>{e(r['title'])}</b><div class=b>{e(r['body'])}</div>{doc}</div>")
    if d["family"]:
        out.append("<h2>Family and pets</h2>")
        for p in d["family"]:
            bits = [x for x in (p.get("species"), p["birthday"] and f"born {p['birthday']:%B %-d, %Y}", p.get("vet") and f"vet: {p['vet']}") if x]
            out.append(f"<div class=e><b>{e(p['name'])}</b><div class=m>{e(' · '.join(bits))}</div>")
            if p["notes"]:
                out.append(f"<div class=b>{e(p['notes'])}</div>")
            if p["ids"]:
                out.append("<div class=m>Has: " + e(", ".join(i["title"] + (f" (ends {i['expires']})" if i["expires"] else "") for i in p["ids"])) + "</div>")
            out.append("</div>")
    if d["home"] and d["home"]["items"]:
        h = d["home"]
        out.append(f"<h2>What we own</h2><div class=m>{h['items']} things listed in OneNAS's home inventory, worth ${h['total']:,.0f} in all. "
                   "The full list, with receipts and photos, is in OneNAS → Household → Claim pack.</div><table>")
        out += [f"<tr><td>{e(r['name'])}</td><td>{e(r['room'] or '')}</td><td>${r['price']:,.0f}</td></tr>" for r in h["top"]]
        out.append("</table>")
    return "\n".join(out)


@router.get("/api/binder/print", response_class=HTMLResponse)
def printable():
    with db.connect() as c:
        return HTMLResponse(render(gather(c)))


# ---------------------------------------------------------------- the copies in Emergency binder/Documents
# Nothing in that folder is deleted. The binder keeps a list of the copies it wrote (the state "binder_copies": each
# one's name, the number of its document, and the copy's size and date), and only a file that is still as it was
# written is its own: to be replaced by a fresh copy, or sent to the Trash once its document is out of the binder.
def _same(a: str, b: str) -> bool:
    """Are these two plain files the same, byte for byte?"""
    try:
        if os.path.islink(a) or not os.path.isfile(a) or os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                block = fa.read(1024 * 1024)
                if block != fb.read(1024 * 1024):
                    return False
                if not block:
                    return True
    except OSError:
        return False


def _its_own(full: str, wrote: list[Any]) -> bool:
    """Is the file there still the copy the binder wrote, by its size and date? One that was changed since, or put
    in its place, is somebody's own."""
    try:
        st = os.lstat(full)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size == wrote[1] and abs(st.st_mtime - wrote[2]) < 2     # some drives keep dates to two seconds


def _wrote(c, copies: str, root: str, linked: dict[int, str | None]) -> dict[str, list[Any]]:
    """The copies the binder wrote into Documents: name → [its document's number, the copy's size, its date].
    linked: the documents that are in the binder now, and where they are."""
    raw = db.get_state(c, "binder_copies")
    if raw is not None:
        try:
            was = json.loads(raw)
        except ValueError:
            was = {}
        return {n: w for n, w in was.items() if isinstance(w, list) and len(w) == 3 and all(isinstance(x, (int, float)) for x in w)} if isinstance(was, dict) else {}
    # No list yet: what's there is from saves before one was kept, when every save emptied the folder first. Of that,
    # the binder's own for sure is a file named as it names its copies that is, byte for byte, a document of that name
    # on the NAS.
    out: dict[str, list[Any]] = {}
    heads = [_safe(label) + " - " for _, label, _ in SECTIONS]
    # And one that the page of the last save opens, when nobody has touched it since that page was written. Its document
    # has changed since, or has another name: it's a copy of none now (0), so for the Trash. Only while every document
    # of the binder can be found, though: it might be the last copy of one that can't.
    named: set[str] = set()
    then = 0.0
    if all(p and os.path.isfile(os.path.join(root, p)) for p in linked.values()):
        with contextlib.suppress(OSError, ValueError), open(os.path.join(os.path.dirname(copies), f"{FOLDER}.html"), encoding="utf-8") as f:
            links = [html.unescape(x) for x in re.findall(r'href="Documents/([^"]+)"', f.read())]
            # An earlier one wrote the names into the links as they are (_link)
            named, then = {*links, *(unquote(x) for x in links)}, os.fstat(f.fileno()).st_mtime
    with os.scandir(copies) as there:
        names = [e.name for e in there if e.is_file(follow_symlinks=False)]
    for n in names:
        rest = next((n[len(h):] for h in heads if n.startswith(h)), "")
        if not rest or rest != rest.encode("utf-8", "ignore").decode():        # a name the database can't be asked about
            continue
        full = os.path.join(copies, n)
        st = os.lstat(full)
        for it in c.execute("SELECT id, path FROM items WHERE name = %s AND size = %s ORDER BY id LIMIT 20", (rest, st.st_size)).fetchall():
            if _same(full, os.path.join(root, it["path"])):
                out[n] = [it["id"], st.st_size, st.st_mtime]
                break
        else:
            if n in named and max(st.st_mtime, st.st_ctime) <= then:
                out[n] = [0, st.st_size, st.st_mtime]
    return out


def _link(rel: str) -> str:
    """A path for a link in the page. "#" and "%" mean something else in one: a document with such a name was in the folder,
    and its link opened nothing."""
    return re.sub("[%#?]", lambda m: f"%{ord(m[0]):02X}", rel)


def _wrote_page(c) -> list[Any] | None:
    """The page as the last save wrote it, as _its_own takes it. None when that isn't noted."""
    try:
        was = json.loads(db.get_state(c, "binder_page") or "null")
    except ValueError:
        return None
    return was if isinstance(was, list) and len(was) == 3 and all(isinstance(x, (int, float)) for x in was) else None


def _copy(src: str, copies: str, name: str, item: int, mine: dict[str, list[Any]], used: set[str]) -> str:
    """Write a fresh copy of a document into Documents; the name it has there. It takes the place of the copy the
    binder wrote of this document last time, or of a file that is the same byte for byte. Any other file of that name
    is somebody's own and keeps it: the copy goes beside it with a number, as an upload does."""
    stem, ext = os.path.splitext(name)
    # Its copy may have a number, or other capitals: to some disks will.pdf and Will.pdf are one file, and it stays as it's spelled there
    named = re.compile(re.escape(stem) + r"( \(\d+\))?" + re.escape(ext), re.I)
    fd, tmp = tempfile.mkstemp(dir=copies, prefix=".onenas-binder-")
    os.close(fd)
    try:
        shutil.copy2(src, tmp)
        organize.match_owner(tmp, copies)
        for n in [*(n for n, w in mine.items() if w[0] == item and named.fullmatch(n)), name]:
            full, w = os.path.join(copies, n), mine.get(n)
            if n not in used and (w and w[0] == item and _its_own(full, w) or _same(full, src)):
                os.replace(tmp, full)
                break
        else:
            full = organize.place(tmp, os.path.join(copies, name))
    except BaseException:
        with contextlib.suppress(OSError):      # under its hidden name nobody would see it there, or clear it
            os.unlink(tmp)
        raise
    st = os.lstat(full)
    mine[os.path.basename(full)] = [item, st.st_size, st.st_mtime]
    return os.path.basename(full)


def _to_trash(c, rel: str) -> None:
    """Into the Trash, as a file deleted in Browse goes: it can be put back from there, and History has the move."""
    it = c.execute("SELECT id FROM items WHERE path = %s", (rel,)).fetchone()
    if it:
        organize.quarantine(c, it["id"])
    else:
        organize.trash(c, rel)


def _clear(c, root: str, mine: dict[str, list[Any]], names: list[str], stay: list[str]) -> int:
    """Copies that are no part of the binder any more leave the folder that gets shared, for the Trash. How many went.
    stay: the files that are part of it, which aren't to go under another spelling of their names either."""
    if locked.is_locked(c, f"{FOLDER}/Documents"):              # nothing is moved out of a locked folder
        return 0
    went = 0
    for n in names:
        rel = f"{FOLDER}/Documents/{n}"
        at = c.execute("SELECT path FROM items WHERE id = %s", (mine[n][0],)).fetchone()
        if _its_own(os.path.join(root, rel), mine[n]) and not any(organize._same_file(rel, p) for p in [*stay, *([at["path"]] if at else [])]):
            # Its document is listed but can't be found right now (the drive is unplugged): this may be all there is of
            # it. The next save looks again.
            if at and not os.path.isfile(os.path.join(root, at["path"])):
                continue
            try:
                _to_trash(c, rel)
            except (organize.MoveError, OSError):               # the next save tries again
                continue
            went += 1
        del mine[n]             # what didn't go was gone already, or is somebody's own by now
    return went


def _keep_page(c, rel: str) -> str:
    """The page isn't as the last save left it: somebody wrote something into it. It's kept before the new one takes its
    place, as an earlier version that its details list, or else in the Trash (one that no scan has seen yet has no
    details). What became of it, for the activity log."""
    it = c.execute("SELECT id, path, ext, hash, size, mtime FROM items WHERE path = %s", (rel,)).fetchone()
    with contextlib.suppress(OSError):
        if it and versions._keep_now(c, it):
            return "is kept as an earlier version of it"
    with contextlib.suppress(organize.MoveError, OSError):
        if not locked.is_locked(c, rel):        # nothing is moved out of a locked folder
            _to_trash(c, rel)
            return "went to the Trash"
    page = os.path.join(config.DATA_ROOT, rel)
    return f"is beside it, as {os.path.basename(organize.place(page, page))}"


# A second click on "Save to the NAS" is a second save. It waits: together they'd write each copy twice.
_one_save = threading.Lock()


@router.post("/api/binder/save")
def save(request: Request):
    """Write the binder into the Emergency binder folder, with copies of its documents."""
    with _one_save:
        return _save(request)


def _save(request: Request) -> dict[str, Any]:
    root = os.path.realpath(config.DATA_ROOT)
    top = os.path.join(root, FOLDER)
    with db.connect() as c:
        d = gather(c)
        docs: dict[int, str] = {}
        copies = os.path.join(top, "Documents")
        organize.make_dirs(copies)              # the folders, the copies and the page are whose the main folder is, not OneNAS's own user's
        linked = {r["item_id"]: r["path"] for s in d["sections"] for r in s["entries"] if r["item_id"]}
        mine = _wrote(c, copies, root, linked)
        used: set[str] = set()                  # the copies this save wrote, or keeps
        there = [p for p in linked.values() if p]
        gone = 0
        try:
            # Copies of what's out of the binder go first, also when the document is off the NAS too: the new will that
            # took the old one's place mostly has its name. (Not one that is, byte for byte, a document that's in it: the
            # same file, moved over the network share, has a new number. That copy is only written anew.)
            gone = _clear(c, root, mine, [n for n, w in mine.items() if w[0] not in linked
                                          and not any(_same(os.path.join(copies, n), os.path.join(root, p)) for p in there)], there)
            for s in d["sections"]:
                for r in s["entries"]:
                    if not r["item_id"] or r["item_id"] in docs:
                        continue
                    src = os.path.realpath(os.path.join(root, r["path"])) if r["path"] else ""
                    if src.startswith(root + os.sep) and os.path.isfile(src):
                        name = _copy(src, copies, f"{_safe(s['label'])} - {_safe(r['file_name'] or os.path.basename(src))}", r["item_id"], mine, used)
                    else:
                        # The document isn't there right now (its drive is unplugged, or it was moved or deleted since):
                        # the copy from last time stays, and is still the one the page opens
                        name = max((n for n, w in mine.items() if w[0] == r["item_id"] and n not in used and _its_own(os.path.join(copies, n), w)),
                                   key=lambda n: mine[n][2], default="")
                    if name:
                        used.add(name)
                        docs[r["item_id"]] = f"Documents/{name}"
            # and then the copies under a name their document had before
            gone += _clear(c, root, mine, [n for n in mine if n not in used], [*there, *(f"{FOLDER}/{p}" for p in docs.values())])
        finally:
            db.set_state(c, "binder_copies", json.dumps(mine))          # also when a copy couldn't be written: the ones before it were
        tmp, page = os.path.join(top, f".{FOLDER}.html.tmp"), os.path.join(top, f"{FOLDER}.html")
        wrote, kept = _wrote_page(c), ""
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(render(d, docs))
            organize.match_owner(tmp, page if os.path.exists(page) else top)        # it stays whose it was
            # The page as the last save wrote it is only replaced. (Which that was isn't known of one from before this was
            # noted. It's kept, once, and nothing said of it.)
            if os.path.lexists(page) and not (wrote and _its_own(page, wrote)):
                kept = _keep_page(c, f"{FOLDER}/{FOLDER}.html")
            os.replace(tmp, page)
        except BaseException:
            with contextlib.suppress(OSError):      # as with a copy: the folder gets shared, and nobody would see it there
                os.unlink(tmp)
            raise
        st = os.lstat(page)
        db.set_state(c, "binder_page", json.dumps([0, st.st_size, st.st_mtime]))
        db.set_state(c, "scan_requested", "1")
    activity.log("settings", f"Saved the emergency binder with {len(docs)} document{'s' if len(docs) != 1 else ''} into {FOLDER}/"
                 + (f". {gone} earlier cop{'y' if gone == 1 else 'ies'} went to the Trash" if gone else "")
                 + (f". Somebody had changed the page since the last save: that one {kept}" if kept and wrote else ""), request)
    return {"ok": True, "folder": FOLDER, "documents": len(docs), **({"changed_page": kept} if kept and wrote else {})}
