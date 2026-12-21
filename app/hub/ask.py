"""Ask questions of your files (retrieval + Ollama), and the deadlines list."""
import json
import re
from datetime import date

import requests
from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import StreamingResponse

from . import ai, config, db

router = APIRouter()

CHAT_SYSTEM = """You answer questions about the user's own files on their NAS.
Use ONLY the numbered sources below. Cite sources inline like [1] or [2][3].
If the sources don't contain the answer, say so plainly and suggest what to search for.
Be brief and specific: give dates, amounts, names and addresses exactly as written.
About the user: {about}"""

COLS = ("id, path, name, title, doc_type, correspondent, amount, doc_date, expires, "
        "summary, category")


def retrieve(c, q, k=6):
    """Hybrid keyword + semantic retrieval; returns rows with text."""
    # Questions are full sentences: match ANY meaningful word and let ranking favour files
    # that match more of them (an AND query would fail on words like "much" or "when").
    terms = list(dict.fromkeys(t.lower() for t in re.findall(r"[A-Za-z0-9]{3,}", q)))[:30]
    kw = []
    if terms:
        kw = c.execute(
            f"""SELECT {COLS} FROM items, to_tsquery('english', %s) query
                WHERE tsv @@ query OR meta_tsv @@ query
                ORDER BY ts_rank_cd(tsv, query) + 2 * ts_rank_cd(meta_tsv, query) DESC LIMIT 20""",
            (" | ".join(terms),)).fetchall()
    sem = []
    try:
        vec = str(ai.embed(q, kind="query"))
        sem = c.execute(f"SELECT {COLS} FROM items WHERE embedding IS NOT NULL "
                        "ORDER BY embedding <=> %s::vector LIMIT 20", (vec,)).fetchall()
    except ai.OllamaDown:
        raise
    scores, rows = {}, {}
    for lst in (kw, sem):
        for rank, r in enumerate(lst):
            scores[r["id"]] = scores.get(r["id"], 0) + 1 / (60 + rank)
            rows[r["id"]] = r
    top = sorted(rows.values(), key=lambda r: scores[r["id"]], reverse=True)[:k]
    for r in top:
        r["text"] = c.execute("SELECT text_content FROM items WHERE id=%s", (r["id"],)).fetchone()["text_content"] or ""
    return top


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


@router.post("/api/ask")
def ask(body: dict = Body(...)):
    msgs = [m for m in (body.get("messages") or []) if m.get("role") in ("user", "assistant")][-8:]
    if not msgs or msgs[-1]["role"] != "user" or not str(msgs[-1].get("content", "")).strip():
        raise HTTPException(400, "ask a question")
    q = str(msgs[-1]["content"])[:1000]
    # Use the conversation so follow-ups ("and the year before?") still retrieve well
    search_q = " ".join(str(m["content"]) for m in msgs if m["role"] == "user")[-600:]

    def gen():
        try:
            with db.connect() as c:
                config.refresh(c)
                src = retrieve(c, search_q)
        except ai.OllamaDown:
            yield json.dumps({"error": "The AI (Ollama) isn't reachable right now."}) + "\n"
            return
        yield json.dumps({"sources": [{"n": i + 1, "id": r["id"], "title": r["title"] or r["name"],
                                       "path": r["path"]} for i, r in enumerate(src)]},
                         default=str) + "\n"
        if not src:
            yield json.dumps({"t": "I couldn't find any indexed files about that yet."}) + "\n"
            return
        context = "\n\n".join(_fmt(i + 1, r, search_q) for i, r in enumerate(src))
        system = CHAT_SYSTEM.format(about=config.ABOUT or "not provided")
        history = [{"role": m["role"], "content": str(m["content"])[:2000]} for m in msgs[:-1]]
        payload = {"model": config.OLLAMA_MODEL, "stream": True, **ai._chat_opts(),
                   "options": {"temperature": 0.2, "num_ctx": 16384},
                   "messages": [{"role": "system", "content": system}, *history,
                                {"role": "user", "content": f"Sources:\n{context}\n\nQuestion: {q}"}]}
        try:
            with requests.post(f"{config.OLLAMA_URL}/api/chat", json=payload, stream=True, timeout=600) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    d = json.loads(line)
                    t = (d.get("message") or {}).get("content")
                    if t:
                        yield json.dumps({"t": t}) + "\n"
                    if d.get("done"):
                        break
        except requests.RequestException as e:
            yield json.dumps({"error": f"The AI stopped answering: {type(e).__name__}"}) + "\n"
        yield json.dumps({"done": True}) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@router.get("/api/deadlines")
def deadlines(days: int = Query(120, ge=0, le=3650), past: int = Query(60, ge=0, le=3650)):
    with db.connect() as c:
        rows = c.execute(
            """SELECT id, path, name, title, doc_type, correspondent, amount, doc_date, expires,
                      category, ext, kind
               FROM items WHERE expires IS NOT NULL
                 AND expires BETWEEN current_date - %s::int AND current_date + %s::int
               ORDER BY expires""", (past, days)).fetchall()
    today = date.today()
    for r in rows:
        r["days_left"] = (r["expires"] - today).days
    return rows
