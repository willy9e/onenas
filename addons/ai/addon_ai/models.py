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

log = logging.getLogger("onenas.ai")
router = APIRouter()
FIELDS = ("ollama_url", "ollama_model", "embed_model", "vision_model", "vision_mode")


def _owner() -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")


@router.get("/api/ai")
def state():
    _owner()
    with db.connect() as c:
        n = c.execute("""SELECT count(*) FILTER (WHERE read_by = 'ai') AS ai, count(*) FILTER (WHERE status = 'extracted' OR (read_by = 'rules' AND status = 'done'
                         AND kind IN ('pdf', 'document', 'spreadsheet', 'presentation', 'image', 'email'))) AS waiting FROM items""").fetchone()
        return {"values": {k: config.current(k) for k in FIELDS}, "local": local.look(c), "answering": db.get_state(c, "ai_ok") != "0", "meaning": meaning.ready() and config.MEANING_SEARCH, "read": n["ai"], "waiting": n["waiting"]}


@router.put("/api/ai")
def save(body: dict = Body(...)):
    """Use Ollama on another computer (or none: an empty address)."""
    _owner()
    v = {k: body[k] for k in FIELDS if k in body}
    if v.get("ollama_url"):
        try:
            targets.check(config._url(v["ollama_url"]))
        except targets.BadTarget as e:
            raise HTTPException(400, str(e))
    with db.connect() as c:
        if "ollama_url" in v and config._url(v["ollama_url"]) != local.URL:
            local.turn_off(c)
        for k, x in v.items():
            setup._save(c, k, config.SETTINGS[k][1](x))
        setup._reload(c)
    return state()


@router.post("/api/ai/local")
def on_this_nas(body: dict = Body(...)):
    _owner()
    with db.connect() as c:
        (local.turn_on if body.get("on") else local.turn_off)(c)
    return state()


@router.post("/api/ai/test")
def test(body: dict = Body(...)):
    _owner()
    url = config._url(body.get("url"))
    try:
        targets.check(url)
        r = requests.get(f"{url}/api/tags", timeout=6, allow_redirects=False)
        r.raise_for_status()
        models = sorted(m["name"] for m in r.json().get("models", []))
    except targets.BadTarget as e:
        return {"ok": False, "message": str(e)}
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "message": f"Couldn't reach {url or 'that address'}: {type(e).__name__}"}
    return {"ok": True, "models": models, "message": f"Connected: {len(models)} models installed"}


@router.post("/api/ai/check")
def check_now():
    """Is the AI there right now? If it is, the worker is told to pick reading up at once."""
    _owner()
    from onenas import tasks

    from . import ollama
    ok = ollama.alive()
    with db.connect() as c:
        if ok and db.get_state(c, "ai_ok") == "0":
            db.set_state(c, "ai_check", "1")
    if ok:
        tasks.wake()
    return {"ok": ok, "message": "It's answering. Reading picks up in a moment." if ok else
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
    model = (body.get("model") or "").strip()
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
        r = requests.post(f"{url}/api/embed", json={"model": model, "input": "test"}, timeout=60)
        r.raise_for_status()
        dim = len(r.json()["embeddings"][0])
    except Exception as e:
        log.info("embedding test failed: %s", e)
        return {"ok": False, "message": f"Embedding test failed ({type(e).__name__}). Is the model installed on Ollama?"}
    if dim != config.EMBED_DIM:
        return {"ok": False, "message": f"{model} makes {dim}-number vectors; the index needs {config.EMBED_DIM}. "
                                        "Use nomic-embed-text."}
    return {"ok": True, "message": f"{model} works"}
