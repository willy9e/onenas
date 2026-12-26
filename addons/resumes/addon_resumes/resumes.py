"""Resumes: every resume, CV and cover letter on the NAS, grouped by whose it is, newest first.

Found by what the documents are (a document type, title or file name with resume, CV, curriculum
vitae or cover letter); whose it is comes from the title the AI gave it ("Resume - William Fuentes"),
else the file name. Corrections (whose, which kind, the current one, not a resume) are kept in
resume_marks. Nothing is moved.

Compare shows what changed between two versions, line by line, from the text OneNAS read. The job
posting check pulls the words and phrases that matter from a posting you paste (skills, tools,
certifications: repeated or capitalized terms, minus ordinary words) and shows which ones the resume
has. Applications track where you applied, with which resume and cover letter; follow-up and
interview dates show in Coming up.
"""
import difflib
import re
from collections import Counter
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from onenas import accounts, db, sensitive
from onenas.addon_kit import day, text

router = APIRouter()
FIND = r"\m(resume|résumé|curriculum vitae|cv|cover letter|coverletter)\M"
STATUSES = ("saved", "applied", "interview", "offer", "rejected", "withdrawn")
STOP = set("""a about above after again against all also am an and any are as at be because been before being below between both but by can
could did do does doing down during each few for from further had has have having he her here hers herself him himself his how i if in into
is it its itself just me more most my myself no nor not now of off on once only or other our ours ourselves out over own same she should so
some such than that the their theirs them themselves then there these they this those through to too under until up very was we were what
when where which while who whom why will with would you your yours yourself yourselves able across etc including include includes per via
job role position candidate candidates team teams work working company opportunity opportunities experience years year required requirements
preferred plus strong ability skills skill knowledge responsibilities responsible duties qualifications qualified apply applicants applicant
must may new using use used within well across help ensure including environment business support provide based level related equivalent
degree bachelor bachelors master masters minimum least excellent good great join us we're you'll you're our looking ideal including such""".split())


def _person_of(doc: dict) -> str:
    for src in (doc.get("title") or "", doc.get("summary") or "", doc.get("name") or ""):
        m = re.search(r"(?:resume|résumé|cv|curriculum vitae|cover letter)\s*(?:for|of|[-–:_])\s*([A-Z][a-zA-Z'.-]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-zA-Z'.-]+){1,2})", src, re.I)
        if m:
            return m.group(1).strip(" .")
        m = re.search(r"([A-Z][a-z]+(?:[ _-][A-Z][a-z]+){1,2})[ _-]+(?:resume|cv|cover)", src)
        if m:
            return m.group(1).replace("_", " ").replace("-", " ")
    return "Unknown"


def _kind_of(doc: dict) -> str:
    hay = " ".join(str(doc.get(k) or "") for k in ("doc_type", "title", "name"))
    return "cover" if re.search(r"cover\s*letter|coverletter", hay, re.I) else "resume"


def collect(c) -> dict[str, Any]:
    """The resumes and cover letters, by whose they are. Each says whether somebody marked it sensitive, so that its
    small picture can be blurred as Browse blurs it. For who chose not to be shown such files they aren't listed."""
    sc, sp = accounts.scope_sql()
    rows = c.execute(f"""SELECT i.id, i.path, i.name, i.title, i.summary, i.doc_type, i.ext, i.kind, coalesce(i.doc_date, i.mtime::date) AS dated, i.mtime,
                                coalesce(i.sensitive, false) AS sensitive,
                                m.person AS m_person, m.kind AS m_kind, coalesce(m.current, false) AS m_current, coalesce(m.hidden, false) AS m_hidden
                         FROM items i LEFT JOIN resume_marks m ON m.item_id = i.id
                         WHERE ((coalesce(i.doc_type, '') || ' ' || coalesce(i.title, '') || ' ' || i.name) ~* %s OR m.added)
                           AND i.kind IN ('pdf', 'document', 'other') AND i.path NOT LIKE '\\_to\\_delete/%%'{sc.replace('path', 'i.path')}{sensitive.sql('i.')}
                         ORDER BY dated DESC NULLS LAST, i.id DESC LIMIT 2000""", (FIND, *sp)).fetchall()
    people: dict[str, dict[str, Any]] = {}
    hidden = 0
    for r in rows:
        if r["m_hidden"]:
            hidden += 1
            continue
        person = r["m_person"] or _person_of(r)
        kind = r["m_kind"] or _kind_of(r)
        p = people.setdefault(person, {"name": person, "resumes": [], "covers": []})
        p["resumes" if kind == "resume" else "covers"].append({"item_id": r["id"], "title": r["title"] or r["name"], "name": r["name"], "path": r["path"],
                                                                "ext": r["ext"], "kind": r["kind"], "dated": r["dated"], "current": r["m_current"],
                                                                "sensitive": r["sensitive"]})
    for p in people.values():
        if p["resumes"] and not any(x["current"] for x in p["resumes"]):
            p["resumes"][0]["current"] = True                # the newest, unless you chose another
    order = sorted(people.values(), key=lambda p: (p["name"] == "Unknown", -len(p["resumes"]), p["name"]))
    return {"people": order, "hidden": hidden}


@router.get("/api/resumes")
def list_resumes():
    with db.connect() as c:
        return collect(c)


@router.put("/api/resumes/{item_id}")
def mark(item_id: int, body: dict = Body(...)):
    """{person, kind: resume|cover, current: true, hidden: true, added: true}"""
    with db.connect() as c:
        doc = c.execute("SELECT id, path FROM items WHERE id = %s", (item_id,)).fetchone()
        if not doc:
            raise HTTPException(404, "No such document")
        accounts.check_path(doc["path"])
        v: dict[str, Any] = {}
        if "person" in body:
            v["person"] = text(body.get("person"), 80) or None
        if "kind" in body:
            if body["kind"] not in ("resume", "cover"):
                raise HTTPException(400, "kind: resume or cover")
            v["kind"] = body["kind"]
        for k in ("current", "hidden", "added"):
            if k in body:
                v[k] = bool(body[k])
        if not v:
            raise HTTPException(400, "nothing to change")
        if v.get("current"):                 # one current resume per person
            person = v.get("person") or body.get("for_person")
            if person:
                c.execute("UPDATE resume_marks SET current = false WHERE person = %s", (person,))
            others = [x["item_id"] for p in collect(c)["people"] if p["name"] == person for x in p["resumes"]] if person else []
            for oid in others:
                c.execute("INSERT INTO resume_marks (item_id, current) VALUES (%s, false) ON CONFLICT (item_id) DO UPDATE SET current = false", (oid,))
            if person and "person" not in v:
                v["person"] = person
        cols = ", ".join(v)
        c.execute(f"INSERT INTO resume_marks (item_id, {cols}) VALUES (%s, {', '.join(['%s'] * len(v))}) "
                  f"ON CONFLICT (item_id) DO UPDATE SET {', '.join(f'{k} = EXCLUDED.{k}' for k in v)}", (item_id, *v.values()))
    return {"ok": True}


def _text(c, item_id: int) -> tuple[str, dict]:
    r = c.execute("SELECT id, path, name, title, text_content FROM items WHERE id = %s", (item_id,)).fetchone()
    if not r:
        raise HTTPException(404, "No such document")
    accounts.check_path(r["path"])
    return r["text_content"] or "", r


def _lines(t: str) -> list[str]:
    return [re.sub(r"\s+", " ", x).strip() for x in t.splitlines() if x.strip()]


@router.get("/api/resumes/compare")
def compare(a: int, b: int):
    """What changed from version a to version b, line by line."""
    with db.connect() as c:
        ta, ra = _text(c, a)
        tb, rb = _text(c, b)
    if not ta or not tb:
        raise HTTPException(409, "OneNAS hasn't read the text of one of them yet")
    out: list[dict[str, str]] = []
    for op in difflib.ndiff(_lines(ta), _lines(tb)):
        tag, line = op[:2], op[2:]
        if tag == "? ":
            continue
        out.append({"op": {"- ": "removed", "+ ": "added", "  ": "same"}[tag], "text": line})
    added = sum(1 for x in out if x["op"] == "added")
    removed = sum(1 for x in out if x["op"] == "removed")
    return {"a": {"id": ra["id"], "title": ra["title"] or ra["name"]}, "b": {"id": rb["id"], "title": rb["title"] or rb["name"]},
            "lines": out[:3000], "added": added, "removed": removed}


def keywords(posting: str, limit: int = 40) -> list[str]:
    """The terms in a job posting that matter: phrases and words that repeat or are capitalized
    (skills, tools, certifications), without ordinary words."""
    t = posting.replace("’", "'")
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#./-]*[A-Za-z0-9+#]|[A-Za-z]", t)
    low = [w.lower().strip(".") for w in words]
    count: Counter[str] = Counter()
    caps: set[str] = set()
    for w, lw in zip(words, low):
        if lw in STOP or len(lw) < 2 or lw.isdigit():
            continue
        count[lw] += 1
        if w[0].isupper() or any(ch in w for ch in "+#./") or w.isupper():
            caps.add(lw)
    for i in range(len(low) - 1):                       # two-word phrases: "project management", "power bi"
        a, b = low[i], low[i + 1]
        if a in STOP or b in STOP or len(a) < 2 or len(b) < 2:
            continue
        count[f"{a} {b}"] += 2
    picked: list[str] = []
    for term, n in count.most_common(400):
        single = " " not in term
        if single and n < 2 and term not in caps:
            continue
        if not single and n < 4:
            continue
        if any(term != p and term in p.split() for p in picked if " " in p) and single and count[term] <= 2:
            continue
        picked.append(term)
        if len(picked) >= limit:
            break
    return picked


@router.post("/api/resumes/check")
def check(body: dict = Body(...)):
    """{item_id, posting}: which of the posting's keywords the resume has."""
    posting = str(body.get("posting") or "")[:30000]
    if len(posting.split()) < 20:
        raise HTTPException(400, "Paste the whole job posting (at least a few sentences)")
    with db.connect() as c:
        t, r = _text(c, int(body.get("item_id") or 0))
    if not t:
        raise HTTPException(409, "OneNAS hasn't read this resume's text yet")
    hay = " " + re.sub(r"[^a-z0-9+#./ ]+", " ", t.lower()) + " "
    terms = keywords(posting)
    found = [k for k in terms if f" {k} " in hay or (len(k) > 4 and k in hay)]
    missing = [k for k in terms if k not in found]
    return {"title": r["title"] or r["name"], "found": found, "missing": missing, "score": round(100 * len(found) / len(terms)) if terms else 0}


# ---------------------------------------------------------------- applications
def _app(body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    if new or "company" in body:
        v["company"] = text(body.get("company"), 120)
        if not v["company"]:
            raise HTTPException(400, "Which company?")
    for k, n in (("role", 160), ("link", 500), ("person", 80), ("contact", 300), ("notes", 4000)):
        if k in body:
            v[k] = text(body.get(k), n)
    if "link" in v and v["link"] and not re.match(r"^https?://", v["link"]):
        v["link"] = "https://" + v["link"]
    if "status" in body:
        if body["status"] not in STATUSES:
            raise HTTPException(400, "unknown status")
        v["status"] = body["status"]
    for k in ("applied_on", "interview_on", "follow_up"):
        if k in body:
            v[k] = day(body.get(k), k.replace("_", " "))
    for k in ("resume_id", "cover_id"):
        if k in body:
            v[k] = int(body[k]) if body.get(k) else None
    return v


@router.get("/api/job-apps")
def apps():
    with db.connect() as c:
        rows = c.execute("""SELECT a.*, r.name AS resume_name, cv.name AS cover_name FROM job_apps a
                            LEFT JOIN items r ON r.id = a.resume_id LEFT JOIN items cv ON cv.id = a.cover_id
                            ORDER BY a.status IN ('rejected', 'withdrawn'), coalesce(a.applied_on, a.created_at::date) DESC, a.id DESC""").fetchall()
    counts = Counter(r["status"] for r in rows)
    return {"apps": rows, "counts": {s: counts.get(s, 0) for s in STATUSES}, "statuses": list(STATUSES)}


@router.post("/api/job-apps")
def add_app(body: dict = Body(...)):
    v = _app(body, True)
    v.setdefault("applied_on", date.today() if v.get("status", "applied") != "saved" else None)
    with db.connect() as c:
        return c.execute(f"INSERT INTO job_apps ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()


@router.put("/api/job-apps/{aid}")
def edit_app(aid: int, body: dict = Body(...)):
    v = _app(body, False)
    if not v:
        raise HTTPException(400, "nothing to change")
    with db.connect() as c:
        # The form offered the resumes of the list, and sent "none" for one that isn't there. One the list leaves out as
        # sensitive, for who hides such files, stays on the application: each Save took it off, and said nothing. The form of
        # today offers the one that's set too, and says so ("offered"): its "none" was picked. A page that has been open since
        # before an update doesn't.
        had = c.execute("SELECT resume_id, cover_id FROM job_apps WHERE id = %s", (aid,)).fetchone() if sensitive.hiding() and not body.get("offered") else None
        for k in ("resume_id", "cover_id"):
            if had and had[k] and k in v and v[k] is None and c.execute("SELECT 1 FROM items WHERE id = %s AND sensitive", (had[k],)).fetchone():
                del v[k]
        if not v:
            raise HTTPException(400, "nothing to change")
        r = c.execute(f"UPDATE job_apps SET {', '.join(f'{k} = %s' for k in v)}, updated_at = now() WHERE id = %s RETURNING *", (*v.values(), aid)).fetchone()
    if not r:
        raise HTTPException(404, "No such application")
    return r


@router.delete("/api/job-apps/{aid}")
def delete_app(aid: int):
    with db.connect() as c:
        c.execute("DELETE FROM job_apps WHERE id = %s", (aid,))
    return {"ok": True}


def coming_up(conn, days, past):
    """Follow-ups and interviews for applications still open."""
    out = []
    for r in conn.execute("""SELECT * FROM job_apps WHERE status IN ('saved', 'applied', 'interview')
                             AND (follow_up BETWEEN current_date - %s::int AND current_date + %s::int
                                  OR interview_on BETWEEN current_date - %s::int AND current_date + %s::int)""", (past, days, past, days)):
        who = f"{r['role']} at {r['company']}" if r["role"] else r["company"]
        if r["interview_on"] and (r["interview_on"] - date.today()).days >= -past:
            out.append({"id": None, "title": f"Interview: {who}", "name": who, "expires": r["interview_on"], "source": "resumes", "what": "interview",
                        "label": "Interview", "warn_days": 3, "path": "", "link": "#/resumes?tab=apps", "icon": "briefcase"})
        if r["follow_up"] and (r["follow_up"] - date.today()).days >= -past:
            out.append({"id": None, "title": f"Follow up: {who}", "name": who, "expires": r["follow_up"], "source": "resumes", "what": "follow_up",
                        "label": "Follow up", "warn_days": 2, "path": "", "link": "#/resumes?tab=apps", "icon": "briefcase"})
    return out
