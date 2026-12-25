"""Search files by what they mean ("what I paid the roofer"), on the NAS itself.

nomic-embed-text v1.5 (quantized) turns a text into 768 numbers that are close for texts about the same
thing. Each file's are made once, when it's read; a search makes them for the words you typed and finds
the nearest files. No AI server is needed and nothing leaves the NAS. The model (about 137 MB) is
downloaded once and must match its known checksum. It's the same model OneNAS uses through Ollama, and
the numbers match, so files read either way are found either way.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests
from fastapi import APIRouter, HTTPException

from . import accounts, config, db, tidy

log = logging.getLogger("onenas.meaning")

BASE = "https://huggingface.co/nomic-ai/nomic-embed-text-v1.5/resolve/e9b6763023c676ca8431644204f50c2b100d9aab/"
FILES = {"model": ("onnx/model_quantized.onnx", "nomic-embed-text-v1.5.onnx", 137296292, "b4342336debaea79de872370664b0aaeb67dea4605513d00ee236ea871a81f27"),
         "words": ("vocab.txt", "nomic-embed-text-v1.5.txt", 231508, "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3")}
SIZE = sum(f[2] for f in FILES.values())
LONGEST = 512            # tokens looked at: about the first page
_lock = threading.Lock()
_starting = threading.Lock()         # looking whether a download runs and noting that one does, in one go
_fetching = threading.Lock()         # held for a whole download: one at a time
_session: Any = None
_used = 0.0
_get: dict[str, Any] = {"running": False, "done": 0, "error": None}


def folder() -> Path:
    return Path(os.environ.get("MEANING_MODEL") or os.path.join(config.env("STATE_DIR", "/state"), "models"))


def ready() -> bool:
    return all((folder() / name).is_file() and (folder() / name).stat().st_size == size for _, name, size, _ in FILES.values())


def download() -> None:
    """Fetch the files that aren't here yet, checked against their checksums. Settings starts this, and so does
    setting up the AI on this NAS (addons/ai): the second one waits for the first, and finds them here. Two at
    once wrote into the same file, and one of them ended in "No such file or directory"."""
    with _fetching:
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        before = 0
        for path, name, size, want in FILES.values():
            dest = d / name
            if not (dest.is_file() and dest.stat().st_size == size):
                h, tmp = hashlib.sha256(), dest.with_suffix(".part")
                try:
                    with requests.get(BASE + path, stream=True, timeout=(15, 120)) as r:
                        r.raise_for_status()
                        with open(tmp, "wb") as f:
                            for chunk in r.iter_content(1 << 18):
                                f.write(chunk)
                                h.update(chunk)
                                _get["done"] = before + f.tell()
                                if f.tell() > size:
                                    break
                    if h.hexdigest() != want:
                        raise RuntimeError(f"{name} didn't match its checksum, so it wasn't used")
                    os.replace(tmp, dest)
                finally:
                    tmp.unlink(missing_ok=True)      # cut off or not right: the next try begins anew
            before += size
            _get["done"] = before
        _get["error"] = None             # it's here now, whoever fetched it: what went wrong before that is over


# ---------------------------------------------------------------- words → tokens (BERT's, uncased)
@lru_cache(1)
def _vocab() -> dict[str, int]:
    return {w: i for i, w in enumerate((folder() / FILES["words"][1]).read_text(encoding="utf-8").split("\n")) if w}


def _split(text: str) -> list[str]:
    out, word = [], ""
    for ch in unicodedata.normalize("NFD", text.lower()):
        cat = unicodedata.category(ch)
        if cat == "Mn":                                   # an accent
            continue
        o = ord(ch)
        alone = cat[0] == "P" or 33 <= o <= 47 or 58 <= o <= 64 or 91 <= o <= 96 or 123 <= o <= 126 or 0x4E00 <= o <= 0x9FFF
        if alone or ch.isspace() or cat[0] == "C":
            if word:
                out.append(word)
                word = ""
            if alone:
                out.append(ch)
        else:
            word += ch
    return out + ([word] if word else [])


def tokens(text: str) -> list[int]:
    v = _vocab()
    ids = [v["[CLS]"]]
    for w in _split(text):
        i = 0
        parts: list[int] = []
        while i < len(w) and len(w) <= 100:
            j = len(w)
            while j > i and (("##" if i else "") + w[i:j]) not in v:
                j -= 1
            if j == i:
                parts = []
                break
            parts.append(v[("##" if i else "") + w[i:j]])
            i = j
        ids += parts or [v["[UNK]"]]
        if len(ids) >= LONGEST - 1:
            break
    return [*ids[:LONGEST - 1], v["[SEP]"]]


def vector(text: str, kind: str = "document") -> list[float]:
    """kind is 'document' when indexing, 'query' when searching (nomic wants to know which)."""
    import numpy as np
    global _session, _used
    with _lock:
        if _session is None:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = 2
            o.log_severity_level = 3
            _session = ort.InferenceSession(str(folder() / FILES["model"][1]), o, providers=["CPUExecutionProvider"])
        s, _used = _session, time.time()
    ids = np.array([tokens(("search_query: " if kind == "query" else "search_document: ") + text[:8000])], dtype=np.int64)
    feed = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
    v = s.run(None, {i.name: feed[i.name] for i in s.get_inputs()})[0][0].mean(0)
    return (v / np.linalg.norm(v)).tolist()


def rest() -> None:
    """Give its memory back when nobody has searched and nothing was read for ten minutes."""
    global _session
    with _lock:
        if _session is not None and time.time() - _used > 600:
            _session = None


# ---------------------------------------------------------------- turning it on (Settings → Smart features)
router = APIRouter()


# The files it hasn't learned yet: read before it was turned on, with some text. The job picks its work by this
# (reading.embed_older), and Settings and Tasks count by it, every few seconds while they're open. So octet_length,
# which reads a stored text's size without unpacking it; length() unpacks every one of them, each time.
TODO = "FROM items WHERE status = 'done' AND embedding IS NULL AND kind = ANY(%s) AND octet_length(coalesce(text_content, '')) > 40"


def left(conn) -> int:
    return conn.execute(f"SELECT count(*) AS n {TODO}", (list(tidy.KINDS),)).fetchone()["n"]


def state(conn) -> dict[str, Any]:
    here = ready()
    return {"on": bool(config.MEANING_SEARCH), "ready": here, "downloading": bool(_get["running"]), "percent": round(100 * _get["done"] / SIZE) if _get["running"] else None,
            # counted only while they're being done: that takes both its model and the setting
            "error": _get["error"], "left": left(conn) if here and config.MEANING_SEARCH else None, "bytes": SIZE}


@router.get("/api/meaning")
def status():
    with db.connect() as c:
        return state(c)


@router.post("/api/meaning/setup")
def setup():
    """Turn it on: download the model (once); new files and searches use it from then on, older files follow."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can turn this on")
    with _starting:
        if _get["running"]:
            return {"ok": True}
        _get.update(running=True, done=0, error=None)

    def go():
        try:
            download()
            with db.connect() as c:
                from . import setup as st
                st._save(c, "meaning_search", True)
                st._reload(c)
        except Exception as e:
            log.warning("search by meaning: %s", e)
            _get["error"] = f"Couldn't download it: {e}"[:300]
        finally:
            _get["running"] = False
    threading.Thread(target=go, name="meaning-download", daemon=True).start()
    return {"ok": True}
