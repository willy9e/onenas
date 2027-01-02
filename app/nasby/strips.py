"""The film strip of a video: one picture of small frames laid out in rows, for finding a place in it
(web/src/player-strip.ts). One per video, made once into the cache with a note beside it saying how many
frames, how far apart and how big: by the worker ahead of time (background.strips_ahead), or when a video
without one is played (ask). Who may see it is the caller's to check (player.py, through library._file).
"""
from __future__ import annotations

import json
import logging
import math
import os
import secrets
import shutil
import subprocess
import threading
import time
from typing import Any

from . import config, dvd, formats, thumbs

log = logging.getLogger("nasby.strips")
DIR = os.path.join(config.env("CACHE_DIR", "/cache"), "strips")
VERSION = "v1"
MOST = 240                 # frames in a sheet
STEP = 10                  # seconds between them, wider for a long film
WIDTH = 160
TALLEST = 160
COLS = 16
SHORTEST = 60              # no sheet for a video shorter than this
TAKES = 900                # ffmpeg is given this long
STALE = 30 * 60            # a lock older than this was left by a crash or a power cut
_lock = threading.Lock()
_waiting: dict[str, dict[str, Any]] = {}          # sheet -> item, asked for and not made yet; the last asked goes first
_thread: threading.Thread | None = None


def can(item: dict[str, Any], duration: float | None) -> bool:
    """Whether this NAS makes a film strip of it: a video of a minute or more, in one piece."""
    if item.get("kind") != "video" or not duration or duration < SHORTEST:
        return False
    full = os.path.join(config.DATA_ROOT, item["path"])
    return dvd.source(full) == full and bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def paths(item: dict[str, Any]) -> tuple[str, str]:
    """The picture and its note, by item and the file's date, so a changed file gets new frames."""
    stamp = int(item["mtime"].timestamp()) if item.get("mtime") else 0
    stem = os.path.join(DIR, f"{item['id']}-{stamp}-{VERSION}")
    return stem + ".webp", stem + ".json"


def layout(duration: float, width: int, height: int) -> dict[str, int]:
    """How the sheet of a video this long and this shape (as shown on screen) is laid out."""
    step = max(STEP, math.ceil(duration / MOST))
    count = int(duration // step)
    tall = WIDTH * height / width if width and height else WIDTH * 9 / 16
    return {"step": step, "count": count, "cols": min(COLS, count), "w": WIDTH, "h": max(2, min(TALLEST, round(tall / 2) * 2))}


def _note(item: dict[str, Any]) -> dict[str, int] | None:
    sheet, note = paths(item)
    try:
        if not os.path.exists(sheet):
            return None
        with open(note) as f:
            d = json.load(f)
        return {k: int(d[k]) for k in ("step", "count", "cols", "w", "h")}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _age(path: str) -> float | None:
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return None


def _answer(state: str, d: dict[str, int] | None = None) -> dict[str, Any]:
    return {"state": state, **(d or {"step": 0, "count": 0, "cols": 0, "w": 0, "h": 0})}


def state(item: dict[str, Any]) -> dict[str, Any]:
    """Ready, being made, or neither. Makes nothing."""
    if d := _note(item):
        return _answer("ready", d)
    age = _age(paths(item)[0] + ".making")
    return _answer("making" if age is not None and age < STALE else "none")


def _take(lock: str) -> bool:
    """Only one at a time makes a sheet, also when the worker and the web app both want it."""
    age = _age(lock)
    if age is not None and age >= STALE:
        _gone(lock)
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
        return True
    except FileExistsError:
        return False


def _gone(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _failed(sheet: str, reason: str) -> None:
    try:
        with open(sheet + ".none", "w") as f:
            f.write(reason[:600])
    except OSError:
        pass


def _shape(v: dict[str, Any]) -> tuple[int, int]:
    """Width and height as shown on screen: a phone's video is often stored lying down, and some
    have pixels that aren't square."""
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    try:
        a, b = (int(x) for x in str(v.get("sample_aspect_ratio") or "1:1").split(":"))
        if a > 0 and b > 0:
            w = round(w * a / b)
    except ValueError:
        pass
    turn = next((s["rotation"] for s in v.get("side_data_list") or [] if "rotation" in s), (v.get("tags") or {}).get("rotate") or 0)
    try:
        if abs(int(float(turn))) % 180 == 90:
            w, h = h, w
    except ValueError:
        pass
    return w, h


def _command(full: str, stream: int, d: dict[str, int], tall: bool, out: str) -> list[str]:
    w, h, rows = d["w"], d["h"], math.ceil(d["count"] / d["cols"])
    # a picture taller than a cell may be keeps its shape, with black at the sides
    size = (f"scale=iw*sar:ih,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2" if tall else f"scale={w}:{h}")
    # only the full pictures are read, which is quick; tpad repeats the last one for a video that has few of them
    vf = f"fps=1/{d['step']},{size},setsar=1,tpad=stop_mode=clone:stop={d['count']},tile={d['cols']}x{rows}"
    nice = ["nice", "-n", "10"] if shutil.which("nice") else []       # a movie being played comes first
    return [*nice, "ffmpeg", "-v", "error", "-nostdin", "-y", "-skip_frame", "nokey", *formats.MEDIA_ONLY, "-i", full, "-map", f"0:{stream}",
            "-vf", vf, "-frames:v", "1", "-an", "-sn", "-dn", "-pix_fmt", "yuvj420p", "-q:v", "3", "-f", "image2", "-update", "1", out]


def _same(full: str, before: os.stat_result) -> bool:
    try:
        now = os.stat(full)
    except OSError:
        return False
    return (now.st_mtime_ns, now.st_size) == (before.st_mtime_ns, before.st_size)


def make(item: dict[str, Any]) -> bool:
    """Make the sheet, unless it's there already. False when it can't be, or someone else is at it. A file
    that isn't there, or changes meanwhile, leaves nothing behind and isn't held against it."""
    full = os.path.join(config.DATA_ROOT, item["path"])
    try:
        before = os.stat(full)
    except OSError:
        return False
    sheet, note = paths(item)
    os.makedirs(DIR, exist_ok=True)
    lock = sheet + ".making"
    if not _take(lock):
        return False
    tmp = f"{sheet}.{secrets.token_hex(4)}.tmp"
    try:
        if _note(item):
            return True
        from . import player          # it imports this module
        found = player.probe(full)
        v = next((s for s in found.get("streams") or [] if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
        duration = float((found.get("format") or {}).get("duration") or 0)
        if not v or not duration:
            if _same(full, before):
                _failed(sheet, "That video couldn't be read")
            return False
        if not can(item, duration):
            return False
        w, h = _shape(v)
        d = layout(duration, w, h)
        tall = bool(w) and WIDTH * h / w > TALLEST
        r = subprocess.run(_command(full, int(v["index"]), d, tall, tmp + ".jpg"), capture_output=True, timeout=TAKES)
        if not _same(full, before):
            return False
        if r.returncode or not os.path.isfile(tmp + ".jpg"):
            _failed(sheet, r.stderr.decode("utf-8", "replace").strip()[-600:] or "No picture came out")
            return False
        with thumbs.Image.open(tmp + ".jpg") as im:
            im.save(tmp + ".webp", "WEBP", quality=80, method=4)
        with open(tmp + ".json", "w") as f:
            json.dump(d, f)
        if not _same(full, before):
            return False
        os.replace(tmp + ".webp", sheet)
        os.replace(tmp + ".json", note)          # last: a sheet without its note isn't ready
        _older(item["id"], sheet[:-5])
        return True
    except Exception as e:
        log.warning("no film strip of %s: %s: %s", item["path"], type(e).__name__, e)
        if _same(full, before):
            _failed(sheet, f"{type(e).__name__}: {e}")
        return False
    finally:
        for end in (".jpg", ".webp", ".json"):
            _gone(tmp + end)
        _gone(lock)


def _older(item_id: int, stem: str) -> None:
    """Sheets of the file as it was before."""
    for n in os.listdir(DIR):
        p = os.path.join(DIR, n)
        if n.startswith(f"{item_id}-") and n.endswith((".webp", ".json", ".none")) and ".tmp." not in n and (not p.startswith(stem + ".") or n.endswith(".none")):
            _gone(p)


def _drain() -> None:
    global _thread
    while True:
        with _lock:
            if not _waiting:
                _thread = None
                return
            sheet = next(reversed(_waiting))
            item = _waiting[sheet]          # stays listed while it's made, so asking again adds nothing
        try:
            make(item)
        except Exception as e:
            log.warning("no film strip of %s: %s", item["path"], e)
        finally:
            with _lock:
                _waiting.pop(sheet, None)


def ask(item: dict[str, Any]) -> dict[str, Any]:
    """The state; a video without a sheet gets one made behind this answer, one at a time."""
    global _thread
    now = state(item)
    if now["state"] != "none":
        return now
    sheet = paths(item)[0]
    failed = _age(sheet + ".none")
    if (failed is not None and failed < thumbs.NONE_FOR) or not os.path.isfile(os.path.join(config.DATA_ROOT, item["path"])):
        return now
    with _lock:
        if sheet not in _waiting:
            _waiting[sheet] = dict(item)
        if _thread is None:
            _thread = threading.Thread(target=_drain, name="strips", daemon=True)
            _thread.start()
    return _answer("making")


def sweep(conn: Any) -> int:
    """Clear the sheets of files that are gone from the index. A drive that's away keeps its rows there,
    and so its sheets. Returns how many sheets went."""
    try:
        names = os.listdir(DIR)
    except OSError:
        return 0
    ids = {int(head) for n in names if (head := n.split("-", 1)[0]).isdigit()}
    if not ids:
        return 0
    here = {r["id"] for r in conn.execute("SELECT id FROM items WHERE id = ANY(%s)", (list(ids),))}
    gone = 0
    for n in names:
        head = n.split("-", 1)[0]
        p = os.path.join(DIR, n)
        if head.isdigit() and int(head) not in here:
            gone += n.endswith(".webp")
            _gone(p)
        elif n.endswith((".tmp.jpg", ".tmp.webp", ".tmp.json")) and (_age(p) or 0) > STALE:     # left by a power cut
            _gone(p)
    return gone
