"""Ask questions of your files: the best matching documents, a total worked out here when the question
needs one, and the AI's answer from them."""
import json
import logging
import re
from datetime import date
from typing import Any

import requests
from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import StreamingResponse

from onenas import accounts, config, db, faces, organize, pictures, reading, sensitive, times
from onenas.routes.common import _live_pairs, _taken_sql
from onenas.routes.search import _reads_on

from . import ollama

log = logging.getLogger("onenas.ai")
router = APIRouter()

CHAT_SYSTEM = """You answer questions about the user's own files on their NAS.
Use ONLY the numbered sources below. Cite sources inline like [1] or [2][3].
If the sources don't contain the answer, say so plainly and suggest what to search for.
Be brief and specific: give dates, amounts, names and addresses exactly as written.
About the user: {about}"""

COLS = ("id, path, name, title, doc_type, correspondent, amount, doc_date, expires, "
        "summary, category")


def _in(folder):
    """SQL limiting to one folder (and below), and to what this account may see: like Search, without the pictures
    marked sensitive when it hides those (their names and summaries would be in the answer)."""
    sc, sp = accounts.scope_sql()
    sc += sensitive.sql()
    if not folder:
        return sc, sp
    return " AND path LIKE %s" + sc, [folder.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%", *sp]


def retrieve(c, q, k=6, folder=None):
    """Hybrid keyword + semantic retrieval; returns rows with text. folder: only inside it."""
    fw, fp = _in(folder)
    # Questions are full sentences: match ANY meaningful word and let ranking favour files
    # that match more of them (an AND query would fail on words like "much" or "when").
    terms = list(dict.fromkeys(t.lower() for t in re.findall(r"[A-Za-z0-9]{3,}", q)))[:30]
    kw = []
    if terms:
        kw = c.execute(
            f"""SELECT {COLS} FROM items, to_tsquery('english', %s) query
                WHERE (tsv @@ query OR meta_tsv @@ query){fw}
                ORDER BY ts_rank_cd(tsv, query) + 2 * ts_rank_cd(meta_tsv, query) DESC LIMIT 20""",
            (" | ".join(terms), *fp)).fetchall()
    sem = []
    try:
        vec = str(reading.embed(q, kind="query"))
        # As a search does: Postgres's index hands over the 40 nearest files of the whole NAS and stops, and the folder and
        # what this account may see are laid over those. So it's told to look further, and to read on from there
        with c.transaction():
            c.execute("SET LOCAL hnsw.ef_search = 400")
            _reads_on(c)
            sem = c.execute(f"SELECT {COLS} FROM items WHERE embedding IS NOT NULL{fw} "
                            "ORDER BY embedding <=> %s::vector LIMIT 20", (*fp, vec)).fetchall()
    except reading.AIDown:
        pass                          # by words alone, then
    except Exception as e:            # its computer refused: the model for this isn't downloaded there, or has no memory left
        log.warning("Ask looked for files by their words only, by meaning didn't work: %s", e)
    scores: dict[int, float] = {}
    rows: dict[int, Any] = {}
    for lst in (kw, sem):
        for rank, r in enumerate(lst):
            scores[r["id"]] = scores.get(r["id"], 0) + 1 / (60 + rank)
            rows[r["id"]] = r
    top = sorted(rows.values(), key=lambda r: scores[r["id"]], reverse=True)[:k]
    for r in top:
        r["text"] = c.execute("SELECT text_content FROM items WHERE id=%s", (r["id"],)).fetchone()["text_content"] or ""
    return top


# "How much did I spend on HVAC in 2026?" needs a sum over every matching document, which the
# model can't do from six excerpts. These questions get the total worked out here, from the
# amounts found on the documents, and the model is told to use it.
TOTAL_Q = re.compile(r"\b(how much|total|sum|spent|spend|paid|pay for|cost|costs|expenses?)\b", re.I)
STOP = set("""how much did does do i we my our me spend spent total sum paid pay for on in the a an of to at all
cost costs what was were is are been this last year years so far expense expenses money dollars amount altogether
overall since from between and or with get got have has had there their be by per each month months during over within""".split())


def totals(c, q, folder=None):
    """Total of the amounts on documents matching a "how much" question, or None: also when nothing is found and the
    question says a time that wasn't understood ("last summer"), which isn't the same as $0. Asked about one
    folder, the folder's own name ("Gastonia") isn't needed in the documents."""
    if not TOTAL_Q.search(q):
        return None
    q = " ".join(q.split())
    years, days, rest = times.read(c, q)
    if not days and re.search(r"\bso far\b", q, re.I):       # "so far this month" isn't the year
        years.add(date.today().year)
    year_list = sorted(years)
    words = [w for w in re.findall(r"[a-z0-9]{3,}", rest.lower()) if w not in STOP]
    if folder:
        fold = {w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", folder)}
        words = [w for w in words if w not in fold]
    words = list(dict.fromkeys(words))[:6]
    if not words and not folder:
        return None
    fw, fp = _in(folder)
    if words:
        sql = f"""SELECT {COLS}, mtime, coalesce(doc_date, mtime::date) AS d FROM items, to_tsquery('english', %s) query
                  WHERE amount IS NOT NULL AND (tsv @@ query OR meta_tsv @@ query){fw}"""
        params = [" & ".join(words), *fp]
    else:                                     # "how much did I spend?" about a folder: all of it
        sql = f"SELECT {COLS}, mtime, coalesce(doc_date, mtime::date) AS d FROM items WHERE amount IS NOT NULL{fw}"
        params = list(fp)
    if year_list or days:                     # of the years it names or of the days it means
        when, more = times.sql(year_list, days)
        sql += f" AND {when}"
        params += more
    try:
        rows = c.execute(sql + " ORDER BY d DESC NULLS LAST LIMIT 500", params).fetchall()
    except Exception:
        return None
    if days:                                  # the day it was where the NAS is, as times.sql has it
        for r in rows:
            r["d"] = r["doc_date"] or r["mtime"].astimezone().date()
        rows.sort(key=lambda r: r["d"], reverse=True)
    by_year: dict[Any, Any] = {}
    for r in rows:
        y = r["d"].year if r["d"] else None
        by_year[y] = by_year.get(y, 0.0) + float(r["amount"])
    if len(year_list) > 12:           # "before 2020": the ones there was something in, not a hundred of them
        year_list = [y for y in year_list if y in by_year] or year_list[-1:]
    if rows and days and days[0][0] == times.EVER and rows[-1]["d"] <= days[0][1]:           # "before last month": from the first there was, not from 1900
        days[0] = (rows[-1]["d"], days[0][1])
    spans = [[d.isoformat() for d in one] for one in days]
    if not rows and (times.unread(rest) or re.search(r"\btoday\b", q, re.I)):       # nor is what something costs "today" what came in on this day
        return None
    if not rows:
        return {"words": words, "years": year_list, "days": spans, "n": 0, "sum": 0.0, "by_year": {}, "rows": []}
    return {"words": words, "years": year_list, "days": spans, "n": len(rows), "sum": round(sum(float(r["amount"]) for r in rows), 2),
            "by_year": {str(k): round(v, 2) for k, v in sorted(by_year.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))},
            "rows": rows, "capped": len(rows) == 500}


# "Show me all photos with a dog in them" is about what's in the pictures, which the words OneNAS keeps
# about a file rarely say. These go to picture search and the people named in photos, not to the AI.
_NOUN = r"(?P<noun>photos?|pictures?|pics?|images?|snapshots?|videos?|clips?)"
_LEAD = (r"^(?:please\s+)?(?:(?:can|could|would) you\s+(?:please\s+)?)?"
         r"(?P<lead>show|find|get|give|pull up|bring up|list|see|search(?: for)?|look for|which|what|how many|are there|is there|"
         r"do (?:i|we) have|i(?:'d| would)? (?:want|like)(?: to see)?|where are)?\s*"
         r"(?:(?:me|us|my|our|all|of|the|any|some|every|a|an|to|see)\s+)*")
PHOTOS_OF = re.compile(_LEAD + _NOUN + r"\s+(?:(?:do i have|i have|i took|we took|i've taken|taken|are there|there are)\s+)?"
                       r"(?:with|of|have|has|show|(?:that|which)\s+(?:have|has|show|contain|include|are of|look like)|showing|containing|featuring|"
                       r"including|where there(?:'s| is| are))\s+(?P<what>.+)$", re.I)
OF_PHOTOS = re.compile(_LEAD + r"(?P<what>[^,.;?]{2,60}?)\s+" + _NOUN + r"$", re.I)
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_WHEN = re.compile(r"\b(?:taken\s+)?(?:in|from|during)\s+(?:(?P<month>" + "|".join(_MONTHS) + r")\b,?\s*)?(?P<year>(?:19|20)\d\d)?\b", re.I)
_NOT_SEEN = re.compile(r"\b(\d+|recent|latest|last|newest|oldest|new|old|duplicate|blurry|deleted|shared|favou?rite|other|more|these|those|it|them)\b", re.I)


def photo_question(q):
    """What a request for photos wants to see: {what, kind, year, month}. None when it isn't one."""
    q = re.sub(r"\s+", " ", q).strip().rstrip("?.! ")
    m = PHOTOS_OF.match(q)
    if not m:
        m = OF_PHOTOS.match(q)
        if not m or not m["lead"] or _NOT_SEEN.search(m["what"]):
            return None
    what, year, month = m["what"], None, None
    for w in _WHEN.finditer(what):
        if w["year"] or w["month"]:
            year = int(w["year"]) if w["year"] else None
            month = _MONTHS.index(w["month"].lower()) + 1 if w["month"] else None
            what = what[:w.start()] + what[w.end():]
            break
    what = re.sub(r"\s+(?:in|on|inside)\s+(?:them|it|the (?:photos?|pictures?|images?|videos?))$", "", what.strip(), flags=re.I).strip(" ,")
    if len(what) < 2:
        return None
    return {"what": what, "kind": "videos" if re.match("vid|clip", m["noun"], re.I) else "photos", "year": year, "month": month}


MOST_PHOTOS = 300


def _person(c, what):
    """The named person a photo question is about ("Sam", "my Sam"), by the names given on the People page."""
    name = re.sub(r"^(?:my|our)\s+", "", what.strip(), flags=re.I).lower()
    return [r["id"] for r in c.execute("SELECT id FROM people WHERE NOT hidden AND lower(trim(name)) = %s", (name,))]


def find_photos(c, ask, folder=None):
    """The photos asked for, and what to say about them."""
    what, kind = ask["what"], ask["kind"]
    where, args = "", []
    if folder:
        where, args = " AND i.path LIKE %s", [folder.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"]
    for part in ("year", "month"):
        if ask[part]:
            where += f" AND extract({part} FROM {_taken_sql('i.')}) = %s"
            args.append(ask[part])
    when = " ".join(str(x) for x in (_MONTHS[ask["month"] - 1].capitalize() if ask["month"] else "", ask["year"] or "") if x)
    there = (f" from {when}" if when else "") + (f" in {folder}" if folder else "")
    who = _person(c, what)
    if who:
        sc, sp = faces._seen()
        k = "video" if kind == "videos" else "image"
        rows = c.execute(f"""SELECT i.id, i.name, i.path, i.kind, i.sensitive FROM items i WHERE i.kind = '{k}'
                             AND i.id IN (SELECT item_id FROM faces WHERE person_id = ANY(%s) AND NOT rejected){where} {sc}
                             ORDER BY {_taken_sql("i.")} DESC NULLS LAST, i.id DESC LIMIT {MOST_PHOTOS}""", [who, *args, *sp]).fetchall()
        if rows:
            return rows, f"{_so_many(rows, kind)} of {what}{there}, newest first."
    if not config.PICTURE_SEARCH or not pictures.ready():
        own = "Turn it on at the top of the Photos page" if accounts.runs_it() else "The owner of this NAS can turn it on from the Photos page"
        return [], f"I can't look for things in {kind} yet: search by what's in the picture is off. {own}, then ask again."
    rows = pictures.search(c, what, MOST_PHOTOS, kind, where, args)
    left = pictures.state(c)["left"] or 0
    todo = f" OneNAS is still learning what's in your photos ({left:,} to go), so there may be more later." if left else ""
    if not rows:
        return [], f"No {kind}{there} look like “{what}”.{todo}"
    return rows, (f"{_so_many(rows, kind)}{there} that look{'s' if len(rows) == 1 else ''} like “{what}”, best matches first. "
                  f"They're picked by how they look, so a few may be wrong.{todo}")


def _so_many(rows, kind):
    n = len(rows)
    return f"{'The first ' if n == MOST_PHOTOS else ''}{n} {kind[:-1] if n == 1 else kind}"


def excerpt(text, q, size=1800):
    if len(text) <= size:
        return text
    terms = [t for t in re.findall(r"[a-z0-9]{4,}", q.lower())]
    low = text.lower()
    hits = [low.find(t) for t in terms if low.find(t) >= 0]
    start = max(0, min(hits) - size // 3) if hits else 0
    return ("…" if start else "") + text[start:start + size] + "…"


def _fmt(i, r, q):
    bits = [r["doc_type"], r["correspondent"] and f"from {r['correspondent']}",
            r["doc_date"] and f"dated {r['doc_date']}", r["amount"] is not None and f"amount {r['amount']}",
            r["expires"] and f"ends/due {r['expires']}"]
    head = f"[{i}] {r['title'] or r['name']} ({r['path']})"
    meta = ", ".join(b for b in bits if b)
    return (f"{head}\n{meta}\nSummary: {r['summary'] or ''}\n"
            f"Text:\n\"\"\"\n{excerpt(r['text'], q)}\n\"\"\"")


def _why(r) -> str:
    """What the AI said when it refused a question (": model 'x' not found"), or "." when it gave no words."""
    try:
        said = r.json()
    except ValueError:
        said = None
    words = str(said.get("error") or "").strip() if isinstance(said, dict) else ""
    return f": {words[:200]}" if words else "."


@router.post("/api/ask")
def ask(body: dict = Body(...)):
    sent = body.get("messages")
    msgs = [{"role": m["role"], "content": str(m.get("content") or "")} for m in (sent if isinstance(sent, list) else [])
            if isinstance(m, dict) and m.get("role") in ("user", "assistant")][-8:]
    if not msgs or msgs[-1]["role"] != "user" or not msgs[-1]["content"].strip():
        raise HTTPException(400, "ask a question")
    q = msgs[-1]["content"][:1000]
    folder = organize.picked(str(body.get("folder") or ""))
    # Use the conversation so follow-ups ("and the year before?") still retrieve well
    search_q = " ".join(m["content"] for m in msgs if m["role"] == "user")[-600:]
    owner = accounts.runs_it()         # who is told where to set the AI up (asked here: gen() runs after this has returned)

    wanted = photo_question(q)

    def gen():
        try:
            with db.connect() as c:
                config.refresh(c)
                if wanted:
                    pics, said = find_photos(c, wanted, folder)
                    if pics:
                        # a Live Photo is marked and plays its few seconds here too, as in Photos
                        yield json.dumps({"photos": [{k: r[k] for k in ("id", "name", "kind", "sensitive", "live_id") if k in r}
                                                     for r in _live_pairs(c, pics)]}) + "\n"
                    yield json.dumps({"t": said}) + "\n"
                    yield json.dumps({"done": True}) + "\n"
                    return
                src = retrieve(c, search_q, folder=folder)
                tot = totals(c, q, folder)
                # documents the total came from become sources too, so every number links to its file
                if tot and tot["rows"]:
                    have = {r["id"] for r in src}
                    extra = [r for r in tot["rows"] if r["id"] not in have][:max(0, 12 - len(src))]
                    for r in extra:
                        r["text"] = (c.execute("SELECT left(text_content, 4000) AS t FROM items WHERE id=%s", (r["id"],)).fetchone() or {}).get("t") or ""
                    src = src + extra
        except Exception as e:          # the database restarting, say. The reply has begun by now, so it's said in it or not at all
            log.warning("Ask couldn't look for files: %s", e)
            yield json.dumps({"error": "OneNAS couldn't search your files just now. Try again in a moment."}) + "\n"
            yield json.dumps({"done": True}) + "\n"
            return
        yield json.dumps({"sources": [{"n": i + 1, "id": r["id"], "title": r["title"] or r["name"],
                                       "path": r["path"], "amount": r.get("amount"), "date": r.get("doc_date")}
                                      for i, r in enumerate(src)]},
                         default=str) + "\n"
        if tot:
            num = {r["id"]: i + 1 for i, r in enumerate(src)}
            yield json.dumps({"totals": {k: tot[k] for k in ("words", "years", "days", "n", "sum", "by_year")} | {
                "capped": tot.get("capped", False),
                "items": [{"id": r["id"], "title": r["title"] or r["name"], "amount": r["amount"], "date": r["d"], "n": num.get(r["id"])}
                          for r in tot["rows"][:40]]}}, default=str) + "\n"
        if not (config.OLLAMA_URL or "").strip():       # no AI chosen yet: the files found (and a total) still show
            yield json.dumps({"error": "No AI is set up yet. " + ("Choose one on the AI page." if owner else "The owner of this NAS can choose one.")}) + "\n"
            yield json.dumps({"done": True}) + "\n"
            return
        if not src:
            yield json.dumps({"t": f"I couldn't find any indexed files about that{' in ' + folder if folder else ''} yet."}) + "\n"
            yield json.dumps({"done": True}) + "\n"
            return
        context = "\n\n".join(_fmt(i + 1, r, search_q) for i, r in enumerate(src))
        if tot:
            cites = {r["id"]: i + 1 for i, r in enumerate(src)}
            listed = "; ".join(f"[{cites[r['id']]}] ${float(r['amount']):,.2f}" for r in tot["rows"] if r["id"] in cites)
            when = " and ".join([f"in {', '.join(map(str, tot['years']))}"] * bool(tot["years"]) + [f"on {a}" if a == b else f"from {a} to {b}" for a, b in tot["days"]])
            context += (f"\n\nTotal OneNAS worked out (use these numbers, don't add them up yourself): "
                        f"{tot['n']} document{'s' if tot['n'] != 1 else ''} with an amount that mention "
                        f"{' and '.join(tot['words'])}{' ' + when if when else ''}: "
                        f"${tot['sum']:,.2f} in all{', by year ' + ', '.join(f'{y}: ${v:,.2f}' for y, v in tot['by_year'].items()) if len(tot['by_year']) > 1 else ''}."
                        f"{' (only the first 500 were counted)' if tot.get('capped') else ''} Some: {listed}. "
                        "If that set clearly includes documents that don't answer the question, say so.")
        system = CHAT_SYSTEM.format(about=config.ABOUT or "not provided")
        if body.get("length") == "detailed":         # Ask's options: detailed answers
            system += "\nGive a thorough answer: explain, list what each source says, and add useful details and dates."
        else:
            system += "\nKeep the answer short: a few sentences or a short list."
        history = [{"role": m["role"], "content": m["content"][:2000]} for m in msgs[:-1]]
        payload = {"model": config.OLLAMA_MODEL, "stream": True, **ollama._chat_opts(),
                   "options": {"temperature": 0.2, "num_ctx": 16384, "num_predict": 4000, **ollama._threads()},
                   "messages": [{"role": "system", "content": system}, *history,
                                {"role": "user", "content": f"Sources:\n{context}\n\nQuestion: {q}"}]}
        begun = False                                   # some of the answer has come
        try:
            # ten seconds to connect (a computer that's off is found out at once), ten minutes for the answer
            with requests.post(f"{config.OLLAMA_URL}/api/chat", json=payload, stream=True, timeout=(10, 600)) as r:
                if r.status_code >= 400:                # Ollama says why in words: which model isn't downloaded, the memory it lacks
                    yield json.dumps({"error": "The AI couldn't answer" + _why(r)}) + "\n"
                    yield json.dumps({"done": True}) + "\n"
                    return
                for line in r.iter_lines():
                    if not line:
                        continue
                    d = json.loads(line)
                    if not isinstance(d, dict) or not isinstance(d.get("message") or {}, dict):
                        raise ValueError("not a line of the AI's")
                    if d.get("error"):                  # how Ollama says it broke down once the reply has begun: out of memory, say
                        yield json.dumps({"error": ("The AI stopped in the middle of the answer: " if begun else "The AI couldn't answer: ")
                                          + str(d["error"]).strip()[:200]}) + "\n"
                        break
                    t = (d.get("message") or {}).get("content")
                    if t:
                        begun = True
                        yield json.dumps({"t": t}) + "\n"
                    if d.get("done"):
                        if not begun:
                            yield json.dumps({"error": "The AI gave no answer."}) + "\n"
                        elif d.get("done_reason") == "length":      # the most it may say, or all the room it has
                            yield json.dumps({"error": "The answer got too long and was cut off here."}) + "\n"
                        break
                else:                                   # no closing line: Ollama hangs up like that when a model only repeats itself
                    yield json.dumps({"error": "The AI stopped in the middle of the answer." if begun else "The AI gave no answer."}) + "\n"
        except (requests.exceptions.MissingSchema, requests.exceptions.InvalidSchema, requests.exceptions.InvalidURL):
            yield json.dumps({"error": "The AI's address isn't one OneNAS can use: it should look like http://192.168.1.20:11434. "
                              + ("Change it on the AI page." if owner else "The owner of this NAS can change it.")}) + "\n"
        except (requests.RequestException, ValueError):  # ValueError: a line that isn't the AI's. In words, not by the name its program has for what went wrong
            yield json.dumps({"error": "The AI stopped answering." if begun else "The AI isn't answering right now."}) + "\n"
        yield json.dumps({"done": True}) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")
