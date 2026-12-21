"""Immich: photo/video timeline, smart (CLIP) search, thumbnails, video playback and map markers.
Read-only.

Immich's API changes between releases; if something stops working after an Immich update,
check these endpoints in your version's API docs: /api/search/smart, /api/search/metadata,
/api/assets/{id}/thumbnail, /api/assets/{id}/video/playback, /api/map/markers.
"""
import re
import time

import requests

from .. import config

ASSET_ID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
TYPES = {"IMAGE", "VIDEO"}


def enabled():
    return bool(config.IMMICH_URL and config.IMMICH_API_KEY)


def valid_id(asset_id):
    return bool(ASSET_ID.match(asset_id or ""))


def _headers():
    return {"x-api-key": config.IMMICH_API_KEY, "Accept": "application/json"}


def _duration(d):
    """Video length as "1:05" (or "1:02:03"). Immich v3+ sends milliseconds as a number;
    older versions sent text like "0:01:05.123000". Anything else gives None."""
    if isinstance(d, bool) or d is None:
        return None
    if isinstance(d, (int, float)):
        total = int(round(d / 1000))
    else:
        m = re.match(r"^(\d+):(\d+):(\d+)", str(d))
        if not m:
            return None
        h, mi, s = (int(x) for x in m.groups())
        total = h * 3600 + mi * 60 + s
    if total <= 0:
        return None
    h, rem = divmod(total, 3600)
    mi, s = divmod(rem, 60)
    return f"{h}:{mi:02d}:{s:02d}" if h else f"{mi}:{s:02d}"


def _asset(a):
    return {
        "id": a["id"],
        "name": a.get("originalFileName"),
        "type": a.get("type"),
        "taken": a.get("localDateTime") or a.get("fileCreatedAt"),
        "duration": _duration(a.get("duration")) if a.get("type") == "VIDEO" else None,
        # A Live Photo: the id of its short video clip, played on hover or press-and-hold.
        "live": a.get("livePhotoVideoId") if a.get("type") == "IMAGE" and valid_id(a.get("livePhotoVideoId")) else None,
        "url": f"{config.IMMICH_PUBLIC_URL}/photos/{a['id']}",
    }


def _search(kind, body):
    """POST /api/search/{kind}, asking only for what Immich's own timeline shows. That leaves out
    the hidden video half of each Live Photo, which has no thumbnail of its own. Immich versions
    before "visibility" existed may refuse the field, so ask again without it."""
    url = f"{config.IMMICH_URL}/api/search/{kind}"
    r = requests.post(url, json={**body, "visibility": "timeline"}, headers=_headers(), timeout=30)
    if r.status_code == 400:
        r = requests.post(url, json=body, headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json().get("assets") or {}


def _shown(items):
    """Drop assets Immich keeps out of its timeline: Live Photo motion clips (hidden, or linked
    from a photo's livePhotoVideoId), archived and locked ones. Covers older and newer Immich."""
    linked = {a.get("livePhotoVideoId") for a in items if a.get("livePhotoVideoId")}
    out = []
    for a in items:
        if a.get("id") in linked or a.get("isVisible") is False or a.get("isArchived") is True:
            continue
        if a.get("visibility") not in (None, "timeline"):
            continue
        out.append(a)
    return out


def smart_search(query, limit=60, kind=None):
    if not enabled() or not query:
        return []
    body = {"query": query, "size": limit}
    if kind in TYPES:
        body["type"] = kind
    assets = _search("smart", body)
    return [_asset(a) for a in _shown(assets.get("items") or [])]


def timeline(page=1, size=120, kind=None):
    """Newest-first photos and/or videos via metadata search (works across recent Immich versions)."""
    if not enabled():
        return {"items": [], "next": None}
    body = {"page": page, "size": size, "order": "desc"}
    if kind in TYPES:
        body["type"] = kind
    assets = _search("metadata", body)
    nxt = assets.get("nextPage")
    return {"items": [_asset(a) for a in _shown(assets.get("items") or [])], "next": int(nxt) if nxt else None}


def thumbnail_sized(asset_id, size="thumbnail"):
    """Immich's thumbnail. If the small one hasn't been made yet (common for videos while Immich
    is still processing), fall back to the larger preview."""
    last = None
    for s in ([size, "preview"] if size == "thumbnail" else [size]):
        r = requests.get(f"{config.IMMICH_URL}/api/assets/{asset_id}/thumbnail", params={"size": s},
                         headers={"x-api-key": config.IMMICH_API_KEY}, timeout=30)
        if r.ok and r.content:
            return r.content, r.headers.get("Content-Type", "image/jpeg")
        last = r
    last.raise_for_status()
    raise requests.HTTPError("empty thumbnail")


def video_stream(asset_id, range_header=None):
    """Immich's browser-playable version of a video. Passes Range through so seeking works."""
    headers = {"x-api-key": config.IMMICH_API_KEY}
    if range_header:
        headers["Range"] = range_header
    return requests.get(f"{config.IMMICH_URL}/api/assets/{asset_id}/video/playback", headers=headers,
                        stream=True, timeout=(10, 120))


_markers = {"at": 0.0, "data": None}


def map_markers(max_age=600):
    """Every geotagged photo/video in Immich: [{id, lat, lon, city}]. Cached for 10 minutes."""
    if not enabled():
        return []
    if _markers["data"] is not None and time.time() - _markers["at"] < max_age:
        return _markers["data"]
    r = requests.get(f"{config.IMMICH_URL}/api/map/markers", headers=_headers(), timeout=60)
    r.raise_for_status()
    out = []
    for m in r.json() or []:
        lat, lon = m.get("lat"), m.get("lon")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and (lat or lon):
            out.append({"id": m["id"], "lat": round(lat, 6), "lon": round(lon, 6),
                        "place": ", ".join(p for p in (m.get("city"), m.get("state"), m.get("country")) if p)})
    _markers.update(at=time.time(), data=out)
    return out
