"""Photos and videos from Immich, and the map."""
import logging
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from .. import extract, media_ai, thumbs
from ..connectors import immich
from .common import conn

log = logging.getLogger("onenas.api")

router = APIRouter()

# ---------------------------------------------------------------- photos & videos (Immich)
@router.get("/api/immich/video/{asset_id}")
def immich_video(asset_id: str, request: Request):
    """Streams Immich's playable version of a video, with seeking (Range) passed through."""
    if not immich.enabled() or not immich.valid_id(asset_id):
        raise HTTPException(404)
    try:
        up = immich.video_stream(asset_id, request.headers.get("range"))
    except Exception:
        raise HTTPException(502, "Couldn't reach Immich")
    if up.status_code not in (200, 206):
        up.close()
        raise HTTPException(404 if up.status_code == 404 else 502)
    headers = {k: up.headers[k] for k in ("Content-Length", "Content-Range", "Accept-Ranges") if k in up.headers}
    headers.setdefault("Accept-Ranges", "bytes")

    def body():
        try:
            yield from up.iter_content(256 * 1024)
        finally:
            up.close()
    return StreamingResponse(body(), status_code=up.status_code, headers=headers,
                             media_type=up.headers.get("Content-Type", "video/mp4"))


# ---------------------------------------------------------------- map
def _coord(v, lim):
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return round(f, 6) if -lim <= f <= lim else None


@router.get("/api/map/points")
def map_points():
    """Geotagged things: Immich photos/videos, plus NAS files whose metadata has GPS
    (files in your photo folders are left to Immich so they don't show twice)."""
    out: dict[str, Any] = {"immich": [], "files": [], "immich_error": None}
    if immich.enabled():
        try:
            out["immich"] = immich.map_markers()
        except Exception as e:
            out["immich_error"] = f"Couldn't get map data from Immich ({type(e).__name__})"
    with conn() as c:
        rows = c.execute("SELECT id, name, kind, path, meta->>'geo:lat' AS lat, meta->>'geo:long' AS lon, meta->'track' AS track "
                         "FROM items WHERE meta ? 'geo:lat' AND meta ? 'geo:long' LIMIT 50000").fetchall()
    skip_photos = immich.enabled()
    for r in rows:
        lat, lon = _coord(r["lat"], 90), _coord(r["lon"], 180)
        if lat is None or lon is None or (lat == 0 and lon == 0):
            continue
        if skip_photos and r["kind"] in ("image", "video") and extract.in_photo_folder(r["path"]):
            continue
        f = {"id": r["id"], "lat": lat, "lon": lon, "name": r["name"], "kind": r["kind"], "folder": os.path.dirname(r["path"])}
        if isinstance(r.get("track"), list) and len(r["track"]) > 1:
            f["track"] = r["track"]
        out["files"].append(f)
    return out


# ---------------------------------------------------------------- photos (Immich)
def _kind(kind):
    return {"photos": "IMAGE", "videos": "VIDEO"}.get(kind)


@router.get("/api/photos")
def photos(q: str = "", kind: str = ""):
    if not immich.enabled():
        return {"enabled": False, "results": []}
    try:
        with conn() as c:
            caps = media_ai.caption_search(c, q) if kind != "videos" else []
        smart = immich.smart_search(q, kind=_kind(kind))
        seen = {p["id"] for p in caps}
        return {"enabled": True, "results": caps + [p for p in smart if p["id"] not in seen]}
    except Exception as e:
        log.warning("photo search failed: %s", e)
        return {"enabled": True, "results": [], "error": f"Couldn't search Immich ({type(e).__name__})"}


@router.get("/api/photos/timeline")
def photo_timeline(page: int = Query(1, ge=1, le=10_000), kind: str = ""):
    if not immich.enabled():
        return {"enabled": False, "items": [], "next": None}
    try:
        res = immich.timeline(page, kind=_kind(kind))
        ids = [a["id"] for a in res["items"]]
        if ids:
            with conn() as c:
                caps = {r["asset_id"]: r["caption"] for r in c.execute(
                    "SELECT asset_id, caption FROM photo_captions WHERE asset_id = ANY(%s)", (ids,))}
            for a in res["items"]:
                a["caption"] = caps.get(a["id"])
        return {"enabled": True, **res}
    except Exception as e:
        log.warning("photo timeline failed: %s", e)
        return {"enabled": True, "items": [], "next": None, "error": f"Couldn't reach Immich ({type(e).__name__})"}


@router.get("/api/immich/asset/{asset_id}")
def immich_asset(asset_id: str):
    if not immich.enabled() or not immich.valid_id(asset_id):
        raise HTTPException(404)
    try:
        return immich.asset(asset_id)
    except Exception:
        raise HTTPException(502, "Couldn't reach Immich")


@router.get("/api/immich/thumb/{asset_id}")
def immich_thumb(asset_id: str, size: str = "thumbnail", kind: str = ""):
    if not immich.enabled() or size not in ("thumbnail", "preview") or not immich.valid_id(asset_id):
        raise HTTPException(404)
    try:
        data, ctype = immich.thumbnail_sized(asset_id, size)
    except Exception:
        # No thumbnail from Immich. For a video, make one from its original (any format ffmpeg reads)
        out = thumbs.immich_video_frame(asset_id) if kind == "video" else None
        if not out:
            raise HTTPException(404)
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "max-age=86400"})
