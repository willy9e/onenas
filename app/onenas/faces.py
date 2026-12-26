"""People: the faces in the NAS's photos, grouped by person, without Immich.

The worker looks at each photo once (next_batch): YuNet finds the faces and SFace turns each one
into 128 numbers that are close together for the same person (OpenCV Zoo models, baked into the
image: get_models.py). A new face joins the person whose faces it's closest to, if it's close
enough; two close faces with no person yet start one. People get a name when someone names them
on the People page, and can be merged, split one face at a time, or hidden.

Nothing leaves the NAS: the models run here, on the CPU, a few photos at a time while nobody is
using the page (background.py).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse

from . import accounts, config, db, organize, sensitive, tasks
from .routes.common import _id, _live_pairs

log = logging.getLogger("onenas.faces")
router = APIRouter()

MODELS = os.environ.get("FACE_MODELS", "/app/models")
DETECT = "face_detection_yunet_2023mar.onnx"
RECOGNIZE = "face_recognition_sface_2021dec.onnx"
MAX_SIDE = 1280            # photos are looked at this size (faces smaller than ~1/40 of it are skipped)
MIN_FACE = 36              # pixels, at MAX_SIDE
MIN_SCORE = 0.86           # how sure YuNet must be it's a face
SAME = 0.55                # cosine distance under which two faces are taken as the same person
JOIN = 0.50                # stricter, for two faces that start a new person together
BATCH = 12
SHOW_AT = 3                # a person shows on the People page once they're in this many photos

_lock = threading.Lock()
_models: Any = None


def available() -> bool:
    return os.path.isfile(os.path.join(MODELS, DETECT)) and os.path.isfile(os.path.join(MODELS, RECOGNIZE))


_used = 0.0


def rest() -> None:
    """Give the models' memory back when no face was looked for in ten minutes."""
    global _models
    with _lock:
        if _models is not None and time.time() - _used > 600:
            _models = None


def _load():
    global _models, _used
    with _lock:
        _used = time.time()
        if _models is None:
            import cv2
            det = cv2.FaceDetectorYN.create(os.path.join(MODELS, DETECT), "", (320, 320), MIN_SCORE, 0.3, 50)
            rec = cv2.FaceRecognizerSF.create(os.path.join(MODELS, RECOGNIZE), "")
            _models = (det, rec)
        return _models


def _open(path: str):
    """The photo, upright and at most MAX_SIDE across, as an OpenCV (BGR) array; None if unreadable."""
    import numpy as np
    from PIL import Image, ImageOps
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except Exception:
        pass
    try:
        with Image.open(path) as src:
            src.draft("RGB", (MAX_SIDE, MAX_SIDE))
            im = ImageOps.exif_transpose(src).convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            return np.asarray(im)[:, :, ::-1].copy()
    except Exception:
        return None


def detect(img) -> list[dict[str, Any]]:
    """Faces in an image: each {"box": [x, y, w, h] as fractions of the image, "score", "vec"}."""
    import numpy as np
    det, rec = _load()
    h, w = img.shape[:2]
    with _lock:
        det.setInputSize((w, h))
        _, found = det.detect(img)
        out = []
        for f in (found if found is not None else []):
            x, y, fw, fh, score = float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])
            if fw < MIN_FACE or fh < MIN_FACE or score < MIN_SCORE:
                continue
            crop = rec.alignCrop(img, f)
            v = rec.feature(crop).flatten().astype("float32")
            n = float(np.linalg.norm(v)) or 1.0
            out.append({"box": [max(0.0, x / w), max(0.0, y / h), min(1.0, fw / w), min(1.0, fh / h)],
                        "score": score, "vec": (v / n).tolist()})
    return out


# ---------------------------------------------------------------- grouping
def assign(conn, face_id: int, vec: list[float]) -> int | None:
    """Put a new face with the person it matches, or start a person with a matching loose face."""
    near = conn.execute("""SELECT id, person_id, embedding <=> %s::vector AS d FROM faces
                           WHERE id <> %s AND NOT rejected ORDER BY embedding <=> %s::vector LIMIT 8""",
                        (str(vec), face_id, str(vec))).fetchall()
    votes: dict[int, list[float]] = {}
    for r in near:
        if r["person_id"] and r["d"] < SAME:
            votes.setdefault(r["person_id"], []).append(r["d"])
    if votes:
        pid = min(votes, key=lambda p: (-len(votes[p]), min(votes[p])))
    else:
        loose = next((r for r in near if not r["person_id"] and r["d"] < JOIN), None)
        if not loose:
            return None
        pid = conn.execute("INSERT INTO people DEFAULT VALUES RETURNING id").fetchone()["id"]
        conn.execute("UPDATE faces SET person_id = %s WHERE id = %s", (pid, loose["id"]))
    conn.execute("UPDATE faces SET person_id = %s WHERE id = %s", (pid, face_id))
    return pid


def _look_again(conn) -> None:
    """Once: photos that changed since they were first seen are looked at again. They used to keep the faces of what
    was there before, and nobody in another picture saved under the name was ever found. (Since then the scanner
    sees to it when a photo changes.)"""
    if not db.get_state(conn, "faces_follow_edits"):
        conn.execute("UPDATE items SET faces_checked = false WHERE kind = 'image' AND faces_checked AND changed_at IS NOT NULL")
        db.set_state(conn, "faces_follow_edits", "1")


def next_batch(conn, n: int = BATCH) -> int:
    """Look at the next few photos nobody has checked for faces. Returns how many it looked at."""
    if not available() or not config.FACES:
        return 0
    _look_again(conn)
    from . import scanner
    rows = conn.execute(f"""SELECT id, path FROM items WHERE kind = 'image' AND NOT faces_checked{scanner.reachable_sql(conn)}
                            ORDER BY id DESC LIMIT %s""", (n,)).fetchall()
    for r in rows:
        tasks.note(r["path"])
        img = _open(os.path.join(config.DATA_ROOT, r["path"]))
        if img is None and scanner.moved_on(conn, r):
            continue
        found, looked = [], False
        if img is not None:
            try:
                found, looked = detect(img), True
            except Exception as e:
                log.info("faces in %s: %s", r["path"], e)
        # A photo that's looked at again (it changed: scanner.AGAIN, and giving it a rating does that too) has faces already.
        # One that's found again stays the one it was, where it is now: whose it is, what somebody said of it by hand, and
        # whether it's the one a person is shown with. The closest go together first, or two who look alike would change places.
        near = sorted((k["d"], i, k["id"]) for i, f in enumerate(found) for k in conn.execute(
            "SELECT id, embedding <=> %s::vector AS d FROM faces WHERE item_id = %s", (str(f["vec"]), r["id"])).fetchall())
        again: dict[int, int] = {}
        for d, i, fid in near:
            if d < SAME and i not in again and fid not in again.values():
                again[i] = fid
        if looked:              # and one that isn't in the picture any more goes: its person would be shown a photo of somebody else
            conn.execute("DELETE FROM faces WHERE item_id = %s AND id <> ALL(%s)", (r["id"], list(again.values())))
        for i, f in enumerate(found):
            if i in again:
                was = conn.execute("UPDATE faces SET box = %s, score = %s, embedding = %s::vector WHERE id = %s RETURNING person_id, manual",
                                   (f["box"], f["score"], str(f["vec"]), again[i])).fetchone()
                if was["person_id"] or was["manual"]:
                    continue
            else:
                again[i] = conn.execute("INSERT INTO faces (item_id, box, score, embedding) VALUES (%s, %s, %s, %s::vector) RETURNING id",
                                        (r["id"], f["box"], f["score"], str(f["vec"]))).fetchone()["id"]
            assign(conn, again[i], f["vec"])
        conn.execute("UPDATE items SET faces_checked = true WHERE id = %s", (r["id"],))
    return len(rows)


# ---------------------------------------------------------------- the People page
def _seen(alias: str = "i") -> tuple[str, list]:
    """What this account may see of the photos (its folders, sensitive photos hidden if it hides them)."""
    sc, sp = accounts.scope_sql(f"{alias}.path")
    return sc + sensitive.sql(f"{alias}."), sp


def _known() -> tuple[str, list]:
    """SQL (over `people p`) that leaves out who's in no photo this account may see: somebody who is only in another's
    private photos, or only in pictures it hides, isn't there for it, by their name or by their number (which is easily
    guessed: 1, 2, 3). The owner knows everybody."""
    if accounts.is_owner():
        return "", []
    sc, sp = _seen()
    return (f" AND EXISTS (SELECT 1 FROM faces f JOIN items i ON i.id = f.item_id WHERE f.person_id = p.id AND NOT f.rejected{sc})", sp) if sc else ("", [])


def _person(c, pid: int) -> dict[str, Any]:
    """Somebody by their number, which is easily guessed."""
    known, kp = _known()
    p = c.execute(f"SELECT id, name, hidden FROM people p WHERE id = %s{known}", (pid, *kp)).fetchone()
    if not p:
        raise HTTPException(404, "not found")
    return dict(p)


@router.get("/api/people")
def people(hidden: int = 0, all: int = 0):
    sc, sp = _seen()
    rows = conn_rows(f"""
        SELECT p.id, p.name, p.hidden, count(DISTINCT f.item_id) AS photos,
               (array_agg(f.id ORDER BY (p.cover_face = f.id) DESC, f.score DESC))[1] AS cover
        FROM people p JOIN faces f ON f.person_id = p.id JOIN items i ON i.id = f.item_id
        WHERE NOT f.rejected {'' if hidden else 'AND NOT p.hidden'} {sc}
        GROUP BY p.id HAVING count(DISTINCT f.item_id) >= %s OR p.name IS NOT NULL
        ORDER BY (p.name IS NULL), count(DISTINCT f.item_id) DESC LIMIT 500""", [*sp, 1 if all else SHOW_AT])
    with db.connect() as c:
        state = {"available": available(), "on": config.FACES,
                 "left": c.execute(f"SELECT count(*) AS n FROM items i WHERE i.kind = 'image' AND NOT i.faces_checked{sc}", sp).fetchone()["n"],
                 "faces": c.execute(f"SELECT count(*) AS n FROM faces f JOIN items i ON i.id = f.item_id WHERE true{sc}" if sc
                                    else "SELECT count(*) AS n FROM faces", sp).fetchone()["n"]}
    return {"people": rows, **state}


def conn_rows(sql: str, params: list) -> list[dict[str, Any]]:
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, params)]


def _called(c, name: str, but: int = 0) -> dict[str, Any] | None:
    """Who goes by this name already, of those this account knows (_known), other than `but`."""
    known, kp = _known()
    return c.execute(f"SELECT id, name FROM people p WHERE lower(name) = lower(%s) AND id <> %s{known} ORDER BY id LIMIT 1", (name, but, *kp)).fetchone()


@router.get("/api/people/{pid}")
def person(pid: int, offset: int = Query(0, ge=0), limit: int = Query(120, ge=1, le=500)):
    sc, sp = _seen()
    with db.connect() as c:
        p = _person(c, pid)
        photos = c.execute(f"""SELECT DISTINCT ON (i.mtime, i.id) i.id, i.name, i.path, i.mtime, i.kind, i.sensitive, f.id AS face
                               FROM faces f JOIN items i ON i.id = f.item_id
                               WHERE f.person_id = %s AND NOT f.rejected {sc}
                               ORDER BY i.mtime DESC NULLS LAST, i.id DESC LIMIT %s OFFSET %s""",
                           [pid, *sp, limit, offset]).fetchall()
        total = c.execute(f"SELECT count(DISTINCT f.item_id) AS n FROM faces f JOIN items i ON i.id = f.item_id "
                          f"WHERE f.person_id = %s AND NOT f.rejected {sc}", [pid, *sp]).fetchone()["n"]
        _live_pairs(c, photos)              # a Live Photo plays its few seconds here too, as in Photos
    return {"person": p, "photos": [dict(r) for r in photos], "total": total}


@router.put("/api/people/{pid}")
def edit_person(pid: int, body: dict = Body(...)):
    with db.connect() as c:
        me = _person(c, pid)
        cover = _id(body, "cover", "a face's number") if "cover" in body else 0         # read before the name is changed: refused, nothing is
        if "name" in body:
            name = (body.get("name") or "").strip()[:60] or None
            # Somebody this account doesn't know of may go by that name too. They aren't told of here, nor merged with: the
            # two stay two, under one name, until somebody who sees both says they're the same
            same = _called(c, name, pid) if name else None
            if same and body.get("merge"):
                return _join(c, me, same)
            if same:
                raise HTTPException(409, f"Someone is already called {name}. Merge them instead?")
            c.execute("UPDATE people SET name = %s WHERE id = %s", (name, pid))
        if "hidden" in body:
            c.execute("UPDATE people SET hidden = %s WHERE id = %s", (bool(body["hidden"]), pid))
        if "cover" in body:
            c.execute("UPDATE people SET cover_face = %s WHERE id = %s AND EXISTS (SELECT 1 FROM faces WHERE id = %s AND person_id = %s)",
                      (cover, pid, cover, pid))
    return {"ok": True}


@router.post("/api/people/{pid}/merge")
def merge(pid: int, body: dict = Body(...)):
    """Two groups that are the same person: pid's faces join `into`."""
    into = _id(body, "into", "a person's number")
    if into == pid or not into:
        raise HTTPException(400, "Pick someone else to merge with")
    with db.connect() as c:
        return _join(c, _person(c, pid), _person(c, into))                      # both: it can't be undone


def _join(c, a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """a's faces join b's, and a's name when b has none."""
    with c.transaction():
        # Also in the photos that are in the Trash. First: it takes the longest, and nothing else waits for it yet
        organize.kept_faces(c, a["id"], b["id"])
        c.execute("UPDATE faces SET person_id = %s WHERE person_id = %s", (b["id"], a["id"]))
        if not b["name"] and a["name"]:
            c.execute("UPDATE people SET name = %s WHERE id = %s", (a["name"], b["id"]))
        _named_by_number(c, a["id"], b["id"])
        c.execute("DELETE FROM people WHERE id = %s", (a["id"],))
    return {"ok": True, "id": b["id"]}


def _named_by_number(c, was: int, now: int) -> None:
    """A saved search (with its bell) and a smart album name people by their numbers, with commas between. Those
    that named the one who is merged away name the one who stays from here on: left as they were, they asked
    for somebody who isn't there any more, and found nothing."""
    for table, col in (("saved_searches", "params"), ("albums", "smart")):
        for r in c.execute(f"SELECT id, {col}->>'person' AS people FROM {table} WHERE {col}->>'person' IS NOT NULL").fetchall():
            people = [x.strip() for x in r["people"].split(",") if x.strip()]
            if str(was) in people:
                people = list(dict.fromkeys(str(now) if x == str(was) else x for x in people))         # each once, in their order
                c.execute(f"UPDATE {table} SET {col} = jsonb_set({col}, '{{person}}', to_jsonb(%s::text)) WHERE id = %s", (",".join(people), r["id"]))


@router.post("/api/faces/{fid}")
def fix_face(fid: int, body: dict = Body(...)):
    """Correct one face: give it to a person (by id or a name), or say it isn't anyone we know
    (person None) or isn't a face at all (rejected)."""
    with db.connect() as c:
        f = c.execute("SELECT f.id, f.person_id, f.item_id, i.path FROM faces f JOIN items i ON i.id = f.item_id WHERE f.id = %s", (fid,)).fetchone()
        if not f:
            raise HTTPException(404, "not found")
        accounts.check_path(f["path"])                # who is in a photo is changed by those who may see it
        sensitive.check_details(c, f["item_id"])
        if body.get("rejected"):
            c.execute("UPDATE faces SET rejected = true, person_id = NULL, manual = true WHERE id = %s", (fid,))
            return {"ok": True}
        pid = body.get("person")
        if body.get("name"):
            name = str(body["name"]).strip()[:60]
            same = _called(c, name)         # of those this account knows: the face doesn't join the ones in photos it can't see
            group = c.execute("SELECT id FROM people WHERE id = %s AND name IS NULL", (f["person_id"],)).fetchone() if f["person_id"] else None
            if same:
                pid = same["id"]
            elif group:             # naming a face names the group it's already in
                c.execute("UPDATE people SET name = %s WHERE id = %s", (name, group["id"]))
                return {"ok": True, "person": group["id"]}
            else:
                pid = c.execute("INSERT INTO people (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
        elif pid is not None:       # by number: somebody who is there (a word, or the number of nobody, was a bare "Internal Server Error")
            pid = _person(c, _id(body, "person", "a person's number"))["id"]
        c.execute("UPDATE faces SET person_id = %s, manual = true WHERE id = %s", (pid, fid))
        c.execute("DELETE FROM people p WHERE p.name IS NULL AND NOT EXISTS (SELECT 1 FROM faces WHERE person_id = p.id)")
    return {"ok": True, "person": pid}


@router.get("/api/items/{item_id}/faces")
def item_faces(item_id: int):
    with db.connect() as c:
        it = c.execute("SELECT path FROM items WHERE id = %s", (item_id,)).fetchone()
        if not it:
            raise HTTPException(404, "not found")
        accounts.check_path(it["path"])
        sensitive.check_item(c, item_id)
        rows = c.execute("""SELECT f.id, f.box, f.person_id, p.name FROM faces f LEFT JOIN people p ON p.id = f.person_id
                            WHERE f.item_id = %s AND NOT f.rejected ORDER BY (f.box)[1]""", (item_id,)).fetchall()
    return [dict(r) for r in rows]


@router.get("/api/faces/{fid}/thumb")
def face_thumb(fid: int):
    """A square picture of one face (cached), for the People page."""
    with db.connect() as c:
        f = c.execute("SELECT f.id, f.box, i.id AS item_id, i.path, i.mtime FROM faces f JOIN items i ON i.id = f.item_id WHERE f.id = %s",
                      (fid,)).fetchone()
        if not f:
            raise HTTPException(404, "not found")
        accounts.check_path(f["path"])
        sensitive.check_item(c, f["item_id"])
    from . import thumbs
    out = os.path.join(thumbs.CACHE_DIR, "faces", f"{fid}-{int(f['mtime'].timestamp()) if f['mtime'] else 0}.webp")
    if not os.path.exists(out):
        from PIL import Image, ImageOps
        try:
            with Image.open(os.path.join(config.DATA_ROOT, f["path"])) as src:
                src.draft("RGB", (MAX_SIDE, MAX_SIDE))
                whole = ImageOps.exif_transpose(src).convert("RGB")
                W, H = whole.size
                x, y, w, h = f["box"]
                cx, cy, side = (x + w / 2) * W, (y + h / 2) * H, max(w * W, h * H) * 1.6
                im = whole.crop((int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)))
                im.thumbnail((192, 192))
                os.makedirs(os.path.dirname(out), exist_ok=True)
                im.save(out + ".tmp", "WEBP", quality=82)
                os.replace(out + ".tmp", out)
        except Exception:
            raise HTTPException(404, "no picture")
    return FileResponse(out, media_type="image/webp", headers={"Cache-Control": "private, max-age=604800"})


def match_names(conn, q: str, limit: int = 3) -> list[dict[str, Any]]:
    """Named people whose names match what's typed (for search suggestions), as far as they're in a photo this account
    may see. Each sign as it stands: a _ stood for any letter, so "__" offered everybody."""
    known, kp = _known()
    return [dict(r) for r in conn.execute(
        f"SELECT id, name FROM people p WHERE name ILIKE %s AND NOT hidden{known} ORDER BY length(name) LIMIT %s",
        ("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", *kp, limit))]
