"""The AI on this NAS: Ollama in a container of the add-on's own (compose.local.json) with one small
model, for people without another computer to run it on. Turning it on starts the container, downloads
the model, and only then points OneNAS at it; turning it off puts the address you had before back.

Gemma 4 E2B was picked by trying five models on OneNAS's own questions about household papers, on four
processor cores without a graphics card (tests/ai): it got 50 of 54 details right and left the
rest blank, at 13 seconds a file. Smaller ones got 37 to 39 and made up amounts; the bigger one that got all
54 took nearly two minutes a file."""
import json
import logging
import os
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
                db.set_state(c, "ai_ok", "1")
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


# ---------------------------------------------------------------- how many processor threads
# Left alone, the model used 2 of 12 threads on a NAS whose chip has 2 fast cores and 8 small ones.
# Whether more is quicker depends on the chip and its memory (past some point it's slower), so it's timed here,
# once for a model and a processor, and Ollama's own choice stands unless another is clearly better.
PAGE = "The water bill for the spring quarter lists the meter readings, the usage in gallons, the sewer charge and the amount due. "
FILE = (900, 230)              # what a file costs, about: words of its own to read, and to answer
BETTER = 0.9
_threads: dict[str, Any] = {"at": 0.0, "n": None}


def _cores() -> int:
    return os.cpu_count() or 1        # the NAS's, not what a processor limit leaves OneNAS itself: the AI's container has no such limit


def _tries(cores: int) -> list[int]:
    """Two threads are always left for everything else the NAS does."""
    return [n for n in (4, 6, 8, 10, 12, 16) if n <= cores - 2]


def _time(n: int | None) -> float:
    """Seconds a file would take with n threads (None: Ollama's choice)."""
    r = requests.post(f"{URL}/api/chat", timeout=(10, 300), json={
        "model": config.OLLAMA_MODEL, "stream": False, "think": False, "keep_alive": "3m",
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 40, **({"num_thread": n} if n else {})},
        # its number comes first, so nothing is reused from the try before
        "messages": [{"role": "user", "content": f"Try {n or 0}. {PAGE * 16}Say what this is, in three sentences."}]})
    r.raise_for_status()
    d = r.json()
    read, said = d["prompt_eval_duration"] / d["prompt_eval_count"], d["eval_duration"] / d["eval_count"]
    return (FILE[0] * read + FILE[1] * said) / 1e9


def _sig() -> str:
    return f"{config.OLLAMA_MODEL}:{_cores()}:1"


def measure(conn) -> None:
    """In the worker, before files are read: a few minutes, once."""
    try:
        if json.loads(db.get_state(conn, "ai_threads") or "{}").get("for") == _sig():
            return
    except ValueError:
        pass
    out: dict[str, Any] = {"for": _sig(), "use": None, "seconds": {}}
    try:
        tries = _tries(_cores())
        if tries:
            _time(None)                            # loaded first: that isn't its speed
            own = best = _time(None)
            out["seconds"]["own"] = round(own, 1)
            for n in tries:
                s = _time(n)
                out["seconds"][str(n)] = round(s, 1)
                if s < best and s < own * BETTER:
                    best, out["use"] = s, n
                elif s > best * 1.3:
                    break                          # more only gets slower from here
    except (requests.ConnectionError, requests.Timeout) as e:
        log.info("the AI's speed wasn't measured this time: %s", e)
        return                                     # it's starting, or busy: next time
    except Exception as e:                         # an answer without its times: Ollama's own choice, then
        out.update(use=None, error=str(e)[:200])
    log.info("the AI on this NAS, seconds a file by threads: %s", out)
    db.set_state(conn, "ai_threads", json.dumps(out))
    _threads["at"] = 0.0


def threads() -> dict[str, int]:
    if time.time() - _threads["at"] > 300:
        try:
            with db.connect() as c:
                v = json.loads(db.get_state(c, "ai_threads") or "{}")
            _threads["n"] = v.get("use") if v.get("for") == _sig() else None
        except Exception as e:
            log.info("the AI's threads: %s", e)
        _threads["at"] = time.time()
    return {"num_thread": _threads["n"]} if _threads["n"] else {}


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
