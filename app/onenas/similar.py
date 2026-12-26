"""Similar photos: bursts and near-duplicates (the same shot a few times, an edited and an
original copy, a screenshot of a photo), not just byte-identical files. Each photo gets a small
fingerprint of what it looks like (a 64-bit difference hash) and a sharpness score. Photos taken
within 10 minutes of each other whose fingerprints differ in at most 10 of 64 bits are grouped, as
are identical fingerprints anywhere. In each group OneNAS suggests the best one to keep: the
sharpest, and the bigger of two about as sharp.

Nothing is removed unless you choose to; the others go to the Trash, where they can be put back.
If Immich shows these photos from the NAS, it drops the ones moved to the Trash on its next scan."""
import math
import os
from typing import Any, Collection, Sequence

from fastapi import APIRouter, Body, HTTPException, Query, Request

from . import accounts, activity, config, db, organize, tasks
from .routes.common import _id, _ids, _live_pairs

router = APIRouter()
WINDOW = 10 * 60          # seconds
MAX_BITS = 10
BATCH = 150


def fingerprint(path):
    """(dhash as a signed 64-bit int, sharpness, width×height) or None."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    try:
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
            try:
                import pillow_jxl  # noqa: F401  (JPEG XL)
            except Exception:
                pass
        except ImportError:
            pass
        im: Image.Image = Image.open(path)
        w, h = im.size
        im.draft("RGB", (1024, 1024))                      # JPEGs decode small: fast
        im = ImageOps.exif_transpose(im).convert("L")
        im.thumbnail((1024, 1024))
    except Exception:
        return None
    small = np.asarray(im.resize((9, 8), Image.Resampling.LANCZOS), dtype=np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    if v >= 1 << 63:
        v -= 1 << 64                                        # fits Postgres BIGINT
    g = np.asarray(im)
    sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
    return v, sharp, int(w * h)


EXTS = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff", ".avif", ".jxl", ".jfif")


def _forget_old_looks(conn) -> None:
    """Once: photos that changed since they were first seen are fingerprinted again. They used to keep the one of
    what they looked like before, so another picture saved under an old name still counted as like its neighbours.
    (Since then the scanner drops the fingerprint of a photo that changed.)"""
    if not db.get_state(conn, "similar_follows_edits"):
        conn.execute("UPDATE items SET phash = NULL WHERE kind = 'image' AND phash IS NOT NULL AND changed_at IS NOT NULL")
        db.set_state(conn, "similar_follows_edits", "1")


def compute_batch(conn, limit=BATCH):
    """Fingerprint photos that don't have one yet. Returns how many were done."""
    _forget_old_looks(conn)
    from . import scanner
    rows = conn.execute(f"""SELECT id, path FROM items WHERE kind = 'image' AND phash IS NULL
                            AND ext = ANY(%s){scanner.reachable_sql(conn)} ORDER BY id DESC LIMIT %s""",
                        (list(EXTS), limit)).fetchall()
    for r in rows:
        tasks.note(r["path"])
        fp = fingerprint(os.path.join(config.DATA_ROOT, r["path"]))
        if scanner.moved_on(conn, r):
            continue
        if fp:
            conn.execute("UPDATE items SET phash = %s, sharp = %s, px = %s WHERE id = %s", (*fp, r["id"]))
        else:
            conn.execute("UPDATE items SET phash = 0, sharp = -1 WHERE id = %s", (r["id"],))     # can't read: don't retry
    return len(rows)


def _bits(a, b):
    return bin((a ^ b) & ((1 << 64) - 1)).count("1")


def _hide() -> str:
    from . import sensitive
    return sensitive.sql()


STRICT_BITS = {"loose": 14, "normal": None, "strict": 5}       # Similar photos' options (None: MAX_BITS)


def _excluded_sql(folders: Sequence[str]) -> str:
    """ " AND not in one of these folders" (Duplicates' option for the ones that never count), for a query that's
    run with values for its places: its percent signs are doubled."""
    out = ""
    for f in folders[:50]:
        f = f.strip().strip("/").replace("\\", "\\\\").replace("'", "''").replace("%", "\\%%").replace("_", "\\_")
        if f:
            out += f" AND path NOT LIKE '{f}/%%'"
    return out


def groups(conn, limit: int | None = 200, strict: str = "normal", exclude: Sequence[str] = (), without: Collection[int] = ()):
    """The groups of photos that are alike, the most space to save first, and how many there are. A photo the bit-rot
    check found damaged is in none: it was looked at before that, and could be the one that's called the best.
    `without`: photos (by id) that aren't looked at. Nor are those the account that asks may not see: its groups, the
    best of each and the count are made of its own photos, as if the others weren't on the NAS."""
    from .routes.duplicates import undamaged
    rows = conn.execute(r"""SELECT id, path, name, phash, sharp, px, size, hash, coalesce(sensitive, false) AS sensitive,
                                  extract(epoch FROM coalesce(CASE WHEN meta->>'DateTimeOriginal' ~ '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}'
                                       THEN (meta->>'DateTimeOriginal')::timestamp AT TIME ZONE 'UTC' END, mtime, now())) AS t
                           FROM items WHERE kind = 'image' AND phash IS NOT NULL AND phash <> 0 AND sharp >= 0
                             AND path NOT LIKE '\_to\_delete/%%'""" + _hide() + undamaged() + _excluded_sql(exclude) + " ORDER BY t", ()).fetchall()
    rows = [r for r in accounts.visible(rows) if r["id"] not in without]
    max_bits = STRICT_BITS.get(strict) or MAX_BITS
    parent = {r["id"]: r["id"] for r in rows}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    start = 0
    for i, r in enumerate(rows):                            # nearby in time and look alike
        while rows[start]["t"] < r["t"] - WINDOW:
            start += 1
        for j in range(start, i):
            o = rows[j]
            if _bits(o["phash"], r["phash"]) <= max_bits and o["hash"] != r["hash"]:
                join(o["id"], r["id"])
    same: dict[Any, Any] = {}
    for r in rows:                                          # identical look, any time
        same.setdefault(r["phash"], []).append(r)
    for lst in same.values():
        for o in lst[1:]:
            if o["hash"] != lst[0]["hash"]:
                join(lst[0]["id"], o["id"])
    by: dict[Any, Any] = {}
    for r in rows:
        by.setdefault(find(r["id"]), []).append(r)
    out = []
    for g in by.values():
        if len(g) < 2:
            continue
        best = max(g, key=score)
        # (sensitive: so the page can blur it for an account that blurs those; one that hides them isn't sent any)
        out.append({"best": best["id"], "photos": [{k: p[k] for k in ("id", "path", "name", "sharp", "px", "size", "sensitive")} for p in
                                                   sorted(g, key=lambda p: -score(p))],
                    "bytes_saved": sum(p["size"] or 0 for p in g if p["id"] != best["id"])})
    out.sort(key=lambda g: -g["bytes_saved"])
    return out[:limit], len(out)


def score(p):
    """Sharpness counts most; resolution breaks near-ties (log so a 4× bigger photo isn't 4× better)."""
    return math.log1p(max(p["sharp"] or 0, 0)) + 0.35 * math.log1p((p["px"] or 0) / 1e6)


@router.get("/api/similar")
def similar(limit: int = Query(60, ge=1, le=500)):
    from . import prefs
    with db.connect() as c:
        p = prefs.effective(c)
        g, total = groups(c, limit, p["dupes.strict"], p["dupes.exclude"])
        own, op = accounts.scope_items()
        left = c.execute(f"{own}SELECT count(*) AS n FROM items WHERE kind = 'image' AND phash IS NULL", op).fetchone()["n"]
        # A Live Photo plays its few seconds here too, as in Photos: they tell two takes apart. (Of the groups that
        # are sent only: clean-up reads all of them.)
        _live_pairs(c, [ph for x in g for ph in x["photos"]])
    return {"groups": g, "total": total, "still_checking": left}


@router.post("/api/similar/keep")
def keep(request: Request, body: dict = Body(...)):
    """{"keep": id, "remove": [ids]}: the others go to the Trash. One that can't be moved doesn't stop
    the rest: it's named in `failed`, with why. One that isn't there for this account any more (the list on
    the page can be minutes old, and it was cleared or moved away since) is counted in `gone`, when there is one."""
    from .routes.duplicates import Aside, damaged, on_disk
    remove = _ids(body, "remove", 200, "photos' numbers")
    best = _id(body, "keep", "a photo's number")
    if best in remove:
        raise HTTPException(400, "Can't keep and remove the same photo")
    n, failed = 0, []
    with db.connect() as c:
        # The others go only while the one that stays is really there. A photo deleted from the share since
        # the last scan, or on a drive that's unplugged, is still in the list: then the others are all there is.
        k = c.execute("SELECT id, path, size, mtime, hash FROM items WHERE id = %s AND kind = 'image'", (best,)).fetchone()
        seen = accounts.seen(c, [best, *remove])        # nor does a picture the account hides count as the one that stays
        if not k or best not in seen:
            raise HTTPException(404, "The photo to keep isn't there any more")
        if not on_disk(k):
            raise HTTPException(409, "The photo you're keeping isn't on the disk as OneNAS last saw it, so nothing was moved")
        if damaged(c, k):
            raise HTTPException(409, "The bit-rot check found that the photo you're keeping may be damaged, so nothing was moved. Settle that under Status first")
        gone = len(set(remove)) - len(seen[1:])
        aside = Aside(c)
        for i in seen[1:]:              # after the one that stays, those to go, in the order they were named
            row = c.execute("SELECT id, path, size, mtime, hash FROM items WHERE id = %s AND kind = 'image'", (i,)).fetchone()
            if not row:
                gone += 1
                continue
            if config.in_library(row["path"]):
                continue
            if why := accounts.why_not("delete", row["path"]):
                failed.append({"id": i, "error": why})
                continue
            try:
                aside.move(row, [k])
                n += 1
            except (organize.MoveError, OSError) as e:      # OSError: no rights to it, a full disk, a drive that's gone
                failed.append({"id": i, "error": getattr(e, "strerror", None) or str(e)})
    if n:
        activity.log("delete", f"Moved {n} similar photo{'s' if n != 1 else ''} to the Trash", request)
    return {"trashed": n, "failed": failed, **({"gone": gone} if gone else {})}
