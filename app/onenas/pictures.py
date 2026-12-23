"""Search photos by what's in them ("dog on the beach"), on the NAS itself.

CLIP (OpenAI's ViT-B/32, quantized) turns a picture and a sentence into 512 numbers that are close
when they're about the same thing. The worker does each photo and video frame once (next_batch);
a search turns the words into numbers and finds the nearest pictures. No AI server is needed and
nothing leaves the NAS. The two model files (about 155 MB) are downloaded once, when someone turns
this on, and each must match its known checksum before it's used.
"""
from __future__ import annotations

import gzip
import hashlib
import logging
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests
from fastapi import APIRouter, HTTPException, Query

from . import accounts, config, db, sensitive, tasks

log = logging.getLogger("onenas.pictures")
router = APIRouter()

BASE = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/onnx/"
MODELS = {"vision": ("vision_model_quantized.onnx", 89117001, "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"),
          "text": ("text_model_quantized.onnx", 64504507, "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a")}
BATCH = 8
# From the real model's scores on known photos (tests/clip_check.py): right answers 0.25 to 0.31,
# photos that have nothing to do with the words 0.15 to 0.22
BEST_MIN = 0.23          # a best match under this isn't about the words at all
NEAR_BEST = 0.05         # others count while they're this close to the best

_lock = threading.Lock()
_sessions: dict[str, Any] = {}
_get: dict[str, Any] = {"running": False, "done": 0, "error": None}


def folder() -> Path:
    return Path(os.environ.get("CLIP_MODELS") or os.path.join(config.env("STATE_DIR", "/state"), "models"))


def ready() -> bool:
    return all((folder() / name).is_file() and (folder() / name).stat().st_size == size for name, size, _ in MODELS.values())


def download() -> None:
    """Fetch the model files that aren't here yet, checked against their checksums."""
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    before = 0
    for name, size, want in MODELS.values():
        dest = d / name
        if not (dest.is_file() and dest.stat().st_size == size):
            h, tmp = hashlib.sha256(), dest.with_suffix(".part")
            with requests.get(BASE + name, stream=True, timeout=(15, 120)) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 18):
                        f.write(chunk)
                        h.update(chunk)
                        _get["done"] = before + f.tell()
                        if f.tell() > size:
                            break
            if h.hexdigest() != want:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"{name} didn't match its checksum, so it wasn't used")
            os.replace(tmp, dest)
        before += size
        _get["done"] = before


_used = 0.0


def rest() -> None:
    """Give the models' memory back (a few hundred MB) when no photo was learned or searched for ten minutes."""
    with _lock:
        if _sessions and time.time() - _used > 600:
            _sessions.clear()


def _session(which: str):
    global _used
    with _lock:
        _used = time.time()
        if which not in _sessions:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.intra_op_num_threads = max(1, min(4, len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 2))
            o.log_severity_level = 3
            _sessions[which] = ort.InferenceSession(str(folder() / MODELS[which][0]), o, providers=["CPUExecutionProvider"])
        return _sessions[which]


# ---------------------------------------------------------------- words → tokens (CLIP's byte-pair encoding)
def _bytes_unicode() -> dict[int, str]:
    bs = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
    cs, n = bs[:], 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, map(chr, cs)))


@lru_cache(1)
def _vocab() -> tuple[dict[str, int], dict[tuple[str, ...], int], dict[int, str]]:
    raw = gzip.decompress((Path(__file__).parent / "clip_vocab.txt.gz").read_bytes()).decode("utf-8").split("\n")
    merges = [tuple(m.split()) for m in raw[1:49152 - 256 - 2 + 1]]
    b2u = _bytes_unicode()
    vocab = list(b2u.values())
    vocab += [v + "</w>" for v in vocab] + ["".join(m) for m in merges] + ["<|startoftext|>", "<|endoftext|>"]
    return {v: i for i, v in enumerate(vocab)}, {m: i for i, m in enumerate(merges)}, b2u


WORDS = re.compile(r"'s|'t|'re|'ve|'m|'ll|'d|[^\W\d_]+|\d|[^\s\w]+|_+", re.I)


def tokens(text: str) -> list[int]:
    enc, rank, b2u = _vocab()
    out: list[int] = []
    for w in WORDS.findall(re.sub(r"\s+", " ", text).strip().lower()):
        word = [b2u[b] for b in w.encode("utf-8")]
        word[-1] += "</w>"
        while len(word) > 1:
            pairs = {(a, b) for a, b in zip(word, word[1:])}
            best = min(pairs, key=lambda p: rank.get(p, 1 << 30))
            if best not in rank:
                break
            new, i = [], 0
            while i < len(word):
                if i < len(word) - 1 and (word[i], word[i + 1]) == best:
                    new.append(word[i] + word[i + 1])
                    i += 2
                else:
                    new.append(word[i])
                    i += 1
            word = new
        out += [enc[p] for p in word]
    return [enc["<|startoftext|>"], *out[:75], enc["<|endoftext|>"]]


def _norm(v) -> list[list[float]]:
    import numpy as np
    v = np.asarray(v, dtype="float32")
    return (v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)).tolist()


@lru_cache(256)
def text_vector(q: str) -> list[float]:
    import numpy as np
    s = _session("text")
    # "a photo of …" is how CLIP was taught to see captions; short searches match better with it
    ids = np.array([tokens(q if len(q.split()) > 6 else f"a photo of {q}")], dtype=np.int64)
    feed = {i.name: (np.ones_like(ids) if "mask" in i.name else ids) for i in s.get_inputs()}
    names = [o.name for o in s.get_outputs()]
    return _norm(s.run(["text_embeds" if "text_embeds" in names else names[0]], feed)[0])[0]


def _prep(im):
    """A PIL picture as CLIP wants it: 224×224 from the middle, its colors normalized."""
    import numpy as np
    from PIL import Image
    im = im.convert("RGB")
    k = 224 / min(im.size)
    im = im.resize((max(224, round(im.width * k)), max(224, round(im.height * k))), Image.Resampling.BICUBIC)
    x, y = (im.width - 224) // 2, (im.height - 224) // 2
    a = np.asarray(im.crop((x, y, x + 224, y + 224)), dtype="float32") / 255
    mean, std = np.array([0.48145466, 0.4578275, 0.40821073], "float32"), np.array([0.26862954, 0.26130258, 0.27577711], "float32")
    return ((a - mean) / std).transpose(2, 0, 1)


def image_vectors(ims: list) -> list[list[float]]:
    import numpy as np
    s = _session("vision")
    names = [o.name for o in s.get_outputs()]
    return _norm(s.run(["image_embeds" if "image_embeds" in names else names[0]], {s.get_inputs()[0].name: np.stack([_prep(i) for i in ims])})[0])


# ---------------------------------------------------------------- the worker's part
TODO = """FROM items i LEFT JOIN image_vectors v ON v.item_id = i.id
          WHERE i.kind IN ('image', 'video') AND i.status <> 'error' AND (v.item_id IS NULL OR v.mtime IS DISTINCT FROM i.mtime)"""


def _picture(row):
    from PIL import Image

    from . import faces, thumbs
    if row["kind"] == "image":
        a = faces._open(os.path.join(config.DATA_ROOT, row["path"]))
        if a is not None:
            return Image.fromarray(a[:, :, ::-1])
    p = thumbs.get({**row, "title": None, "text": None})          # a video's frame, or a RAW photo's preview
    if not p:
        return None
    with Image.open(p) as im:
        return im.convert("RGB")


def next_batch(conn, n: int = BATCH) -> int:
    if not config.PICTURE_SEARCH or not ready():
        return 0
    rows = conn.execute(f"SELECT i.id, i.path, i.ext, i.mtime, i.kind {TODO} ORDER BY i.id DESC LIMIT %s", (n,)).fetchall()
    got = []
    for r in rows:
        tasks.note(r["path"])
        try:
            got.append((r, _picture(r)))
        except Exception as e:
            log.info("picture search: %s: %s", r["path"], e)
            got.append((r, None))
    ims = [im for _, im in got if im is not None]
    vecs = iter(image_vectors(ims) if ims else [])
    for r, im in got:
        conn.execute("""INSERT INTO image_vectors (item_id, embedding, mtime) VALUES (%s, %s::vector, %s)
                        ON CONFLICT (item_id) DO UPDATE SET embedding = EXCLUDED.embedding, mtime = EXCLUDED.mtime""",
                     (r["id"], str(next(vecs)) if im is not None else None, r["mtime"]))
    return len(rows)


# ---------------------------------------------------------------- the API
def state(conn) -> dict[str, Any]:
    total = sum(s for _, s, _ in MODELS.values())
    left = conn.execute(f"SELECT count(*) AS n {TODO}").fetchone()["n"] if config.PICTURE_SEARCH else None
    return {"on": bool(config.PICTURE_SEARCH), "ready": ready(), "downloading": bool(_get["running"]),
            "percent": round(100 * _get["done"] / total) if _get["running"] else None, "error": _get["error"], "left": left, "bytes": total}


@router.get("/api/pictures")
def status():
    with db.connect() as c:
        return state(c)


@router.post("/api/pictures/setup")
def setup():
    """Turn it on: download the model (once), then the worker starts on the photos."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can turn this on")
    if _get["running"]:
        return {"ok": True}
    _get.update(running=True, done=0, error=None)

    def go():
        try:
            download()
            with db.connect() as c:
                from . import setup as st
                st._save(c, "picture_search", True)
                st._reload(c)
        except Exception as e:
            log.warning("picture search: %s", e)
            _get["error"] = f"Couldn't download it: {e}"[:300]
        finally:
            _get["running"] = False
    threading.Thread(target=go, name="clip-download", daemon=True).start()
    return {"ok": True}


def search(conn, q: str, limit: int = 60, kind: str = "") -> list[dict[str, Any]]:
    vec = str(text_vector(q.strip()[:300]))
    sc, sp = accounts.scope_sql("i.path")
    k = "AND i.kind = 'video'" if kind == "videos" else "AND i.kind = 'image'" if kind == "photos" else ""
    with conn.transaction():
        conn.execute("SET LOCAL hnsw.ef_search = 400")
        rows = conn.execute(f"""SELECT i.id, i.name, i.path, i.mtime, i.kind, i.ext, i.sensitive, 1 - (v.embedding <=> %s::vector) AS score
                                FROM image_vectors v JOIN items i ON i.id = v.item_id
                                WHERE v.embedding IS NOT NULL {k} {sc}{sensitive.sql("i.")}
                                ORDER BY v.embedding <=> %s::vector LIMIT %s""", [vec, *sp, vec, limit]).fetchall()
    if not rows or rows[0]["score"] < BEST_MIN:
        return []
    floor = max(BEST_MIN - 0.01, rows[0]["score"] - NEAR_BEST)
    return [{**r, "score": round(float(r["score"]), 3)} for r in rows if r["score"] >= floor]


@router.get("/api/pictures/search")
def find(q: str = Query(..., min_length=1, max_length=300), limit: int = Query(60, ge=1, le=300), kind: str = Query("", pattern="^(|photos|videos)$")):
    if not config.PICTURE_SEARCH or not ready():
        return {"on": False, "items": []}
    with db.connect() as c:
        return {"on": True, "items": search(c, q, limit, kind)}
