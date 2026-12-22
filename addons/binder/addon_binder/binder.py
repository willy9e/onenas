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
shared with someone you trust with a share link (Browse → the folder → Share)."""
import html
import os
import re
import shutil
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse

from onenas import activity, config, db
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
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(s)).strip(" .")[:120] or "document"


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
                doc = f"<div class=m>Document: <a href=\"{e(docs[r['item_id']])}\">{e(name)}</a></div>" if docs and r["item_id"] in docs \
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


@router.post("/api/binder/save")
def save(request: Request):
    """Write the binder into the Emergency binder folder, with copies of its documents."""
    root = os.path.realpath(config.DATA_ROOT)
    top = os.path.join(root, FOLDER)
    with db.connect() as c:
        d = gather(c)
        docs: dict[int, str] = {}
        copies = os.path.join(top, "Documents")
        if os.path.isdir(copies):
            shutil.rmtree(copies)
        os.makedirs(copies, exist_ok=True)
        for s in d["sections"]:
            for r in s["entries"]:
                if not r["item_id"] or not r["path"] or r["item_id"] in docs:
                    continue
                src = os.path.realpath(os.path.join(root, r["path"]))
                if not src.startswith(root + os.sep) or not os.path.isfile(src):
                    continue
                name = f"{_safe(s['label'])} - {_safe(r['file_name'] or os.path.basename(src))}"
                shutil.copy2(src, os.path.join(copies, name))
                docs[r["item_id"]] = f"Documents/{name}"
        tmp = os.path.join(top, f".{FOLDER}.html.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(render(d, docs))
        os.replace(tmp, os.path.join(top, f"{FOLDER}.html"))
        db.set_state(c, "scan_requested", "1")
    activity.log("settings", f"Saved the emergency binder with {len(docs)} documents into {FOLDER}/", request)
    return {"ok": True, "folder": FOLDER, "documents": len(docs)}
