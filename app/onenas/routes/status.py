"""Status, Analytics, the sidebar's card, the app's config, a scan now, and the weekly email."""
import json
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
    extras,
    notify,
    thumbs,
    updates,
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
@router.get("/api/analytics")
def get_analytics():
    with conn() as c:
        idx = analytics.index_stats(c)
        raw = db.get_state(c, "analytics_volume")
        running = db.get_state(c, "analytics_running") == "1" or db.get_state(c, "analytics_requested") == "1"
    vol = json.loads(raw) if raw else None
    if vol:
        for b in vol.get("backups", []):
            b["status"] = analytics.backup_status(b)
    return {"index": idx, "volume": vol, "running": running, "backup_warn_days": config.BACKUP_WARN_DAYS,
            "groups": analytics.GROUPS}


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
        ollama_ok = db.get_state(c, "ollama_ok")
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
    return {"disk": disk, "backup": backup, "ai_ok": ollama_ok != "0", "version": __version__}


# ---------------------------------------------------------------- status
@router.get("/api/config")
def get_config():
    try:
        with conn() as c:
            latest = db.get_state(c, "update_latest") or ""
    except Exception:
        latest = ""
    return {"update_available": bool(updates.ver(latest) and updates.ver(latest) > updates.ver(__version__)),
            "update_latest": latest,"version": __version__, "setup_done": config.SETUP_DONE, "has_password": bool(config.AUTH["hash"]),
            "doc_types": config.DOC_TYPES, "vision_mode": config.VISION_MODE,
            "categories": config.CATEGORIES,
            "immich": immich.enabled(), "immich_url": config.IMMICH_PUBLIC_URL, "media_tabs": config.MEDIA_TABS, "music_menu": config.MUSIC_MENU,
            "thumb_exts": thumbs.thumb_exts(), "me": accounts.me(), "inbox": config.INBOX_FOLDER or "Scans",
            "alerts": notify.enabled(), "extras": extras.for_config(), **_ui()}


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


@router.get("/api/stats")
def stats():
    with conn() as c:
        status = c.execute("SELECT status, count(*) AS n FROM items GROUP BY status").fetchall()
        cats = c.execute(
            "SELECT coalesce(category,'(untagged)') AS category, count(*) AS n FROM items "
            "GROUP BY 1 ORDER BY n DESC").fetchall()
        kinds = c.execute("SELECT kind, count(*) AS n, coalesce(sum(size),0) AS bytes FROM items "
                          "GROUP BY 1 ORDER BY 3 DESC").fetchall()
        totals = c.execute("SELECT count(*) AS n, coalesce(sum(size),0) AS bytes FROM items").fetchone()
        pending = c.execute("SELECT count(*) AS n FROM suggestions WHERE status='pending'").fetchone()["n"]
        errors = c.execute("SELECT path, error FROM items WHERE status='error' "
                           "ORDER BY updated_at DESC LIMIT 20").fetchall()
        st = {k: db.get_state(c, k) for k in ("last_scan", "scan_running", "ollama_ok")}
        dues = c.execute("""SELECT count(*) FILTER (WHERE expires BETWEEN current_date AND current_date + 30) AS month,
                                   count(*) FILTER (WHERE expires BETWEEN current_date AND current_date + 7) AS week,
                                   count(*) FILTER (WHERE expires BETWEEN current_date - 60 AND current_date - 1) AS overdue
                            FROM items WHERE expires BETWEEN current_date - 60 AND current_date + 30""").fetchone()
        due = dues["month"]
        missing = c.execute("SELECT count(*) AS n FROM items WHERE status='done' AND doc_type IS NULL AND "
                            "kind IN ('pdf','document','spreadsheet','presentation','email')"
                            ).fetchone()["n"]
    return {"due_30": due, "due_counts": {"month": dues["month"], "week": dues["week"], "overdue": dues["overdue"]}, "missing_details": missing, "status": status, "categories": cats, "kinds": kinds, "totals": totals, "pending": pending,
            "errors": errors, "state": st, "categories_all": config.CATEGORIES,
            "immich": immich.enabled()}


@router.post("/api/scan")
def request_scan():
    with conn() as c:
        db.set_state(c, "scan_requested", "1")
    return {"ok": True}
