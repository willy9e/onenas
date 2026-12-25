"""Status, Analytics, the sidebar's card, the app's config, a scan now, and the weekly email."""
import json
import os
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from .. import (
    __version__,
    accounts,
    activity,
    analytics,
    backups,
    config,
    db,
    doctypes,
    addons,
    notify,
    thumbs,
    updates,
    changes,
    movein,
    recycle,
)
from ..connectors import immich
from .common import conn

router = APIRouter()

@router.get("/api/weekly/preview")
def weekly_preview():
    with conn() as c:
        return {"text": notify.weekly_text(c)}


@router.post("/api/weekly/send")
def weekly_send(request: Request):
    from .. import mailer
    with conn() as c:
        try:
            notify.weekly(c, force=True)
        except mailer.SendError as e:
            raise HTTPException(400, str(e))
    activity.log("system", "Sent the weekly email now", request)
    return {"ok": True}

# ---------------------------------------------------------------- analytics
def _measuring(c):
    return db.get_state(c, "analytics_running") == "1" or db.get_state(c, "analytics_requested") == "1"


@router.get("/api/analytics")
def get_analytics():
    with conn() as c:
        idx = analytics.index_stats(c)
        raw = db.get_state(c, "analytics_volume")
        running = _measuring(c)
        fc = analytics.forecast(c)
    vol = json.loads(raw) if raw else None
    if vol:
        if not accounts.is_owner():                         # not what's in someone else's home folder
            homes, mine = f"/{config.HOMES_FOLDER}/", f"/{accounts.home_of()}/"
            vol["folders"] = accounts.visible(vol.get("folders") or [])
            vol["backups"] = [b for b in vol.get("backups") or [] if homes not in f"{b.get('path')}/" or mine in f"{b.get('path')}/"]
        for b in vol.get("backups", []):
            b["status"] = analytics.backup_status(b)
    return {"index": idx, "volume": vol, "running": running, "backup_warn_days": config.BACKUP_WARN_DAYS,
            "groups": analytics.GROUPS, "forecast": fc}


@router.get("/api/analytics/recycle")
def get_recycle():
    """What's in the NAS's own recycle folders, as last measured. Owner only: they hold what anyone deleted."""
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can see the recycle bin")
    with conn() as c:
        return {"bin": recycle.page(c), "running": _measuring(c)}


@router.get("/api/storage/forecast")
def storage_forecast():
    """When the NAS will be full, at the rate it's been filling (analytics.forecast)."""
    with conn() as c:
        return analytics.forecast(c)


@router.post("/api/analytics/scan")
def analytics_scan():
    with conn() as c:
        db.set_state(c, "analytics_requested", "1")
    return {"ok": True}


@router.get("/api/sidebar")
def sidebar():
    """The sidebar's bottom card: space on the NAS volume, OneNAS's own backups, and status."""
    with conn() as c:
        raw = db.get_state(c, "analytics_volume")
        ai_ok = db.get_state(c, "ai_ok")
    disk = None
    try:
        d = (json.loads(raw) if raw else {}).get("disk") or {}
        if d.get("total"):
            disk = {"used": int(d.get("used") or 0), "total": int(d["total"])}
    except (ValueError, TypeError, AttributeError):
        pass
    b = backups.info()
    last = b["files"][0] if b["files"] else None
    st = b["status"] or {}
    if not b["online"] and not last:
        backup: dict[str, Any] = {"state": "off", "label": "Not backed up"}
    elif st.get("state") == "running":
        backup = {"state": "running", "label": "Backing up…"}
    elif st.get("state") == "failed":
        backup = {"state": "failed", "label": "Last backup failed"}
    elif last:
        backup = {"state": "ok", "label": "Backed up", "day": last["day"], "time": last["time"]}
    else:
        backup = {"state": "off", "label": "Not backed up yet"}
    if b.get("verify"):
        backup["verified"] = {"ok": bool(b["verify"].get("ok")), "at": b["verify"].get("at")}
    return {"disk": disk, "backup": backup, "ai_ok": ai_ok != "0", "version": __version__}


# ---------------------------------------------------------------- status
@router.get("/api/config")
def get_config():
    try:
        with conn() as c:
            latest = db.get_state(c, "update_latest") or ""
            waiting, held = (movein.waiting(c), changes.held(c)) if accounts.is_owner() else (False, None)
            from .. import setup
            setup.settled(c)
    except Exception:
        latest, waiting, held = "", False, None
    return {"update_available": bool(updates.ver(latest) and updates.ver(latest) > updates.ver(__version__)),
            "update_latest": latest,"version": __version__, "setup_done": config.SETUP_DONE, "has_password": bool(config.AUTH["hash"]),
            "doc_types": config.DOC_TYPES, "doc_type_groups": doctypes.grouped(), "vision_mode": config.VISION_MODE,
            "categories": config.CATEGORIES,
            "immich": immich.enabled(), "immich_url": config.IMMICH_PUBLIC_URL, "media_tabs": config.MEDIA_TABS, "music_menu": config.MUSIC_MENU, "library_menu": config.LIBRARY_MENU, "pictures": config.PICTURE_SEARCH,
            "move_waiting": waiting, "hold": bool(held),
            "thumb_exts": thumbs.thumb_exts(), "me": accounts.me(), "inbox": config.INBOX_FOLDER or "Scans",
            "alerts": notify.enabled(), "addons": addons.for_config(), **_ui()}


def _ui():
    """This account's interface options (prefs.py), so the first page draws with them."""
    from .. import prefs
    try:
        with conn() as c:
            u = accounts.current()
            from .. import storage
            return {"ui": prefs.effective(c, u), "ui_locked": prefs.locks_for(c, u), "drives": [d["name"] for d in storage.configured(c)]}
    except Exception:
        return {"ui": prefs.defaults(), "ui_locked": {}, "drives": []}


_COUNTS: tuple[float, tuple] = (0.0, ())


def _counts(c) -> tuple:
    """Files by status, category and kind, and the totals: one pass over a small index
    (items_counts_idx) instead of four over the table, kept for 20 seconds (every open page
    asks each minute)."""
    global _COUNTS
    only, sp = accounts.scope_items()
    if not only and _COUNTS[1] and time.monotonic() - _COUNTS[0] < 20 and not os.environ.get("ONENAS_TESTS"):
        return _COUNTS[1]
    st: dict[str, int] = {}
    cat: dict[str, int] = {}
    kind: dict[str | None, list[int]] = {}
    total = [0, 0]
    for r in c.execute(only + "SELECT kind, coalesce(category,'(untagged)') AS category, status, count(*) AS n, "
                       "coalesce(sum(size),0)::bigint AS bytes FROM items GROUP BY 1,2,3", sp):
        n, b = r["n"], int(r["bytes"])
        st[r["status"]] = st.get(r["status"], 0) + n
        cat[r["category"]] = cat.get(r["category"], 0) + n
        k = kind.setdefault(r["kind"], [0, 0])
        k[0] += n
        k[1] += b
        total[0] += n
        total[1] += b
    out = ([{"status": k, "n": v} for k, v in st.items()],
           [{"category": k, "n": v} for k, v in sorted(cat.items(), key=lambda kv: -kv[1])],
           [{"kind": k, "n": v[0], "bytes": v[1]} for k, v in sorted(kind.items(), key=lambda kv: -kv[1][1])],
           {"n": total[0], "bytes": total[1]})
    if not only:
        _COUNTS = (time.monotonic(), out)
    return out


@router.get("/api/stats")
def stats():
    with conn() as c:
        status, cats, kinds, totals = _counts(c)
        only, sp = accounts.scope_items()
        sc, scp = accounts.scope_sql("from_path")
        pending = c.execute(f"SELECT count(*) AS n FROM suggestions WHERE status='pending'{sc}", scp).fetchone()["n"]
        errors = c.execute(only + "SELECT path, error FROM items WHERE status='error' "
                           "ORDER BY updated_at DESC LIMIT 20", sp).fetchall()
        st = {k: db.get_state(c, k) for k in ("last_scan", "scan_running", "ai_ok")}
        dues = c.execute(only + """SELECT count(*) FILTER (WHERE expires BETWEEN current_date AND current_date + 30) AS month,
                                   count(*) FILTER (WHERE expires BETWEEN current_date AND current_date + 7) AS week,
                                   count(*) FILTER (WHERE expires BETWEEN current_date - 60 AND current_date - 1) AS overdue
                            FROM items WHERE expires BETWEEN current_date - 60 AND current_date + 30""", sp).fetchone()
        due = dues["month"]
        missing = c.execute(only + "SELECT count(*) AS n FROM items WHERE status='done' AND doc_type IS NULL AND "
                            "kind IN ('pdf','document','spreadsheet','presentation','email')", sp
                            ).fetchone()["n"]
        uncategorized = c.execute(only + "SELECT count(*) AS n FROM items WHERE status='done' AND NOT locked AND doc_type = 'other'", sp).fetchone()["n"]
    return {"due_30": due, "due_counts": {"month": dues["month"], "week": dues["week"], "overdue": dues["overdue"]}, "missing_details": missing, "uncategorized": uncategorized, "status": status, "categories": cats, "kinds": kinds, "totals": totals, "pending": pending,
            "errors": errors, "state": st, "categories_all": config.CATEGORIES,
            "immich": immich.enabled()}


@router.post("/api/scan")
def request_scan():
    with conn() as c:
        db.set_state(c, "scan_requested", "1")
    return {"ok": True}
