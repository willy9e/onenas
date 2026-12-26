"""The AI page: run one on this NAS (local.py), or use Ollama on another computer; its models, tested and downloaded."""
import json
import logging
import threading
import time
from typing import Any

import requests
from fastapi import APIRouter, Body, HTTPException

from onenas import accounts, config, db, meaning, setup, targets

from . import local
from .ollama import within

log = logging.getLogger("onenas.ai")
router = APIRouter()
FIELDS = ("ollama_url", "ollama_model", "embed_model", "vision_model", "vision_mode", "filing_model", "ai_parallel")


def _owner() -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")


def _value(key: str, v: Any) -> Any:
    """A field as it's saved, or a no in the words Settings has for it."""
    try:
        return config.SETTINGS[key][1](v)
    except (TypeError, ValueError):
        raise HTTPException(400, f"bad value for {key}")


@router.get("/api/ai")
def state():
    _owner()
    with db.connect() as c:
        from onenas import reading
        w, args = reading.waiting_sql()
        n = c.execute(f"SELECT count(*) FILTER (WHERE read_by = 'ai') AS ai, count(*) FILTER (WHERE {w}) AS waiting FROM items", args).fetchone()
        return {"values": {k: config.current(k) for k in FIELDS}, "local": local.look(c), "answering": db.get_state(c, "ai_ok") != "0", "meaning": meaning.ready() and config.MEANING_SEARCH, "read": n["ai"], "waiting": n["waiting"]}


@router.put("/api/ai")
def save(body: dict = Body(...)):
    """Use Ollama on another computer (or none: an empty address)."""
    _owner()
    # Every field is checked before any is saved, as in Settings: when one couldn't be used, the ones before it
    # were saved already, and the AI on this NAS was turned off.
    v = {k: _value(k, body[k]) for k in FIELDS if k in body}
    if v.get("ollama_url"):
        try:
            targets.check(v["ollama_url"])
        except targets.BadTarget as e:
            raise HTTPException(400, str(e))
    with db.connect() as c:
        if "ollama_url" in v and v["ollama_url"] != local.URL:
            local.turn_off(c)
        with c.transaction():
            for k, x in v.items():
                setup._save(c, k, x)
        setup._reload(c)
    return state()


@router.post("/api/ai/local")
def on_this_nas(body: dict = Body(...)):
    _owner()
    with db.connect() as c:
        (local.turn_on if body.get("on") else local.turn_off)(c)
    return state()


NOT_OLLAMA = "It may be another program's address, or another port: Ollama's is 11434 unless it was changed."


def installed(r: requests.Response) -> list[str] | None:
    """The models named in an answer to /api/tags, or None when it isn't Ollama's: a router's page, or what another program
    says there, is no AI with nothing installed. Ollama's is the list of its models, each with its name: with none yet an
    empty list, and null is taken for the same."""
    try:
        said = r.json() if r.ok else None
    except ValueError:
        said = None
    listed = said["models"] if isinstance(said, dict) and "models" in said else ""
    if listed is None:
        listed = []
    if not isinstance(listed, list) or not all(isinstance(m, dict) and isinstance(m.get("name"), str) for m in listed):
        return None
    return sorted(m["name"] for m in listed)


@router.post("/api/ai/test")
def test(body: dict = Body(...)):
    _owner()
    url = config._url(body.get("url"))
    try:
        targets.check(url)
        r = requests.get(f"{url}/api/tags", timeout=6, allow_redirects=False, hooks=within(20))
    except targets.BadTarget as e:
        return {"ok": False, "message": str(e)}
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "message": f"Couldn't reach {url or 'that address'}: {type(e).__name__}. Is that computer awake, and is Ollama set to listen on the network?"}
    models = installed(r)
    if models is None:
        return {"ok": False, "message": f"Something answers at {url}, but not as Ollama does. {NOT_OLLAMA}"}
    return {"ok": True, "models": models, "message": f"Connected: {len(models)} model{'' if len(models) == 1 else 's'} installed"}


@router.post("/api/ai/speed")
def speed(body: dict = Body(...)):
    """How many files a minute a model manages on that computer, asked one or several at a time. It reads
    a few documents that are already read, again, and saves nothing: a way to try a smaller model for
    filing, or more at once, before settling on it."""
    _owner()
    import time
    from concurrent.futures import ThreadPoolExecutor

    import requests

    from . import ollama
    model = str(body.get("model") or "").strip() or ollama.filing_model()
    many = _value("ai_parallel", body.get("parallel"))
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT id, path, name, ext, kind, size, text_content, meta, locked, category, tags, ocr_source, vision_requested, read_by FROM items
               WHERE kind = ANY(%s) AND octet_length(coalesce(text_content, '')) >= 400 ORDER BY mtime DESC NULLS LAST LIMIT 4""",
            (["pdf", "document", "spreadsheet", "presentation", "email"],))]
    if len(rows) < 2:
        raise HTTPException(400, "There aren't enough documents with text in them yet to measure with.")

    def ask(item) -> bool:
        try:
            ollama.classify(item, [], model)
            return True
        except ollama.OllamaDown:
            raise
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                raise
            return False
        except Exception:
            return False
    try:
        ask(rows[0])                       # once before the clock starts: a model that has to load isn't its speed
        at = time.time()
        with ThreadPoolExecutor(many) as pool:
            got = list(pool.map(ask, rows))
    except ollama.OllamaDown as e:
        raise HTTPException(502, f"The AI isn't answering: {e}"[:300])
    except requests.HTTPError:
        raise HTTPException(400, f"{model} isn't downloaded on that computer.")
    secs = max(0.01, time.time() - at)
    ok = sum(got)
    return {"model": model, "parallel": many, "files": ok, "failed": len(got) - ok, "seconds": round(secs, 1), "per_minute": round(ok / secs * 60, 1)}


@router.post("/api/ai/check")
def check_now():
    """Is the AI there right now? If it is, the worker is told to pick reading up at once."""
    _owner()
    from onenas import tasks

    from . import ollama
    there = ollama.there()
    ok = bool(there) and ollama.answers(45)    # a question, as reading asks: "it's answering" was said of one that only opened the door
    with db.connect() as c:
        if ok and db.get_state(c, "ai_ok") == "0":
            db.set_state(c, "ai_check", "1")
    if ok:
        tasks.wake()
    return {"ok": ok, "message": "It's answering. Reading picks up in a moment." if ok else
            "That computer is there, but the AI on it didn't answer a question. It may be busy with a file, or loading its model: try again in a few minutes." if there else
            f"Something answers at {config.OLLAMA_URL}, but not as Ollama does. {NOT_OLLAMA}" if there is False else
            f"Still no answer from {config.OLLAMA_URL or 'the AI'}. Is that computer awake, and is Ollama running?"}


# ---------------------------------------------------------------- model downloads (Ollama /api/pull)
PULLS: dict[str, dict[str, Any]] = {}


def _pull(url, model):
    st = PULLS[model] = {"status": "starting", "pct": 0, "error": None, "done": False}
    try:
        with requests.post(f"{url}/api/pull", json={"model": model, "stream": True}, stream=True, timeout=3600) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise RuntimeError(d["error"])
                st["status"] = d.get("status", st["status"])
                if d.get("total"):
                    st["pct"] = int(100 * (d.get("completed") or 0) / d["total"])
        st.update(status="ready", pct=100, done=True)
    except Exception as e:
        st.update(error=str(e), done=True)


@router.post("/api/ai/pull")
def pull(body: dict = Body(...)):
    model = str(body.get("model") or "").strip()
    url = config._url(body.get("url") or config.OLLAMA_URL)
    if not model:
        raise HTTPException(400, "model required")
    try:
        targets.check(url)
    except targets.BadTarget as e:
        raise HTTPException(400, str(e))
    if model in PULLS and not PULLS[model]["done"]:
        return PULLS[model]
    threading.Thread(target=_pull, args=(url, model), daemon=True).start()
    time.sleep(0.2)
    return PULLS.get(model, {"status": "starting", "pct": 0})


@router.get("/api/ai/pull")
def pull_status():
    return PULLS


@router.post("/api/ai/test-embed")
def test_embed(body: dict = Body(...)):
    """Embedding models must produce EMBED_DIM numbers to fit the index."""
    url = config._url(body.get("url") or config.OLLAMA_URL)
    model = body.get("model") or config.EMBED_MODEL
    try:
        targets.check(url)
    except targets.BadTarget as e:
        return {"ok": False, "message": str(e)}
    try:
        r = requests.post(f"{url}/api/embed", json={"model": model, "input": "test"}, timeout=60, hooks=within(60))
        r.raise_for_status()
        dim = len(r.json()["embeddings"][0])
    except Exception as e:
        log.info("embedding test failed: %s", e)
        return {"ok": False, "message": f"Embedding test failed ({type(e).__name__}). Is the model installed on Ollama?"}
    if dim != config.EMBED_DIM:
        return {"ok": False, "message": f"{model} makes {dim}-number vectors; the index needs {config.EMBED_DIM}. "
                                        "Use nomic-embed-text."}
    return {"ok": True, "message": f"{model} works"}
