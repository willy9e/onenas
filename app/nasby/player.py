"""Playing movies and shows in the browser (the Library's player, web/src/player.ts).

Browsers play MP4 and WebM with the usual codecs as they are (/api/file). For the rest, ffmpeg turns
the file into HLS as you watch, starting from where you are: a video track browsers know (H.264) is
copied as it is, which is easy on the NAS; anything else is converted, on the NAS's graphics chip
when it has one that works (hw()), or else on the processor. Each viewing is a "session": one ffmpeg, one folder of short pieces in the cache. It's
stopped and cleared when nobody has asked for a piece for a while. Skipping outside what's ready
starts a new session from there. A DVD's movie lies in pieces, which play as one (dvd.py).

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

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response

from . import config, db, delivery, dvd, formats, library, strips

log = logging.getLogger("nasby.player")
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
        r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", "-show_chapters", *formats.MEDIA_ONLY, full],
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
    d = probe(dvd.source(os.path.join(config.DATA_ROOT, it["path"])))
    st = d.get("streams") or []
    v = next((s for s in st if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    auds = [s for s in st if s.get("codec_type") == "audio"]
    subs = [{"id": f"f{i}", "label": x["label"], "lang": x["label"][:2].lower()} for i, x in enumerate(_side_subs(it["path"]))]
    subs += [{"id": f"s{s['index']}", "label": (s.get("tags") or {}).get("title") or _lang(s) or f"Track {s['index']}", "lang": _lang(s)}
             for s in st if s.get("codec_type") == "subtitle" and s.get("codec_name") in TEXT_SUBS]
    duration = _duration(it, d)
    return {
        "id": item_id, "name": it["name"], "ext": it["ext"], "kind": it["kind"], "duration": duration, "strip": strips.can(it, duration),
        "video": {"codec": v.get("codec_name"), "width": v.get("width"), "height": v.get("height"), "deep": "10" in str(v.get("pix_fmt") or ""),
                  "profile": v.get("profile")} if v else None,
        "audio": [{"id": s["index"], "codec": s.get("codec_name"), "channels": s.get("channels"), "lang": _lang(s),
                   "label": (s.get("tags") or {}).get("title") or _lang(s) or f"Track {i + 1}", "first": i == 0} for i, s in enumerate(auds)],
        "subs": subs, "copyable": _copyable(v), "most": most(),
        "chapters": [{"at": float(x.get("start_time") or 0), "label": str((x.get("tags") or {}).get("title") or f"Chapter {i + 1}")[:120]}
                     for i, x in enumerate((d.get("chapters") or [])[:500])]}


def _duration(it: dict[str, Any], d: dict[str, Any]) -> float | None:
    return dvd.length(it["path"]) or float((d.get("format") or {}).get("duration") or 0) or None


# ---------------------------------------------------------------- film strip (strips.py)
@router.get("/api/play/{item_id}/strip")
def strip(item_id: int):
    """The note on a video's film strip. One that has none is made now; the page asks again."""
    with db.connect() as c:
        it = library._file(c, item_id)
    now = strips.state(it)
    if now["state"] == "ready":
        return now
    if it["kind"] == "video" and strips.can(it, _duration(it, probe(os.path.join(config.DATA_ROOT, it["path"])))):
        return strips.ask(it)
    return now


@router.get("/api/play/{item_id}/strip.webp")
def strip_picture(item_id: int, request: Request):
    with db.connect() as c:
        it = library._file(c, item_id)
    if strips.state(it)["state"] != "ready":
        raise HTTPException(404, "There's no film strip for that")
    r = delivery.file_reply(request, strips.paths(it)[0], media_type="image/webp")
    r.headers["cache-control"] = "private, no-store"          # gone from the browser with the page
    return r


def _copyable(v: dict[str, Any] | None) -> bool:
    """A video track every browser plays, so it only needs a new wrapper."""
    return bool(v and v.get("codec_name") == "h264" and str(v.get("pix_fmt") or "") in ("yuv420p", "yuvj420p"))


# ---------------------------------------------------------------- sessions
DRI = "/dev/dri"
_hw: dict[str, Any] = {}
_hw_lock = threading.Lock()
_hw_bad: set[tuple[Any, ...]] = set()          # kinds of video the graphics chip couldn't do


def _hw_rate(mode: str, mbps: float) -> list[str]:
    """Quality settings for h264_vaapi. Which ones a chip takes differs, so hw() tries them."""
    low = ["-low_power", "1"] if "low" in mode else []
    return ["-c:v", "h264_vaapi", *low, *(["-rc_mode", "CQP", "-qp", "23"] if "cqp" in mode else
                                         ["-rc_mode", "VBR", "-b:v", f"{mbps:g}M", "-maxrate", f"{mbps * 1.5:g}M"])]


def _hw_in(dev: str) -> list[str]:
    return ["-init_hw_device", f"vaapi=va:{dev}", "-filter_hw_device", "va"]


def hw(fresh: bool = False) -> dict[str, Any]:
    """Whether the NAS's graphics chip (Intel or AMD, through VAAPI) can convert video: state is ok,
    off (in Settings), none (no chip), denied (no permission) or failed, with what ffmpeg said."""
    if not config.VIDEO_HW:
        return {"state": "off", "device": None, "mode": None, "said": ""}
    with _hw_lock:
        if not fresh and _hw and (_hw["state"] == "ok" or time.time() - _hw["at"] < 3600):
            return _hw
        try:
            nodes = sorted(n for n in os.listdir(DRI) if n.startswith("renderD"))
        except OSError:
            nodes = []
        out: dict[str, Any] = {"state": "none", "device": None, "mode": None, "said": "", "at": time.time()}
        for n in nodes:
            dev = os.path.join(DRI, n)
            if not os.access(dev, os.R_OK | os.W_OK):
                out.update(state="denied", device=dev, said=f"group {os.stat(dev).st_gid}")
                continue
            for mode in ("vbr", "vbr low", "cqp", "cqp low"):
                try:
                    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *_hw_in(dev), "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=0.5",
                                        "-vf", "format=nv12,hwupload", *_hw_rate(mode, 4), "-f", "null", "-"], capture_output=True, timeout=20)
                except (OSError, subprocess.TimeoutExpired) as e:
                    out.update(state="failed", device=dev, said=type(e).__name__)
                    break
                if r.returncode == 0:
                    out.update(state="ok", device=dev, mode=mode, said="")
                    break
                out.update(state="failed", device=dev, said=r.stderr.decode("utf-8", "replace").strip()[-300:])
            if out["state"] == "ok":
                break
        _hw.clear()
        _hw.update(out)
        return _hw


def most() -> int:
    """How tall a converted video may be: 4K only with the graphics chip."""
    return 2160 if hw()["state"] == "ok" else 1080


# HDR (4K movies mostly) looks gray and washed out on an ordinary screen unless its colors are fitted
_TONEMAP = "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"


def _plans(full: str, start: float, height: int, audio: int | None, d: dict[str, Any]) -> tuple[list[dict[str, Any]], str, float]:
    """ffmpeg's arguments for playing from `start`: the best way first, then what to try if it fails."""
    v = next((s for s in d.get("streams") or [] if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    auds = [s for s in d.get("streams") or [] if s.get("codec_type") == "audio"]
    a = next((s for s in auds if s["index"] == audio), auds[0] if auds else None)
    if not v:
        raise HTTPException(400, "There's no video in that file")
    maps = ["-map", f"0:{v['index']}"] + (["-map", f"0:{a['index']}"] if a else [])
    end: list[str] = []
    if a:
        same = a.get("codec_name") == "aac" and int(a.get("channels") or 2) <= 2
        end += ["-c:a", "copy"] if same else ["-c:a", "aac", "-ac", "2", "-b:a", "192k"]
    end += ["-sn", "-dn", "-map_metadata", "-1"]
    if _copyable(v) and not height:
        start = _keyframe(full, int(v["index"]), start)
        return [{"args": ["-ss", f"{start + (0.01 if start else 0):.3f}", *formats.MEDIA_ONLY, "-i", full, *maps, "-c:v", "copy", "-bsf:v", "h264_mp4toannexb", *end], "key": None}], "copy", start
    src = int(v.get("height") or 1080)
    chip = hw()
    limit = most()
    h = min(height or limit, src, limit) // 2 * 2
    hdr = str(v.get("color_transfer") or "") in ("smpte2084", "arib-std-b67")
    seek = ["-ss", f"{start:.3f}", *formats.MEDIA_ONLY, "-i", full, *maps]
    keys = ["-force_key_frames", "expr:gte(t,n_forced*4)"]
    plans: list[dict[str, Any]] = []
    kind = (v.get("codec_name"), v.get("pix_fmt"))
    if chip["state"] == "ok":
        pre = [*_hw_in(chip["device"]), "-hwaccel", "vaapi", "-hwaccel_device", "va", "-hwaccel_output_format", "vaapi"]
        rate = _hw_rate(chip["mode"], {480: 2, 720: 4, 1080: 8}.get(h, 8 if h < 1080 else 20))
        # "a|vaapi,hwupload": works whether the chip could read this kind of video or the processor had to
        ways = ([("map", f"format=p010|vaapi,hwupload,scale_vaapi=w=-2:h={h}:format=p010,tonemap_vaapi=format=nv12:t=bt709:m=bt709:p=bt709"),
                 ("mix", f"format=p010|vaapi,hwupload,scale_vaapi=w=-2:h={min(h, 1080)}:format=p010,hwdownload,format=p010,{_TONEMAP},format=nv12,hwupload")] if hdr
                else [("chip", f"format=nv12|p010|vaapi,hwupload,scale_vaapi=w=-2:h={h}:format=nv12")])
        for way, vf in ways:
            if (way, *kind) not in _hw_bad:
                plans.append({"args": [*pre, *seek, "-vf", vf, *rate, *keys, "-g", "250", *end], "key": (way, *kind)})
    h = min(h, 1080)
    vf = f"scale=-2:{h}," + (f"{_TONEMAP}," if hdr else "") + "format=yuv420p"
    plans.append({"args": [*seek, "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-maxrate", {480: "2M", 720: "4M"}.get(h, "8M"),
                           "-bufsize", "12M", *keys, "-sc_threshold", "0", *end], "key": None})
    return plans, "convert", start


def _keyframe(full: str, stream: int, at: float) -> float:
    """The full picture at or just before `at`: a copied video can only start on one. Starting there
    on purpose keeps the clock and the subtitles right."""
    if at <= 0:
        return 0.0
    try:
        r = subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", str(stream), "-read_intervals", f"{at:.3f}%+#1", "-show_entries", "packet=pts_time",
                            "-of", "csv=p=0", *formats.MEDIA_ONLY, full], capture_output=True, timeout=20)
        t = float(r.stdout.decode().split("\n")[0].strip(", ") or at)
        return max(0.0, t) if t <= at + 1 else at
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return at


def _stop(sid: str) -> None:
    s = _sessions.pop(sid, None)
    if not s:
        return
    p = s["proc"]
    if p and p.poll() is None:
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
    if height not in (0, 480, 720, 1080, 2160):
        raise HTTPException(400, "Pick 480, 720, 1080 or 2160")
    who = library.me()
    with db.connect() as c:
        it = library._file(c, item_id)
    if it["kind"] != "video":
        raise HTTPException(400, "That isn't a video")
    full = os.path.join(config.DATA_ROOT, it["path"])
    if not os.path.isfile(full):
        raise HTTPException(404, "That file isn't there any more")
    full = dvd.source(full)
    plans, how, at = _plans(full, at, height, audio, probe(full))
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
        _sessions[sid] = {"proc": None, "dir": d, "item": item_id, "who": who, "seen": time.time(), "paused": False}
    why = ""
    for plan in plans:
        with _lock:
            if sid not in _sessions:                      # skipped again, or closed, while this one was starting
                raise HTTPException(404, "That viewing has ended")
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
            proc = _sessions[sid]["proc"] = _launch(d, plan["args"], how)
        # answer once there's something to play
        end = time.time() + (20 if plan["key"] else 45)
        while time.time() < end:
            if os.path.exists(os.path.join(d, "list.m3u8")):
                return {"session": sid, "url": f"/api/play/s/{sid}/list.m3u8", "at": at, "how": how}
            if proc.poll() is not None:
                break
            time.sleep(0.15)
        why = _why(d)
        if proc.poll() is None:
            proc.kill()
            proc.wait(5)
        if plan["key"] and sid in _sessions:              # the graphics chip can't do this kind: don't try again
            _hw_bad.add(plan["key"])
            log.info("the graphics chip couldn't convert %s (%s): %s", it["path"], plan["key"], why)
    log.warning("couldn't play %s: %s", it["path"], why)
    with _lock:
        _stop(sid)
    raise HTTPException(500, "This NAS couldn't convert that video. Download it to watch it in another app.")


def _launch(d: str, args: list[str], how: str) -> subprocess.Popen:
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-readrate", "8" if how == "copy" else "4", *args, "-f", "hls", "-hls_time", "4", "-hls_playlist_type", "event",
           "-hls_segment_type", "mpegts", "-hls_flags", "temp_file+independent_segments", "-hls_segment_filename", os.path.join(d, "%05d.ts"), os.path.join(d, "list.m3u8")]
    with open(os.path.join(d, "log.txt"), "wb") as err:
        return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)


def _why(d: str) -> str:
    try:
        with open(os.path.join(d, "log.txt"), errors="replace") as f:
            return f.read()[-300:]
    except OSError:
        return ""


def speed_test() -> dict[str, float | None]:
    """How many times faster than playing this NAS converts 1080p: {"cpu": 2.4, "chip": 9.1}. A few seconds."""
    import tempfile
    out: dict[str, float | None] = {"cpu": None, "chip": None}
    with tempfile.TemporaryDirectory() as t:
        clip, secs = os.path.join(t, "clip.mkv"), 4
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", f"testsrc2=s=1920x1080:r=24:d={secs},noise=alls=10:allf=t", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", "-b:v", "12M", clip], check=True, capture_output=True, timeout=120)
        chip = hw()
        runs = {"cpu": ["-i", clip, "-vf", "scale=-2:1080,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]}
        if chip["state"] == "ok":
            runs["chip"] = [*_hw_in(chip["device"]), "-hwaccel", "vaapi", "-hwaccel_device", "va", "-hwaccel_output_format", "vaapi", "-i", clip,
                            "-vf", "format=nv12|vaapi,hwupload,scale_vaapi=w=-2:h=1080:format=nv12", *_hw_rate(chip["mode"], 8)]
        for k, a in runs.items():
            at = time.time()
            r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *a, "-f", "null", "-"], capture_output=True, timeout=180)
            if r.returncode == 0:
                out[k] = round(secs / max(0.01, time.time() - at), 1)
    return out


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


_reading: dict[str, threading.Lock] = {}


def _read_tracks(full: str, stem: str, want: int) -> bool:
    """Every text track in the file as WebVTT, in one pass. It reads the whole file, which takes minutes on a long
    movie, so a second language shouldn't take them again. If one track spoils that, the one asked for is read alone.
    False when that one couldn't be had."""
    texts = [int(x["index"]) for x in probe(full).get("streams") or [] if x.get("codec_type") == "subtitle" and x.get("codec_name") in TEXT_SUBS]
    todo = [i for i in texts if i == want or not os.path.exists(f"{stem}-s{i}.vtt")]
    for group in ([todo] if want in todo and len(todo) > 1 else []) + [[want]]:
        tag = secrets.token_hex(4)      # its own files: another process may be reading the same movie
        tmp = {i: f"{stem}-s{i}.{tag}.tmp" for i in group}
        outs = [a for i in group for a in ("-map", f"0:{i}", "-f", "webvtt", tmp[i])]
        try:
            ok = not subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *formats.MEDIA_ONLY, "-i", full, *outs], capture_output=True, timeout=900).returncode
            late = False
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, late = False, isinstance(e, subprocess.TimeoutExpired)
        for i in group:
            try:
                if ok:
                    os.replace(tmp[i], f"{stem}-s{i}.vtt")
                else:
                    os.remove(tmp[i])
            except OSError:
                pass
        if os.path.exists(f"{stem}-s{want}.vtt"):
            return True
        if late:                        # the file is too slow to read today: a second try would take as long
            return False
    return False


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
        stem = os.path.join(SUBS, f"{item_id}-{int(it['mtime'].timestamp())}")
        p = f"{stem}-{sub}.vtt"
        if not os.path.exists(p):
            with _lock:
                one = _reading.setdefault(stem, threading.Lock())
            with one:                   # a second asker waits for the first one's read, and finds it done
                if not os.path.exists(p) and not _read_tracks(full, stem, int(sub[1:])):
                    raise HTTPException(500, "Those subtitles couldn't be read")
        with open(p, encoding="utf-8", errors="replace") as f:
            text = _vtt(f.read())
    else:
        raise HTTPException(404)
    return Response(_shift(text, by) if by else text, media_type="text/vtt; charset=utf-8", headers={"Cache-Control": "private, max-age=600"})
