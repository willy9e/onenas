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
import json
import logging
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests
from fastapi import APIRouter, Body, HTTPException, Query

from . import accounts, config, db, sensitive, tasks

log = logging.getLogger("onenas.pictures")
router = APIRouter()

BASE = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/onnx/"
MODELS = {"vision": ("vision_model_quantized.onnx", 89117001, "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"),
          "text": ("text_model_quantized.onnx", 64504507, "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a")}
# The same vision model, not shrunk to 8-bit numbers: the one a graphics chip gets. Intel's chips can't do
# the 8-bit one's arithmetic (MatMulInteger), so the model was cut into pieces around every such step and
# then refused whole ("the graph is not acyclic"). Downloaded only when the chip is asked for.
CHIP_MODEL = ("vision_model.onnx", 351685709, "fd6e1402a588279d1723c7534d4bcba5bc0b14b47dfab0e46f8c47b8270d7d40")
BATCH = 8
# From the real model's scores on known photos (tests/clip_check.py): right answers 0.25 to 0.31,
# photos that have nothing to do with the words 0.15 to 0.22
BEST_MIN = 0.23          # a best match under this isn't about the words at all
NEAR_BEST = 0.05         # others count while they're this close to the best

_lock = threading.Lock()
_starting = threading.Lock()         # looking whether a download runs and noting that one does, in one go
_sessions: dict[str, Any] = {}
_get: dict[str, Any] = {"running": False, "done": 0, "error": None}


def folder() -> Path:
    return Path(os.environ.get("CLIP_MODELS") or os.path.join(config.env("STATE_DIR", "/state"), "models"))


def ready() -> bool:
    return all((folder() / name).is_file() and (folder() / name).stat().st_size == size for name, size, _ in MODELS.values())


def _fetch(name: str, size: int, want: str, progress: dict[str, Any], before: int = 0) -> None:
    """One model file, if it isn't here yet, checked against its checksum before it's given its name."""
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    dest = d / name
    if not (dest.is_file() and dest.stat().st_size == size):
        h, tmp = hashlib.sha256(), dest.with_suffix(".part")
        try:
            with requests.get(BASE + name, stream=True, timeout=(15, 120)) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 18):
                        if progress.get("stop"):
                            raise RuntimeError("it was turned off meanwhile")
                        f.write(chunk)
                        h.update(chunk)
                        progress["done"] = before + f.tell()
                        if f.tell() > size:
                            break
            if h.hexdigest() != want:
                raise RuntimeError(f"{name} didn't match its checksum, so it wasn't used")
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)         # cut off or not right: the next try begins anew, and this can be 350 MB
    progress["done"] = before + size


def download() -> None:
    """Fetch the model files that aren't here yet, checked against their checksums."""
    before = 0
    for name, size, want in MODELS.values():
        _fetch(name, size, want, _get, before)
        before += size


_used = 0.0


def rest() -> None:
    """Give the models' memory back (a few hundred MB) when no photo was learned or searched for ten minutes."""
    with _lock:
        if _sessions and time.time() - _used > 600:
            _sessions.clear()


def _options():
    import onnxruntime as ort
    o = ort.SessionOptions()
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 2
    o.intra_op_num_threads = max(1, min(6 if n >= 12 else 4, n))
    o.log_severity_level = 3
    return o


def _session(which: str):
    global _used
    with _lock:
        _used = time.time()
        if which not in _sessions:
            import onnxruntime as ort
            chip = which == "vision" and _chip["use"] and chip_ready()
            _sessions[which] = ort.InferenceSession(str(folder() / (CHIP_MODEL if chip else MODELS[which])[0]), _options(),
                                                    providers=_chip_providers() if chip else ["CPUExecutionProvider"])
            if chip and "OpenVINOExecutionProvider" not in _sessions[which].get_providers():
                log.warning("the graphics chip couldn't be used this time; photo search is on the processor")
        return _sessions[which]


# ---------------------------------------------------------------- the graphics chip (opt-in)
# Photo search on an Intel graphics chip, through OpenVINO, when the worker was built with it
# (PHOTO_CHIP=openvino; Settings → Smart features asks the updater for that). OneNAS doesn't take the
# chip's word for it: once per build it runs the same photos through the processor and the chip, and
# uses the chip only if it gives the same answers and is clearly faster on this NAS.
def _chip_kept() -> str | None:
    """A folder for what the chip's driver works out for the model the first time, so the next start is
    quick. In the worker's own cache: the models' folder is read-only there (0.23.7 put it in that one,
    and the chip could never be tried). Without a folder it still works, only slower to start."""
    kept = Path(os.environ.get("CHIP_CACHE") or os.path.join(config.env("CACHE_DIR", "/cache"), "chip"))
    try:
        kept.mkdir(parents=True, exist_ok=True)
        with open(kept / ".here", "w"):
            pass
        return str(kept)
    except OSError as e:
        log.info("no folder to keep the graphics chip's set-up in (%s); it's worked out at each start", e)
        return None


def _chip_providers() -> list[Any]:
    kept = _chip_kept()
    return [("OpenVINOExecutionProvider", {"device_type": "GPU", **({"cache_dir": kept} if kept else {})}), "CPUExecutionProvider"]


_chip: dict[str, Any] = {"use": False, "checked": ""}
FASTER = 0.8             # the chip has to take under this much of the processor's time
SAME = 0.98              # and its answers have to be this close (it works in half precision)


def chip_wanted() -> bool:
    return os.environ.get("PHOTO_CHIP", "") == "openvino"


def chip_ready() -> bool:
    """The chip's model is here (the pages download it; the worker can only read that folder)."""
    p = folder() / CHIP_MODEL[0]
    return p.is_file() and p.stat().st_size == CHIP_MODEL[1]


def _made_up(n: int = 8):
    """Numbers shaped like n pictures as _prep hands them over: 3 colors, 224 × 224. Not read off the model:
    it names its sizes ("num_channels") instead of giving them, and 0.23.10 filled every one with 224."""
    import numpy as np
    return np.random.default_rng(7).standard_normal((n, 3, 224, 224)).astype("float32")


def chip_test() -> dict[str, Any]:
    """Time the processor against the chip on 8 pictures' worth of numbers. Returns what to remember."""
    import numpy as np
    import onnxruntime as ort
    out: dict[str, Any] = {"at": time.time(), "use": False, "cpu_ms": None, "chip_ms": None, "same": None, "why": ""}
    if "OpenVINOExecutionProvider" not in ort.get_available_providers():
        return {**out, "why": "The worker wasn't built with support for it."}
    path, whole = str(folder() / MODELS["vision"][0]), str(folder() / CHIP_MODEL[0])
    try:
        # What's timed is what would really run: the small model on the processor, the whole one on the chip
        cpu = ort.InferenceSession(path, _options(), providers=["CPUExecutionProvider"])
        chip = ort.InferenceSession(whole, _options(), providers=_chip_providers())
        if "OpenVINOExecutionProvider" not in chip.get_providers():
            return {**out, "why": "No Intel graphics chip that OneNAS can use was found."}
        i, x = cpu.get_inputs()[0], _made_up()
        names = [o.name for o in cpu.get_outputs()]
        want = ["image_embeds" if "image_embeds" in names else names[0]]

        def timed(s) -> tuple[float, Any]:
            s.run(want, {i.name: x})                          # the first run sets things up
            t, y = time.time(), None
            for _ in range(3):
                y = s.run(want, {i.name: x})[0]
            return (time.time() - t) / 3 * 1000, y
        out["cpu_ms"], a = timed(cpu)
        out["chip_ms"], b = timed(chip)
        # Whether the chip's answers are right is asked of the same model on the processor (the small one's
        # answers to made-up numbers differ a little by themselves)
        del cpu
        a = ort.InferenceSession(whole, _options(), providers=["CPUExecutionProvider"]).run(want, {i.name: x})[0]
        cos = (a * b).sum(axis=1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1) + 1e-9)
        out["same"] = round(float(cos.min()), 4)
        out["cpu_ms"], out["chip_ms"] = round(out["cpu_ms"], 1), round(out["chip_ms"], 1)
        if out["same"] < SAME:
            out["why"] = "The chip's answers differ from the processor's, so it isn't used."
        elif out["chip_ms"] > FASTER * out["cpu_ms"]:
            out["why"] = "The processor is about as fast on this NAS, so the chip isn't used."
        else:
            out["use"] = True
    except Exception as e:
        out["why"] = f"The chip couldn't be tried: {e}"[:300]
        out["error"] = True                   # something went wrong, which isn't a measurement: tried again at the next start
    return out


def chip_setup(conn) -> None:
    """In the worker, before photos are gone through: the test's result for this build, run once."""
    if not chip_wanted():
        _chip.update(use=False)
        return
    import onnxruntime as ort
    sig = f"{ort.__version__}:{CHIP_MODEL[2][:12]}:3"        # :3 from 0.23.10: the chip has a model of its own
    if _chip["checked"] == sig:
        return
    if not chip_ready():                  # the pages are still downloading it: on the processor until it's here
        _chip.update(use=False)
        return
    try:
        last = json.loads(db.get_state(conn, "chip_test") or "null") or {}
    except ValueError:
        last = {}
    if last.get("sig") != sig or last.get("error"):
        last = {**chip_test(), "sig": sig}
        db.set_state(conn, "chip_test", json.dumps(last))
        log.info("graphics chip for photo search: %s (processor %s ms, chip %s ms for 8 photos, sameness %s) %s",
                 "in use" if last["use"] else "not used", last["cpu_ms"], last["chip_ms"], last["same"], last["why"])
    with _lock:
        if _chip["use"] != bool(last.get("use")):
            _sessions.pop("vision", None)
        _chip.update(use=bool(last.get("use")), checked=sig)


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
    chip_setup(conn)
    from . import scanner
    rows = conn.execute(f"SELECT i.id, i.path, i.ext, i.mtime, i.kind {TODO}{scanner.reachable_sql(conn, 'i.')} ORDER BY i.id DESC LIMIT %s", (n,)).fetchall()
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
        if im is None and scanner.moved_on(conn, r):
            continue
        conn.execute("""INSERT INTO image_vectors (item_id, embedding, mtime) VALUES (%s, %s::vector, %s)
                        ON CONFLICT (item_id) DO UPDATE SET embedding = EXCLUDED.embedding, mtime = EXCLUDED.mtime, paper = NULL""",
                     (r["id"], str(next(vecs)) if im is not None else None, r["mtime"]))
    return len(rows)


# ---------------------------------------------------------------- the API
def state(conn) -> dict[str, Any]:
    total = sum(s for _, s, _ in MODELS.values())
    here = ready()
    # Only while they're being done: that takes both the setting and its model (next_batch)
    own, op = accounts.scope_items()
    left = conn.execute(f"{own}SELECT count(*) AS n {TODO}", op).fetchone()["n"] if config.PICTURE_SEARCH and here else None
    return {"on": bool(config.PICTURE_SEARCH), "ready": here, "downloading": bool(_get["running"]),
            "percent": round(100 * _get["done"] / total) if _get["running"] else None, "error": _get["error"], "left": left, "bytes": total}


@router.get("/api/pictures")
def status():
    with db.connect() as c:
        return state(c)


STATE_DIR = os.environ.get("STATE_DIR", "/state")


def _chip_there() -> bool:
    """An Intel graphics chip this container can see (the pages have /dev/dri for converting video)."""
    import platform
    try:
        if platform.machine() not in ("x86_64", "AMD64"):
            return False
        for card in os.listdir("/sys/class/drm"):
            try:
                with open(f"/sys/class/drm/{card}/device/vendor") as f:
                    if f.read().strip() == "0x8086" and any(n.startswith("renderD") for n in os.listdir("/dev/dri")):
                        return True
            except OSError:
                continue
    except OSError:
        pass
    return False


_chip_get: dict[str, Any] = {"running": False, "done": 0, "error": None, "at": 0.0}


def _chip_file(name: str) -> str:
    try:
        with open(os.path.join(STATE_DIR, name)) as f:
            return f.read().strip()
    except OSError:
        return ""


def _chip_asked() -> bool:
    """Whether the chip is wanted, as the pages can tell (only the worker is built with PHOTO_CHIP)."""
    asked, status = _chip_file("chip-request"), _chip_file("chip-status")
    if asked:
        return asked == "openvino"
    if status == "building":              # with the chip or without it: which of the two is known once it's done
        return False
    return status == "openvino" or (chip_wanted() and status != "off")


def _drop_chip_model() -> None:
    """The chip is off: its model goes, 350 MB that nothing else uses, and what's left of a download that a restart cut off."""
    model = folder() / CHIP_MODEL[0]
    for f in (model, model.with_suffix(".part")):
        try:
            f.unlink(missing_ok=True)
        except OSError:
            pass


def chip_model() -> None:
    """Download the chip's model when the chip is wanted and it isn't here (asked for from Settings, and
    looked at again every minute by the pages: an update can bring the need for it). Once the chip is off, one
    that's here all the same goes: up to 0.23.14 it was downloaded again while the chip was being turned off.
    So does the one for a worker that then couldn't be built for the chip: the chip is off as before, and the page
    has nothing to turn off."""
    with _starting:
        if not _chip_asked():
            if _chip_file("chip-status") in ("off", "failed"):
                _chip_get["stop"] = True          # the build can fail while the model is still coming
                _drop_chip_model()
            return
        if _chip_get["running"] or time.time() - _chip_get["at"] < 300 or not ready() or chip_ready():
            return                        # (a download that failed is tried again after five minutes)
        _chip_get.update(running=True, done=0, error=None, at=time.time(), stop=False)

    def go():
        try:
            _fetch(*CHIP_MODEL, _chip_get)
            with db.connect() as c:
                db.set_state(c, "chip_test", None)        # so the worker measures it now, whatever it found before
        except Exception as e:
            if _chip_get["stop"]:                         # turned off: nothing went wrong, and turned on again it begins at once
                _chip_get["at"] = 0.0
                return
            log.warning("the graphics chip's model: %s", e)
            _chip_get["error"] = f"Couldn't download the chip's model: {e}"[:300]
        finally:
            _chip_get["running"] = False
    threading.Thread(target=go, name="chip-model", daemon=True).start()


@router.get("/api/pictures/chip")
def chip_state():
    """Photo search on the graphics chip: whether there's one, whether it was asked for, and what the test said."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can see this")
    try:
        with open(os.path.join(STATE_DIR, "chip-status")) as f:
            status = f.read().strip()
    except OSError:
        status = ""
    asked = os.path.exists(os.path.join(STATE_DIR, "chip-request"))
    with db.connect() as c:
        try:
            test = json.loads(db.get_state(c, "chip_test") or "null")
        except ValueError:
            test = None
    on = status == "openvino" or (chip_wanted() and status != "off")
    if on and ready() and not chip_ready():
        chip_model()
        pct = round(100 * _chip_get["done"] / CHIP_MODEL[1])
        test = {"use": False, "cpu_ms": None, "chip_ms": None, "waiting": not _chip_get["error"],
                "why": _chip_get["error"] or f"Downloading the model the chip uses (350 MB): {pct}%"}
    return {"there": _chip_there(), "on": on, "building": asked or status == "building", "failed": status == "failed", "test": test if on else None}


@router.post("/api/pictures/chip")
def chip_ask(body: dict = Body(...)):
    """Ask the updater to build the worker with (or without) support for the graphics chip."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can change this")
    from . import activity, updates
    on = bool(body.get("on"))
    with db.connect() as c:
        st = updates.info(c)
        if not st["updater_online"]:
            raise HTTPException(409, "The updater isn't running, so OneNAS can't rebuild its worker from here. On the NAS: add PHOTO_CHIP=openvino to .env in OneNAS's folder, then run install.sh.")
        if (st["status"] or {}).get("state") in ("queued", "running") or st["system"]["state"] in ("queued", "running"):
            raise HTTPException(409, "An update or a refresh is running. Try again when it's done.")
        if on and not _chip_there():
            raise HTTPException(400, "OneNAS doesn't see an Intel graphics chip on this NAS.")
        db.set_state(c, "chip_test", None)
        activity.log("settings", f"Photo search on the graphics chip: {'asked for' if on else 'turned off'}", conn=c)
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(os.path.join(STATE_DIR, "chip-request"), "w") as f:
        f.write("openvino" if on else "off")
    if on:
        chip_model()                      # downloaded while the worker is rebuilt
    else:
        with _starting:                   # not between chip_model's look at what's asked for and its start
            _chip_get["stop"] = True      # a download that's under way ends, and leaves nothing
        _drop_chip_model()
    return {"ok": True}


@router.post("/api/pictures/setup")
def setup():
    """Turn it on: download the model (once), then the worker starts on the photos."""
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
                st._save(c, "picture_search", True)
                st._reload(c)
        except Exception as e:
            log.warning("picture search: %s", e)
            _get["error"] = f"Couldn't download it: {e}"[:300]
        finally:
            _get["running"] = False
    threading.Thread(target=go, name="clip-download", daemon=True).start()
    return {"ok": True}


def search(conn, q: str, limit: int = 60, kind: str = "", where: str = "", args: list[Any] | None = None) -> list[dict[str, Any]]:
    """The photos that look like the words, best first. where, args: more SQL about items i to keep to."""
    from .routes.search import _reads_on
    vec = str(text_vector(q.strip()[:300]))
    sc, sp = accounts.scope_sql("i.path")
    k = "AND i.kind = 'video'" if kind == "videos" else "AND i.kind = 'image'" if kind == "photos" else ""
    with conn.transaction():
        conn.execute("SET LOCAL hnsw.ef_search = 400")
        _reads_on(conn)
        rows = conn.execute(f"""SELECT i.id, i.name, i.path, i.mtime, i.kind, i.ext, i.sensitive, 1 - (v.embedding <=> %s::vector) AS score
                                FROM image_vectors v JOIN items i ON i.id = v.item_id
                                WHERE v.embedding IS NOT NULL {k} {where} {sc}{sensitive.sql("i.")}
                                ORDER BY v.embedding <=> %s::vector LIMIT %s""", [vec, *(args or []), *sp, vec, limit]).fetchall()
    if not rows or rows[0]["score"] < BEST_MIN:
        return []
    floor = max(BEST_MIN - 0.01, rows[0]["score"] - NEAR_BEST)
    return [{**r, "score": round(float(r["score"]), 3)} for r in rows if r["score"] >= floor]


@router.get("/api/pictures/search")
def find(q: str = Query(..., min_length=1, max_length=300), limit: int = Query(60, ge=1, le=300), kind: str = Query("", pattern="^(|photos|videos)$")):
    if not config.PICTURE_SEARCH or not ready():
        return {"on": False, "items": []}
    from .routes.common import _live_pairs
    with db.connect() as c:
        # A Live Photo's short video looks like the photo, so both are found: one tile, as in the timeline
        items = _live_pairs(c, search(c, q, limit, kind))
        halves = {r.get("live_id") for r in items}
        return {"on": True, "items": [r for r in items if r["id"] not in halves]}
