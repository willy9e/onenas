"""The AI on this NAS: Ollama in a container of the add-on's own (compose.local.json) with one small
model, for people without another computer to run it on. Turning it on starts the container, downloads
the model, and only then points OneNAS at it; turning it off puts the address you had before back.

Gemma 4 E2B was picked by trying five models on OneNAS's own questions about household papers, on four
processor cores without a graphics card (tests/ai): it got 50 of 54 details right and left the
rest blank, at 13 seconds a file. Smaller ones got 37 to 39 and made up amounts; the bigger one that got all
54 took nearly two minutes a file."""
import json
import logging
import threading
import time
from typing import Any

import requests

from onenas import addon_services, config, db, meaning, setup

log = logging.getLogger("onenas.ai")
URL = "http://ai-ollama:11434"
MODEL = "gemma4:e2b"
KEYS = ("ollama_url", "ollama_model", "vision_model")
NEED_GB = 7.5
_up: dict[str, Any] = {"running": False, "step": "", "pct": None, "error": None}


def _state(conn) -> dict[str, Any]:
    try:
        v = json.loads(db.get_state(conn, "ai_local") or "{}")
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


def services(conn) -> list[str]:
    return ["local"] if _state(conn).get("on") else []


def memory_gb() -> float:
    try:
        with open("/proc/meminfo") as f:
            return round(int(next(x for x in f if x.startswith("MemTotal")).split()[1]) / 1048576, 1)
    except (OSError, StopIteration, ValueError):
        return 0.0


def turn_on(conn) -> None:
    if _state(conn).get("on"):
        return
    before = {k: config.current(k) for k in KEYS}
    db.set_state(conn, "ai_local", json.dumps({"on": True, "before": before}))
    if not before["ollama_url"]:                   # looking at every photo would keep this NAS busy for days: only if you ask for it
        setup._save(conn, "sensitive_check", False)
        setup._reload(conn)
    addon_services.request(conn)
    bring_up()


def turn_off(conn) -> None:
    st = _state(conn)
    if not st.get("on"):
        return
    db.set_state(conn, "ai_local", None)
    if config.OLLAMA_URL == URL:
        for k in KEYS:
            setup._save(conn, k, (st.get("before") or {}).get(k) or "")
        if not (st.get("before") or {}).get("ollama_model"):
            setup._save(conn, "ollama_model", "gemma4:26b")
        setup._reload(conn)
    addon_services.request(conn)


def _pull(name: str) -> None:
    with requests.post(f"{URL}/api/pull", json={"model": name, "stream": True}, stream=True, timeout=3600) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            d = json.loads(line) if line else {}
            if d.get("error"):
                raise RuntimeError(d["error"])
            if d.get("total"):
                _up["pct"] = int(100 * (d.get("completed") or 0) / d["total"])


def _go() -> None:
    try:
        _up.update(step="starting", pct=None, error=None)
        for _ in range(360):                       # its download can take a while
            with db.connect() as c:
                if not _state(c).get("on"):
                    return
            try:
                have = [m["name"] for m in requests.get(f"{URL}/api/tags", timeout=5).json().get("models", [])]
                break
            except (requests.RequestException, ValueError):
                time.sleep(5)
        else:
            raise RuntimeError("its container didn't start")
        if MODEL not in have:
            _up["step"] = "model"
            _pull(MODEL)
        if not meaning.ready():
            _up.update(step="search", pct=None)
            meaning.download()
        with db.connect() as c:
            if _state(c).get("on"):
                for k, v in zip(KEYS, (URL, MODEL, "")):
                    setup._save(c, k, v)
                db.set_state(c, "ollama_ok", "1")
                setup._reload(c)
    except Exception as e:
        log.warning("the AI on this NAS: %s", e)
        _up["error"] = str(e)[:300]
    finally:
        _up["running"] = False


def bring_up() -> None:
    if not _up["running"]:
        _up["running"] = True
        threading.Thread(target=_go, name="ai-local", daemon=True).start()


def look(conn) -> dict[str, Any]:
    st = _state(conn)
    out: dict[str, Any] = {"on": bool(st.get("on")), "model": MODEL, "memory": memory_gb(), "enough": memory_gb() >= NEED_GB or not memory_gb(), "step": "", "pct": None, "error": None}
    if not out["on"]:
        return out
    if config.OLLAMA_URL == URL:
        return {**out, "step": "ready"}
    s = addon_services.status("ai.local")
    if s["error"] or _up["error"]:
        return {**out, "step": "error", "error": str(s["error"] or _up["error"])[-400:]}
    if not _up["running"]:                          # OneNAS was restarted halfway
        bring_up()
    return {**out, "step": "fetching" if not s["applied"] else _up["step"] or "starting", "pct": _up["pct"]}
