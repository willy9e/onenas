"""Sensitive photos and videos: nudity or sexual content, found by the vision model (the one that
reads scans) looking at each photo once, or at a frame of each video. Immich's own photos are
checked from Immich's preview of each. Marking one by hand (yes or no) always wins over the AI.

What each account sees is its own choice in Photos' options (prefs.py: photos.sensitive): shown,
blurred until tapped, or hidden from Photos, Map, Similar photos, Search and Browse. The owner can
lock "hidden" on another account; then this enforces it in the API too, thumbnails and files
included. Until a photo has been checked it counts as not sensitive.

SENSITIVE_CHECK (Settings → AI) turns the checking off. It needs the AI add-on.
"""
import json
import logging
import os
import re
import subprocess
from typing import Any

import requests
from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, formats, reading, tasks

log = logging.getLogger("onenas.sensitive")
router = APIRouter()
IMAGE_EXTS = tuple(sorted(config.PIL_IMAGE_EXT))
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".3gp", ".mts")
MAX_BYTES = 60 * 1024 * 1024


def judge(jpeg: bytes) -> bool:
    """Whether the AI add-on's vision model sees nudity or sexual content. Raises when it can't be reached."""
    a = reading.ai()
    if a is None:
        raise requests.ConnectionError("there's no AI")
    return parse(a.sensitive(jpeg))


def parse(text: str) -> bool:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
    except ValueError:
        d = {}
    return bool(d.get("nudity") is True or d.get("sexual") is True)


def _frame(path: str) -> bytes | None:
    """A frame from a few seconds into a video, as JPEG."""
    for at in ("3", "0"):
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", at, *formats.MEDIA_ONLY, "-i", path, "-frames:v", "1", "-vf", "scale='min(1024,iw)':-2",
                                "-f", "image2", "-c:v", "mjpeg", "pipe:1"], capture_output=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode == 0 and r.stdout:
            return r.stdout
    return None


def _jpeg(path: str, ext: str) -> bytes | None:
    try:
        if ext in VIDEO_EXTS:
            return _frame(path)
        imgs = reading.page_images(path, ext)
        return imgs[0] if imgs else None
    except Exception:
        return None


def _video(conn, path: str, marked: bool) -> int | None:
    """The number of a Live Photo's video: the short one of the same name beside it, which plays from the photo
    (routes/common._live_pairs) and is a file with a row of its own. It's the same scene with sound, so it's marked with
    the photo: by 'photo', as sensitive_by has it then, and what came with the photo goes with it again. None for any
    other file, and for a video marked sensitive beside a photo that isn't (`marked`): that one was marked by itself,
    and stays as it is."""
    from .routes.common import _live_pairs
    return _live_pairs(conn, [{"path": path, "sensitive": marked}])[0].get("live_id")


def _photo_is_marked(conn, video: int, path: str) -> bool:
    """Whether this is the video of a Live Photo that's marked sensitive (_video). `path` is its own or its photo's: they
    go by one name. It can be the half of two, the HEIC and a JPEG made of it: then one of them marked will do."""
    from .routes.common import LIVE_STILL, _live_pairs
    stem = os.path.splitext(path)[0]
    stills = conn.execute("SELECT path, sensitive FROM items WHERE path = ANY(%s) AND sensitive",
                          ([stem + e for low in LIVE_STILL for e in (low, low.upper())],)).fetchall()
    return any(r.get("live_id") == video for r in _live_pairs(conn, stills))


# What's still to be asked about: never looked at, or marked before another picture was saved over it. That one keeps
# its mark until it has been looked at (scanner.AGAIN). Status counts the same ones (tasks._waiting).
TODO = "(sensitive IS NULL OR sensitive_by IS NOT DISTINCT FROM 'changed')"


def _ask_again(conn) -> None:
    """Once: photos and videos that changed since they were first seen are asked about again. They used to keep the
    answer for what was there before, so an explicit picture saved over a harmless one stayed unmarked. (Since then
    the scanner sees to it when a file changes.) What a person said by hand stays, and what's on a locked drive isn't
    shown to the AI (scanner.note_locked_roads)."""
    from . import scanner
    if not db.get_state(conn, "sensitive_follows_edits"):
        conn.execute(f"""UPDATE items SET sensitive = CASE WHEN sensitive THEN true END, sensitive_by = CASE WHEN sensitive THEN 'changed' END
                         WHERE kind IN ('image', 'video') AND changed_at IS NOT NULL AND sensitive IS NOT NULL
                           AND sensitive_by IS DISTINCT FROM 'you' AND sensitive_by IS DISTINCT FROM 'changed'{scanner.unlocked_sql("path")}""")
        db.set_state(conn, "sensitive_follows_edits", "1")


def next_batch(conn, limit: int = 3) -> int:
    """Check a few photos and videos on the NAS, then a few of Immich's. Returns how many were checked."""
    if not config.SENSITIVE_CHECK or reading.ai() is None or db.get_state(conn, "ai_ok") == "0":
        return 0
    _ask_again(conn)
    done = 0
    from . import scanner
    rows = conn.execute(f"""SELECT id, path, ext, sensitive FROM items WHERE kind IN ('image', 'video') AND {TODO} AND status IN ('done', 'extracted')
                            AND lower(ext) = ANY(%s) AND size <= %s{scanner.reachable_sql(conn)} ORDER BY id DESC LIMIT %s""",
                        (list(IMAGE_EXTS + VIDEO_EXTS), MAX_BYTES, limit)).fetchall()
    for r in rows:
        tasks.note(r["path"])
        # A Live Photo's video isn't asked about once its photo is marked: one frame of it can look harmless
        if (r["ext"] or "").lower() in VIDEO_EXTS and _photo_is_marked(conn, r["id"], r["path"]):
            conn.execute("UPDATE items SET sensitive = true, sensitive_by = 'photo' WHERE id = %s AND sensitive_by IS DISTINCT FROM 'you'", (r["id"],))
            done += 1
            continue
        full = os.path.join(config.DATA_ROOT, r["path"])
        img = _jpeg(full, (r["ext"] or "").lower()) if os.path.isfile(full) else None
        if scanner.moved_on(conn, r):
            continue
        if img is None:         # one that was marked stays so: nothing says that it's harmless now
            conn.execute(f"UPDATE items SET sensitive = coalesce(sensitive, false), sensitive_by = 'unreadable' WHERE id = %s AND {TODO}", (r["id"],))
            continue
        try:
            flag = judge(img)
        except requests.RequestException as e:
            log.info("sensitive: couldn't reach the AI (%s)", e)
            return done
        said = conn.execute("UPDATE items SET sensitive = %s, sensitive_by = 'ai' WHERE id = %s AND sensitive_by IS DISTINCT FROM 'you'", (flag, r["id"]))
        video = _video(conn, r["path"], True) if (flag or r["sensitive"]) and said.rowcount else None
        if video and flag:      # looked at before its photo, or not yet: it goes with the photo, unless somebody said otherwise
            conn.execute("UPDATE items SET sensitive = true, sensitive_by = 'photo' WHERE id = %s AND sensitive_by IS DISTINCT FROM 'you'", (video,))
        elif video and not _photo_is_marked(conn, video, r["path"]):       # its photo's mark went: now it's asked about itself
            conn.execute("UPDATE items SET sensitive_by = 'changed' WHERE id = %s AND sensitive_by = 'photo'", (video,))
        done += 1
    return done + immich_batch(conn, max(0, limit - done))


def immich_batch(conn, limit: int) -> int:
    from .connectors import immich
    if not limit or not immich.enabled():
        return 0
    page = int(db.get_state(conn, "sensitive_page") or 1)
    done = 0
    for pg in ([1, page] if page > 1 else [1]):          # the newest first, then on through the library
        try:
            res = immich.timeline(pg, size=100)
        except Exception as e:
            log.info("sensitive: couldn't list Immich's photos (%s)", e)
            return done
        ids = [a["id"] for a in res["items"]]
        have = {r["asset_id"] for r in conn.execute("SELECT asset_id FROM immich_sensitive WHERE asset_id = ANY(%s)", (ids,))}
        todo = [a for a in res["items"] if a["id"] not in have]
        for a in todo[: limit - done]:
            try:
                data, _ = immich.thumbnail_sized(a["id"], "preview")
                flag = judge(data)
            except requests.RequestException as e:
                log.info("sensitive: %s", e)
                return done
            conn.execute("INSERT INTO immich_sensitive (asset_id, sensitive) VALUES (%s, %s) ON CONFLICT (asset_id) DO NOTHING", (a["id"], flag))
            done += 1
        if done >= limit:
            return done
        if pg == page and not todo:
            db.set_state(conn, "sensitive_page", str(res["next"] or 1))
    return done


# ---------------------------------------------------------------- what an account may see
def mode() -> str:
    from . import prefs
    return prefs.sensitive_mode()


def hiding() -> bool:
    return mode() == "hide"


def sql(alias: str = "") -> str:
    """ " AND NOT sensitive" for the account making this request, if it hides them."""
    return f" AND NOT coalesce({alias}sensitive, false)" if hiding() else ""


def immich_flags(conn, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    return {r["asset_id"] for r in conn.execute("SELECT asset_id FROM immich_sensitive WHERE asset_id = ANY(%s) AND sensitive", (ids,))}


def check_item(conn, item_id: int) -> None:
    """Refuse a sensitive file or thumbnail to an account that hides them."""
    if conn.execute("SELECT 1 FROM items WHERE id = %s AND sensitive", (item_id,)).fetchone() and hiding():
        raise HTTPException(404, "not found")


def made_to_hide(conn, who=None) -> bool:
    """The owner made this account (or `who`) hide them: for it, a sensitive file isn't there."""
    from . import prefs
    return prefs.locks_for(conn, who or accounts.current()).get("photos.sensitive") == "hide"


def check_details(conn, item_id: int) -> None:
    """Refuse what's known about a sensitive file (its name, folder, summary), and what's done with it by its number,
    to an account the owner made hide them. One that hides them by its own choice still gets it: it has the file's
    page open when it marks one, the iPhone app reads that page again then, and there the mark is taken back."""
    if made_to_hide(conn) and conn.execute("SELECT 1 FROM items WHERE id = %s AND sensitive", (item_id,)).fetchone():
        raise HTTPException(404, "not found")


def check_asset(conn, asset_id: str) -> None:
    if hiding() and immich_flags(conn, [asset_id]):
        raise HTTPException(404, "not found")


def mark_immich(conn, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Immich photos with their flag, minus the flagged ones for an account that hides them."""
    flags = immich_flags(conn, [a["id"] for a in items])
    for a in items:
        a["sensitive"] = a["id"] in flags
    return [a for a in items if not a["sensitive"]] if hiding() else items


# ---------------------------------------------------------------- API
def _may_unmark(conn, marked: bool) -> None:
    """An account the owner made hide these can't say one isn't sensitive after all, and so see it
    again: for that account it isn't there. One that hides them by its own choice may: it could as
    well change its option."""
    if marked and made_to_hide(conn):
        raise HTTPException(404, "not found")


@router.post("/api/items/{item_id}/sensitive")
def mark(item_id: int, request: Request, body: dict = Body(...)):
    on = bool(body.get("on"))
    with db.connect() as c:
        # Every check comes before the change: each statement is saved as it runs, so a refusal after it undoes nothing
        r = c.execute("SELECT path, sensitive FROM items WHERE id = %s", (item_id,)).fetchone()
        if not r:
            raise HTTPException(404, "No such file")
        accounts.check_path(r["path"])
        accounts.need("organize", r["path"])
        if not on:
            _may_unmark(c, bool(r["sensitive"]))
        # A Live Photo's video with it: only the still was marked, and its video stayed in Browse and in Search and
        # played, also for an account made to hide such pictures
        video = _video(c, r["path"], on or bool(r["sensitive"]))
        with c.transaction():
            c.execute("UPDATE items SET sensitive = %s, sensitive_by = 'you' WHERE id = %s", (on, item_id))
            if video and on:
                c.execute("UPDATE items SET sensitive = true, sensitive_by = 'photo' WHERE id = %s AND sensitive IS NOT TRUE", (video,))
            elif video and not _photo_is_marked(c, video, r["path"]):       # not while it's another photo's too, which is still marked
                # and not one that was marked by itself, before or since: that was said of the video
                c.execute("""UPDATE items SET sensitive = false, sensitive_by = 'you'
                             WHERE id = %s AND (sensitive IS NOT TRUE OR sensitive_by = 'photo')""", (video,))
    activity.log("settings", f"Marked {r['path']} as {'sensitive' if on else 'not sensitive'}", request)
    return {"ok": True, "sensitive": on}


@router.post("/api/immich/asset/{asset_id}/sensitive")
def mark_asset(asset_id: str, body: dict = Body(...)):
    from .connectors import immich
    if not immich.valid_id(asset_id):
        raise HTTPException(404)
    with db.connect() as c:
        if not body.get("on"):
            _may_unmark(c, bool(immich_flags(c, [asset_id])))
        c.execute("""INSERT INTO immich_sensitive (asset_id, sensitive, by) VALUES (%s, %s, 'you')
                     ON CONFLICT (asset_id) DO UPDATE SET sensitive = EXCLUDED.sensitive, by = 'you', at = now()""", (asset_id, bool(body.get("on"))))
    return {"ok": True, "sensitive": bool(body.get("on"))}


@router.get("/api/sensitive")
def status():
    """How far the checking has got (Photos' options)."""
    if not accounts.runs_it():
        raise HTTPException(403)
    with db.connect() as c:
        r = c.execute(f"""SELECT count(*) FILTER (WHERE NOT {TODO}) AS checked, count(*) AS total, count(*) FILTER (WHERE sensitive) AS flagged
                          FROM items WHERE kind IN ('image', 'video')""").fetchone()
        im = c.execute("SELECT count(*) AS checked, count(*) FILTER (WHERE sensitive) AS flagged FROM immich_sensitive").fetchone()
    return {"on": config.SENSITIVE_CHECK, "nas_checked": r["checked"], "nas_total": r["total"], "nas_flagged": r["flagged"],
            "immich_checked": im["checked"], "immich_flagged": im["flagged"]}
