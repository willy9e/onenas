"""The AI's row in System check: it answers, its models are there, and one short reply works."""
import time

import requests

from onenas import config, meaning, targets
from onenas import selfcheck as sc

from . import ollama
from .models import NOT_OLLAMA, installed, test_embed


def _has(models: list[str], m: str) -> bool:
    return any(x in (m, m + ":latest") for x in models)


def check():
    url = config.OLLAMA_URL
    if not url:
        return sc.off("Not set up. Filing, summaries and Ask need it; everything else works without.", "Run one on this NAS, or give OneNAS the address of a computer running Ollama.", "#/ai")
    where = sc._host(url)
    try:
        targets.check(url)
        r = requests.get(f"{url}/api/tags", timeout=8, allow_redirects=False, hooks=ollama.within(20))
        r.raise_for_status()
        models = installed(r)
    except targets.BadTarget as e:
        return sc.fail(str(e), "", "#/ai")
    except (requests.RequestException, ValueError):
        return sc.fail(f"No answer from Ollama at {where}.", "Check that computer is on and awake, that Ollama is running, and that it listens on the network (OLLAMA_HOST=0.0.0.0, "
                    "or run scripts/setup-ollama.sh on it). If its address changed, update it here.", "#/ai")
    if models is None:          # a router, or another program: it was "Ollama answers, but these models aren't on it"
        return sc.fail(f"Something answers at {where}, but not as Ollama does.", f"{NOT_OLLAMA} Put the right one in here.", "#/ai")
    missing = [m for m in dict.fromkeys(filter(None, (config.OLLAMA_MODEL, None if meaning.ready() else config.EMBED_MODEL, config.VISION_MODEL))) if not _has(models, m)]
    if missing:
        return sc.fail(f"Ollama answers at {where}, but these models aren't on it: {', '.join(missing)}.", "Download them on the AI page." + (" The one for search isn't needed if you turn on Search by meaning in Settings → AI → Smart features." if config.EMBED_MODEL in missing else ""), "#/ai")
    at = time.time()
    try:
        r = requests.post(f"{url}/api/generate", json={"model": config.OLLAMA_MODEL, "prompt": "Reply with the word ready.", "stream": False, "options": {"num_predict": 8, **ollama._threads()}}, timeout=240)
        r.raise_for_status()
    except requests.Timeout:
        return sc.warn(f"{config.OLLAMA_MODEL} took more than 4 minutes to answer.", "The model may be too big for that computer. Try a smaller one.", "#/ai")
    except requests.RequestException as e:
        code = getattr(e.response, "status_code", None)
        return sc.fail(f"{config.OLLAMA_MODEL} couldn't answer{f' (error {code})' if code else ''}.", "Usually not enough free memory on that computer. Close other programs or pick a smaller model.", "#/ai")
    emb = {"ok": True} if meaning.ready() else test_embed({"url": url, "model": config.EMBED_MODEL})
    if not emb.get("ok"):
        return sc.fail(f"Smart search: {emb.get('message')}", "", "#/ai")
    return sc.ok(f"{config.OLLAMA_MODEL} answered in {time.time() - at:.0f} s, from {where}. Smart search works too.")
