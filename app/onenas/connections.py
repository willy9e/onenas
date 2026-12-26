"""Connections: calendar feed, Home Assistant, notifications, speech-to-text, photo descriptions,
cloud drives. The calendar feed and Home Assistant URLs carry their own private token (calendar
apps and Home Assistant can't sign in), so they work without the OneNAS password; anyone with
the link can read what they show, so they can be changed (rotated) at any time."""
import hmac
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import Response
from psycopg.types.json import Jsonb

from . import __version__, cloud, config, db, media_text, notify, targets, updates

router = APIRouter()


def _token(c, key):
    row = c.execute("SELECT value FROM settings WHERE key=%s", (key,)).fetchone()
    return str(row["value"]) if row else ""


def _check(c, key, given):
    want = _token(c, key)
    # as bytes: a letter like ö in text is an error to compare_digest, not a difference
    if not want or not given or not hmac.compare_digest(want.encode(), given.encode()):
        raise HTTPException(404)


def _base(request):
    return config.ONENAS_URL or str(request.base_url).rstrip("/")


# ---------------------------------------------------------------- calendar feed
def _ics_escape(s):
    return str(s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line):
    out, b = [], line.encode("utf-8")
    while len(b) > 74:
        cut = 74
        while cut > 0 and (b[cut] & 0xC0) == 0x80:      # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode("utf-8"))
        b = b" " + b[cut:]
    out.append(b.decode("utf-8"))
    return "\r\n".join(out)


@router.get("/calendar/{token}.ics")
def calendar_feed(token: str, request: Request):
    with db.connect() as c:
        _check(c, "calendar_token", token)
        rows = c.execute(
            "SELECT id, name, path, title, doc_type, correspondent, amount, expires FROM items "
            "WHERE expires BETWEEN current_date - 60 AND current_date + 730 ORDER BY expires LIMIT 2000").fetchall()
    base, stamp = _base(request), datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//OneNAS//Coming up//EN", "CALSCALE:GREGORIAN",
             "X-WR-CALNAME:OneNAS - Coming up", "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
    for r in rows:
        what = r["title"] or r["name"]
        extra = " · ".join(x for x in (r["doc_type"], r["correspondent"], f"${r['amount']:,.2f}" if r["amount"] is not None else "") if x)
        lines += ["BEGIN:VEVENT", f"UID:item-{r['id']}@onenas", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{r['expires']:%Y%m%d}", f"DTEND;VALUE=DATE:{r['expires'] + timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{_ics_escape(what)}", f"DESCRIPTION:{_ics_escape((extra + chr(10) if extra else '') + r['path'])}",
                  f"URL:{base}/#/search?q={_ics_escape(r['name'])}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return Response("\r\n".join(_fold(l) for l in lines) + "\r\n", media_type="text/calendar; charset=utf-8",
                    headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- Home Assistant
def summary(c):
    inbox = (config.INBOX_FOLDER or "").strip("/")
    one = lambda sql, *a: c.execute(sql, a).fetchone()
    nxt = one("SELECT coalesce(title, name) AS t, expires FROM items WHERE expires >= current_date ORDER BY expires LIMIT 1")
    vol = db.get_state(c, "analytics_volume")
    vol = json.loads(vol) if vol else {}
    disk = vol.get("disk") or {}
    from . import analytics
    overdue = [b["name"] for b in analytics.told_backups(c, vol) if analytics.backup_status(b) == "serious"]
    latest = db.get_state(c, "update_latest") or ""
    return {
        "files": one("SELECT count(*) AS n FROM items")["n"],
        "review": one("SELECT count(*) AS n FROM suggestions WHERE status='pending'")["n"],
        "inbox": one("SELECT count(*) AS n FROM items WHERE path LIKE %s",
                     inbox.replace("%", r"\%").replace("_", r"\_") + "/%")["n"] if inbox else 0,
        "due_7_days": one("SELECT count(*) AS n FROM items WHERE expires BETWEEN current_date AND current_date + 7")["n"],
        "due_30_days": one("SELECT count(*) AS n FROM items WHERE expires BETWEEN current_date AND current_date + 30")["n"],
        "next_due": nxt["t"] if nxt else None, "next_due_date": nxt["expires"].isoformat() if nxt else None,
        "disk_used_percent": round(disk["used"] / disk["total"] * 100, 1) if disk.get("total") else None,
        "disk_free_gb": round(disk["free"] / 1e9, 1) if disk.get("free") is not None else None,
        "backups_overdue": len(overdue), "backups_overdue_names": overdue,
        "ai_online": db.get_state(c, "ai_ok") != "0",
        "version": __version__, "update_available": bool(updates.ver(latest) and updates.ver(latest) > updates.ver(__version__)),
    }


@router.get("/api/ha/{token}")
def ha_summary(token: str):
    with db.connect() as c:
        _check(c, "ha_token", token)
        return summary(c)


HA_SENSORS = [("Review", "review", "mdi:inbox-arrow-down", None), ("Inbox", "inbox", "mdi:tray-full", None),
              ("Due this week", "due_7_days", "mdi:calendar-alert", None), ("Next due", "next_due", "mdi:calendar-clock", None),
              ("Disk used", "disk_used_percent", "mdi:harddisk", "%"), ("Backups overdue", "backups_overdue", "mdi:backup-restore", None)]


def ha_yaml(url):
    s = [f"rest:\n  - resource: {url}\n    scan_interval: 300\n    sensor:"]
    for name, key, icon, unit in HA_SENSORS:
        s.append(f"      - name: \"OneNAS {name}\"\n        unique_id: onenas_{key}\n        value_template: \"{{{{ value_json.{key} }}}}\"\n"
                 f"        icon: {icon}" + (f"\n        unit_of_measurement: \"{unit}\"" if unit else ""))
    s.append("    binary_sensor:\n      - name: \"OneNAS update available\"\n        unique_id: onenas_update\n"
             "        value_template: \"{{ value_json.update_available }}\"")
    return "\n".join(s)


# ---------------------------------------------------------------- overview for Settings
@router.get("/api/connections")
def overview(request: Request):
    base = _base(request)
    with db.connect() as c:
        cal, ha = _token(c, "calendar_token"), _token(c, "ha_token")
        tr = {r["transcript_state"] or "waiting": r["n"] for r in c.execute(
            "SELECT transcript_state, count(*) AS n FROM items WHERE kind IN ('audio','video') AND status <> 'new' GROUP BY 1")}
        caps = c.execute("SELECT count(*) AS n FROM photo_captions").fetchone()["n"]
        st = json.loads(db.get_state(c, "cloud_status") or "{}")
        drives = [cloud.public(r, st) for r in cloud.remotes(c)]
        notify_err = db.get_state(c, "notify_error") or ""
        kept = notify.waiting(c) if notify_err else 0          # alerts that no place took: they aren't lost
        if kept:
            notify_err += f". {kept} alert{'s are' if kept != 1 else ' is'} kept, and will be sent when it works again."
        cloud_running = db.get_state(c, "cloud_running") == "1"
    ha_url = f"{base}/api/ha/{ha}"
    return {"calendar_url": f"{base}/calendar/{cal}.ics", "ha_url": ha_url, "ha_yaml": ha_yaml(ha_url),
            "transcripts": tr, "captions": caps, "cloud": drives, "cloud_running": cloud_running,
            "notify_error": notify_err, "notify_enabled": notify.enabled(),
            "has_rclone": bool(shutil.which("rclone")), "has_ffmpeg": bool(shutil.which("ffmpeg"))}


@router.post("/api/connections/rotate")
def rotate(body: dict = Body(...)):
    key = {"calendar": "calendar_token", "ha": "ha_token"}.get(str(body.get("which") or ""))
    if not key:
        raise HTTPException(400)
    with db.connect() as c:
        c.execute("INSERT INTO settings (key, value, updated_at) VALUES (%s, %s, now()) ON CONFLICT (key) DO UPDATE "
                  "SET value=EXCLUDED.value, updated_at=now()", (key, Jsonb(secrets.token_urlsafe(24))))
    return {"ok": True}


@router.post("/api/notify/test")
def notify_test():
    with db.connect() as c:          # use what was just saved
        config.invalidate(); config.refresh(c)
    if not notify.enabled():
        raise HTTPException(400, "Pick a service and fill in its details, then Save, first.")
    try:
        went = notify.send("OneNAS test", "Notifications are working. You'll get alerts and a daily summary here.", "", "test")
    except notify.NotifyError as e:
        return {"ok": False, "message": str(e)}
    got, failed = [n for n, why in went if not why], [n for n, why in went if why]
    with db.connect() as c:          # "Last error" is how the last alert went. Without this it stood there until the next one, also when all is well again
        db.set_state(c, "notify_error", notify.missed(went)[:300])
    if failed:
        # One of several places didn't get it. That was only in the log, and the answer was "Sent": somebody who has just
        # added a second place presses this to see whether it works
        return {"ok": True, "message": f"Sent to {', '.join(got[:-1])}{' and ' if got[1:] else ''}{got[-1]}. {notify.missed(went)}", "failed": failed}
    return {"ok": True, "message": "Sent. Check your phone."}


@router.post("/api/transcribe/test")
def transcribe_test(body: dict = Body(default={})):
    with db.connect() as c:          # use what was just saved
        config.invalidate(); config.refresh(c)
    url = config._url(body.get("url")) or config.TRANSCRIBE_URL
    if not url:
        raise HTTPException(400, "Enter the speech-to-text server's address first.")
    try:
        targets.check(url)
    except targets.BadTarget as e:
        return {"ok": False, "message": str(e)}
    # The saved key only goes to the saved server; "" means send no key
    key = body.get("key") or (config.TRANSCRIBE_KEY if targets.same(url, config.TRANSCRIBE_URL) else "")
    with tempfile.TemporaryDirectory() as td:
        clip = os.path.join(td, "t.wav")
        try:
            subprocess.run(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-y", clip], timeout=30)
            t0 = time.time()
            media_text.transcribe_file(clip, url=url, model=body.get("model") or None, key=key, wait_min=1)
        except media_text.TranscribeError as e:
            return {"ok": False, "message": str(e)}
        except OSError:
            return {"ok": False, "message": "ffmpeg, which makes the sound for the test, can't be started. Update OneNAS, then test again."}
        except subprocess.TimeoutExpired:
            return {"ok": False, "message": "The NAS took more than half a minute to make the sound for the test. Try again when it's less busy."}
    return {"ok": True, "message": f"Connected: the server answered in {time.time() - t0:.1f}s"}


# ---------------------------------------------------------------- cloud drives
@router.post("/api/cloud")
def cloud_add(body: dict = Body(...)):
    with db.connect() as c:
        try:
            r = cloud.add(c, body)
        except cloud.CloudError as e:
            raise HTTPException(400, str(e))
    return cloud.public(r)


@router.delete("/api/cloud/{name}")
def cloud_remove(name: str):
    with db.connect() as c:
        cloud.remove(c, name)
    return {"ok": True}


@router.post("/api/cloud/{name}/test")
def cloud_test(name: str):
    with db.connect() as c:
        try:
            return {"ok": True, "message": cloud.test(c, name)}
        except cloud.CloudError as e:
            return {"ok": False, "message": str(e)}


@router.post("/api/cloud/sync")
def cloud_sync():
    with db.connect() as c:
        db.set_state(c, "cloud_requested", "1")
    return {"ok": True}
