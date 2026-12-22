"""Playing movies and shows in the browser (the Library's player, web/src/player.ts).

Browsers play MP4 and WebM with the usual codecs as they are (/api/file). For the rest, ffmpeg turns
the file into HLS as you watch, starting from where you are: a video track browsers know (H.264) is
copied as it is, which is easy on the NAS; anything else is converted, which takes a lot of
processor. Each viewing is a "session": one ffmpeg, one folder of short pieces in the cache. It's
stopped and cleared when nobody has asked for a piece for a while. Skipping outside what's ready
starts a new session from there.

Subtitles: .srt and .vtt files beside the video, and text tracks inside it, as WebVTT.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse, Response

from . import config, db, library

log = logging.getLogger("onenas.player")
router = APIRouter()
DIR = os.path.join(config.env("CACHE_DIR", "/cache"), "hls")
SUBS = os.path.join(config.env("CACHE_DIR", "/cache"), "subs")
IDLE = 90                 # no piece asked for in this long while playing: gone
IDLE_PAUSED = 20 * 60     # the page says it's paused
MOST = 3                  # at once: each converts video
TEXT_SUBS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text"}
KEEP_FREE = 2 << 30
_sessions: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()
_loop = False


def probe(full: str) -> dict[str, Any]:
    try:
        r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", "-show_chapters", full],
                           capture_output=True, timeout=40)
        return json.loads(r.stdout or b"{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def _lang(s: dict[str, Any]) -> str:
    t = s.get("tags") or {}
    return str(t.get("language") or t.get("LANGUAGE") or "")[:8]


def _side_subs(path: str) -> list[dict[str, str]]:
    folder, stem = os.path.split(os.path.join(config.DATA_ROOT, path))
    stem = os.path.splitext(stem)[0]
    out: list[dict[str, str]] = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        b, e = os.path.splitext(n)
        if e.lower() in (".srt", ".vtt") and (b == stem or b.startswith(stem + ".")):
            out.append({"file": n, "label": b[len(stem):].strip(".") or "Subtitles"})
    return out


@router.get("/api/play/{item_id}")
def info(item_id: int):
    """What's in the file, so the page can tell whether this browser plays it as it is."""
    with db.connect() as c:
        it = library._file(c, item_id)
    if it["kind"] not in ("video", "audio"):
        raise HTTPException(400, "That isn't something to play")
    d = probe(os.path.join(config.DATA_ROOT, it["path"]))
    st = d.get("streams") or []
    v = next((s for s in st if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    auds = [s for s in st if s.get("codec_type") == "audio"]
    subs = [{"id": f"f{i}", "label": x["label"], "lang": x["label"][:2].lower()} for i, x in enumerate(_side_subs(it["path"]))]
    subs += [{"id": f"s{s['index']}", "label": (s.get("tags") or {}).get("title") or _lang(s) or f"Track {s['index']}", "lang": _lang(s)}
             for s in st if s.get("codec_type") == "subtitle" and s.get("codec_name") in TEXT_SUBS]
    fmt = d.get("format") or {}
    return {
        "id": item_id, "name": it["name"], "ext": it["ext"], "kind": it["kind"], "duration": float(fmt.get("duration") or 0) or None,
        "video": {"codec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"), "deep": "10" in str(v.get("pix_fmt") or ""),
                  "profile": v.get("profile")} if v else None,
        "audio": [{"id": s["index"], "codec": s.get("codec_name"), "channels": s.get("channels"), "lang": _lang(s),
                   "label": (s.get("tags") or {}).get("title") or _lang(s) or f"Track {i + 1}", "first": i == 0} for i, s in enumerate(auds)],
        "subs": subs, "copyable": _copyable(v),
        "chapters": [{"at": float(x.get("start_time") or 0), "label": str((x.get("tags") or {}).get("title") or f"Chapter {i + 1}")[:120]}
                     for i, x in enumerate((d.get("chapters") or [])[:500])]}


def _copyable(v: dict[str, Any] | None) -> bool:
    """A video track every browser plays, so it only needs a new wrapper."""
    return bool(v and v.get("codec_name") == "h264" and str(v.get("pix_fmt") or "") in ("yuv420p", "yuvj420p"))


# ---------------------------------------------------------------- sessions
def _args(full: str, start: float, height: int, audio: int | None, d: dict[str, Any]) -> tuple[list[str], str, float]:
    v = next((s for s in d.get("streams") or [] if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    auds = [s for s in d.get("streams") or [] if s.get("codec_type") == "audio"]
    a = next((s for s in auds if s["index"] == audio), auds[0] if auds else None)
    if not v:
        raise HTTPException(400, "There's no video in that file")
    copy = _copyable(v) and not height
    if copy:
        start = _keyframe(full, int(v["index"]), start)
    out = ["-map", f"0:{v['index']}"] + (["-map", f"0:{a['index']}"] if a else [])
    if copy:
        out += ["-c:v", "copy", "-bsf:v", "h264_mp4toannexb"]
    else:
        h = min(height or 1080, int(v.get("height") or 1080))
        out += ["-vf", f"scale=-2:{h // 2 * 2},format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-maxrate", {480: "2M", 720: "4M"}.get(h, "8M"),
                "-bufsize", "12M", "-force_key_frames", "expr:gte(t,n_forced*4)", "-sc_threshold", "0"]
    if a:
        same = a.get("codec_name") == "aac" and int(a.get("channels") or 2) <= 2
        out += ["-c:a", "copy"] if same else ["-c:a", "aac", "-ac", "2", "-b:a", "192k"]
    return ["-ss", f"{start + (0.01 if copy and start else 0):.3f}", "-i", full, *out, "-sn", "-dn", "-map_metadata", "-1"], "copy" if copy else "convert", start


def _keyframe(full: str, stream: int, at: float) -> float:
    """The full picture at or just before `at`: a copied video can only start on one. Starting there
    on purpose keeps the clock and the subtitles right."""
    if at <= 0:
        return 0.0
    try:
        r = subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", str(stream), "-read_intervals", f"{at:.3f}%+#1", "-show_entries", "packet=pts_time",
                            "-of", "csv=p=0", full], capture_output=True, timeout=20)
        t = float(r.stdout.decode().split("\n")[0].strip(", ") or at)
        return max(0.0, t) if t <= at + 1 else at
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return at


def _stop(sid: str) -> None:
    s = _sessions.pop(sid, None)
    if not s:
        return
    p = s["proc"]
    if p.poll() is None:
        p.kill()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            pass
    shutil.rmtree(s["dir"], ignore_errors=True)


def _sweep() -> None:
    while True:
        time.sleep(10)
        now = time.time()
        with _lock:
            for sid, s in list(_sessions.items()):
                if now - s["seen"] > (IDLE_PAUSED if s["paused"] else IDLE):
                    _stop(sid)


def _start_loop() -> None:
    global _loop
    if not _loop:
        _loop = True
        shutil.rmtree(DIR, ignore_errors=True)            # left over from before a restart
        threading.Thread(target=_sweep, name="player", daemon=True).start()


@router.post("/api/play/{item_id}/start")
def start(item_id: int, body: dict = Body(default={})):
    """Begin a session at `at` seconds. {height: 720} converts to a smaller size (for a slow connection)."""
    try:
        at, height = max(0.0, float(body.get("at") or 0)), int(body.get("height") or 0)
        audio = int(body["audio"]) if body.get("audio") is not None else None
    except (TypeError, ValueError):
        raise HTTPException(400, "bad start")
    if height not in (0, 480, 720, 1080):
        raise HTTPException(400, "Pick 480, 720 or 1080")
    who = library.me()
    with db.connect() as c:
        it = library._file(c, item_id)
    if it["kind"] != "video":
        raise HTTPException(400, "That isn't a video")
    full = os.path.join(config.DATA_ROOT, it["path"])
    if not os.path.isfile(full):
        raise HTTPException(404, "That file isn't there any more")
    args, how, at = _args(full, at, height, audio, probe(full))
    with _lock:
        _start_loop()
        for sid, s in list(_sessions.items()):       # skipping, or another tab of yours on the same video
            if s["who"] == who and (s["item"] == item_id or sid == body.get("replaces")):
                _stop(sid)
        if len(_sessions) >= MOST:
            raise HTTPException(503, "Three videos are being converted already. Stop one first.")
        os.makedirs(DIR, exist_ok=True)
        if shutil.disk_usage(DIR).free < KEEP_FREE:
            raise HTTPException(507, "The NAS is too full to convert a video")
        sid = secrets.token_urlsafe(12)
        d = os.path.join(DIR, sid)
        os.makedirs(d)
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-readrate", "8" if how == "copy" else "4", *args, "-f", "hls", "-hls_time", "4", "-hls_playlist_type", "event",
               "-hls_segment_type", "mpegts", "-hls_flags", "temp_file+independent_segments", "-hls_segment_filename", os.path.join(d, "%05d.ts"), os.path.join(d, "list.m3u8")]
        with open(os.path.join(d, "log.txt"), "wb") as err:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
        _sessions[sid] = {"proc": proc, "dir": d, "item": item_id, "who": who, "seen": time.time(), "paused": False}
    # answer once there's something to play
    end = time.time() + 45
    while time.time() < end:
        if os.path.exists(os.path.join(d, "list.m3u8")):
            return {"session": sid, "url": f"/api/play/s/{sid}/list.m3u8", "at": at, "how": how}
        if proc.poll() is not None:
            break
        time.sleep(0.15)
    try:
        with open(os.path.join(d, "log.txt"), errors="replace") as f:
            why = f.read()[-300:]
    except OSError:
        why = ""
    log.warning("couldn't play %s: %s", it["path"], why)
    with _lock:
        _stop(sid)
    raise HTTPException(500, "This NAS couldn't convert that video. Download it to watch it in another app.")


def _mine(sid: str) -> dict[str, Any]:
    s = _sessions.get(sid)
    if not s or s["who"] != library.me():
        raise HTTPException(404, "That viewing has ended")
    s["seen"] = time.time()
    return s


@router.get("/api/play/s/{sid}/{name}")
def piece(sid: str, name: str):
    s = _mine(sid)
    if not re.fullmatch(r"list\.m3u8|\d{5}\.ts", name):
        raise HTTPException(404)
    p = os.path.join(s["dir"], name)
    if not os.path.exists(p):
        raise HTTPException(404)
    if name.endswith(".m3u8"):
        with open(p) as f:
            return Response(f.read(), media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})
    return FileResponse(p, media_type="video/mp2t", headers={"Cache-Control": "no-store"})


@router.post("/api/play/s/{sid}")
def beat(sid: str, body: dict = Body(default={})):
    """The page says it's paused (kept longer), or done (cleared now)."""
    s = _mine(sid)
    s["paused"] = bool(body.get("paused"))
    if body.get("stop"):
        with _lock:
            _stop(sid)
    return {"ok": True}


# ---------------------------------------------------------------- subtitles
def _vtt(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    if text.lstrip().startswith("WEBVTT"):
        return text
    return "WEBVTT\n\n" + re.sub(r"(\d{1,2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", text)


def _shift(vtt: str, by: float) -> str:
    """Move every cue `by` seconds earlier (a session that starts partway counts from 0)."""
    def ts(m: re.Match[str]) -> str:
        t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) - by
        return "%02d:%02d:%06.3f" % (max(0, t) // 3600, max(0, t) % 3600 // 60, max(0, t) % 60)
    out = []
    for block in vtt.split("\n\n"):
        if "-->" in block:
            end = re.search(r"-->\s*(?:(\d+):)?(\d{2}):(\d{2}\.\d{3})", block)
            if end and int(end.group(1) or 0) * 3600 + int(end.group(2)) * 60 + float(end.group(3)) <= by:
                continue
            head, sep, rest = block.partition("-->")
            line, nl, tail = rest.partition("\n")
            rx = r"(?:(\d+):)?(\d{2}):(\d{2}\.\d{3})"
            block = re.sub(rx, ts, head) + sep + re.sub(rx, ts, line) + nl + tail
        out.append(block)
    return "\n\n".join(out)


@router.get("/api/play/{item_id}/subs/{sub}")
def subs(item_id: int, sub: str, by: float = Query(0, ge=0)):
    with db.connect() as c:
        it = library._file(c, item_id)
    full = os.path.join(config.DATA_ROOT, it["path"])
    if re.fullmatch(r"f\d{1,3}", sub):
        side = _side_subs(it["path"])
        if int(sub[1:]) >= len(side):
            raise HTTPException(404)
        with open(os.path.join(os.path.dirname(full), side[int(sub[1:])]["file"]), "rb") as f:
            raw = f.read(20_000_000)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", "replace")
        text = _vtt(text)
    elif re.fullmatch(r"s\d{1,3}", sub):
        os.makedirs(SUBS, exist_ok=True)
        p = os.path.join(SUBS, f"{item_id}-{int(it['mtime'].timestamp())}-{sub}.vtt")
        if not os.path.exists(p):
            tmp = p + ".tmp"            # reads the whole file once, so a long movie takes a little
            r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", full, "-map", f"0:{int(sub[1:])}", "-f", "webvtt", tmp], capture_output=True, timeout=900)
            if r.returncode or not os.path.exists(tmp):
                raise HTTPException(500, "Those subtitles couldn't be read")
            os.replace(tmp, p)
        with open(p, encoding="utf-8", errors="replace") as f:
            text = _vtt(f.read())
    else:
        raise HTTPException(404)
    return Response(_shift(text, by) if by else text, media_type="text/vtt; charset=utf-8", headers={"Cache-Control": "private, max-age=600"})
