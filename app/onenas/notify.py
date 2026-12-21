"""Phone notifications: ntfy, Pushover, Telegram, or a webhook (e.g. Home Assistant).

Alerts (each sent once, then not again for a while):
  backup   a scheduled backup (Time Machine, File History, …) is overdue
  disk     the NAS is over 90% full
  update   a new OneNAS version is out
Daily digest at NOTIFY_DIGEST_HOUR (only when there's something to say):
  due      things due or ending in the next NOTIFY_DUE_DAYS days
  review   filing suggestions waiting in Review, and files sitting in the inbox
"""
import json
import logging
from datetime import datetime

import requests

from . import analytics, config, db

log = logging.getLogger("onenas.notify")


class NotifyError(Exception):
    pass


def enabled():
    p = config.NOTIFY_PROVIDER
    if p == "ntfy":
        return bool(config.NOTIFY_URL)
    if p == "pushover":
        return bool(config.NOTIFY_TOKEN and config.NOTIFY_USER)
    if p == "telegram":
        return bool(config.NOTIFY_TOKEN and config.NOTIFY_USER)
    if p == "webhook":
        return bool(config.NOTIFY_URL)
    return False


def _link(path=""):
    return f"{config.ONENAS_URL}/{path.lstrip('/')}" if config.ONENAS_URL else None


def send(title, body, path="", event="test", priority="default"):
    """Send one message through the configured provider. Raises NotifyError."""
    p, url = config.NOTIFY_PROVIDER, _link(path)
    try:
        if p == "ntfy":
            h = {"Title": title.encode("utf-8"), "Tags": {"backup": "warning", "disk": "warning"}.get(event, "file_folder"),
                 "Priority": priority}
            if url:
                h["Click"] = url
            if config.NOTIFY_TOKEN:
                h["Authorization"] = f"Bearer {config.NOTIFY_TOKEN}"
            r = requests.post(config.NOTIFY_URL, data=body.encode("utf-8"), headers=h, timeout=15)
        elif p == "pushover":
            d = {"token": config.NOTIFY_TOKEN, "user": config.NOTIFY_USER, "title": title, "message": body,
                 "priority": 1 if priority == "high" else 0}
            if url:
                d["url"], d["url_title"] = url, "Open OneNAS"
            r = requests.post("https://api.pushover.net/1/messages.json", data=d, timeout=15)
        elif p == "telegram":
            text = f"*{_tg(title)}*\n{_tg(body)}" + (f"\n[Open OneNAS]({url})" if url else "")
            r = requests.post(f"https://api.telegram.org/bot{config.NOTIFY_TOKEN}/sendMessage",
                              json={"chat_id": config.NOTIFY_USER, "text": text, "parse_mode": "MarkdownV2",
                                    "disable_web_page_preview": True}, timeout=15)
        elif p == "webhook":
            r = requests.post(config.NOTIFY_URL, json={"title": title, "message": body, "event": event, "url": url},
                              timeout=15)
        else:
            raise NotifyError("Notifications are off")
    except requests.RequestException as e:
        raise NotifyError(f"Couldn't reach the notification service ({type(e).__name__})")
    if r.status_code >= 400:
        raise NotifyError(f"The notification service said no ({r.status_code}): {r.text[:160]}")


def _tg(s):
    """Escape for Telegram MarkdownV2."""
    for ch in r"\_*[]()~`>#+-=|{}.!":
        s = s.replace(ch, "\\" + ch)
    return s


def _once(conn, key, every_hours):
    """True if this alert hasn't been sent in the last `every_hours` (and records it)."""
    row = conn.execute("SELECT at FROM notify_log WHERE key=%s AND at > now() - make_interval(hours => %s)",
                       (key, every_hours)).fetchone()
    if row:
        return False
    conn.execute("INSERT INTO notify_log (key) VALUES (%s) ON CONFLICT (key) DO UPDATE SET at = now()", (key,))
    return True


def alerts(conn):
    """Messages that go out as soon as something happens."""
    out = []
    ev = set(config.NOTIFY_EVENTS)
    vol = db.get_state(conn, "analytics_volume")
    vol = json.loads(vol) if vol else None
    if vol and "backup" in ev:
        for b in vol.get("backups", []):
            if analytics.backup_status(b) == "serious" and _once(conn, f"backup:{b['path']}", 72):
                days = (datetime.now().timestamp() - b["last"]) / 86400
                out.append((f"Backup overdue: {b['name']}", f"{b['kind']} hasn't backed up in {days:.0f} days.",
                            "#/analytics", "backup", "high"))
    if vol and "disk" in ev and vol.get("disk"):
        d = vol["disk"]
        pct = d["used"] / d["total"] * 100 if d["total"] else 0
        if pct >= 90 and _once(conn, "disk:90", 24):
            out.append(("NAS almost full", f"{pct:.0f}% used, {analytics_fmt(d['free'])} free.", "#/analytics", "disk", "high"))
    if "disk" in ev:
        from . import health
        for d in health.info()["drives"]:
            if d["status"] in ("warn", "fail") and _once(conn, f"drive:{d['serial'] or d['device']}:{d['status']}", 24 * 7 if d["status"] == "warn" else 24):
                what = "is failing" if d["status"] == "fail" else "needs attention"
                out.append((f"Drive {what}: {d['name']}", "; ".join(d["notes"])[:300] or "See Status for details.",
                            "#/status", "disk", "high" if d["status"] == "fail" else "default"))
    if "backup" in ev:
        from . import backups
        v = backups.info().get("verify")
        if v and v.get("ok") is False and _once(conn, f"verify:{v.get('at')}", 24 * 30):
            out.append(("A backup didn't restore", v.get("message") or "See Status → Backups.", "#/status", "backup", "high"))
    if "update" in ev:
        latest = db.get_state(conn, "update_latest") or ""
        from . import updates, __version__
        if latest and updates.ver(latest) and updates.ver(latest) > updates.ver(__version__) and _once(conn, f"update:{latest}", 24 * 365):
            out.append((f"OneNAS {latest} is available", "Install it from Settings → Updates.", "#/settings/updates", "update", "default"))
    return out


def digest(conn):
    """The daily summary, or None if there's nothing worth sending."""
    ev = set(config.NOTIFY_EVENTS)
    lines = []
    if "due" in ev:
        rows = conn.execute(
            "SELECT coalesce(title, name) AS t, expires FROM items WHERE expires BETWEEN current_date AND current_date + %s "
            "ORDER BY expires LIMIT 6", (config.NOTIFY_DUE_DAYS,)).fetchall()
        n = conn.execute("SELECT count(*) AS n FROM items WHERE expires BETWEEN current_date AND current_date + %s",
                         (config.NOTIFY_DUE_DAYS,)).fetchone()["n"]
        if n:
            lines.append(f"{n} due in the next {config.NOTIFY_DUE_DAYS} days:")
            lines += [f"• {r['expires']:%b %d}: {r['t']}" for r in rows]
            if n > len(rows):
                lines.append(f"• …and {n - len(rows)} more")
    if "review" in ev:
        pending = conn.execute("SELECT count(*) AS n FROM suggestions WHERE status='pending'").fetchone()["n"]
        if pending:
            lines.append(f"{pending} filing suggestion{'s' if pending != 1 else ''} waiting in Review.")
        inbox = config.INBOX_FOLDER.strip("/") if config.INBOX_FOLDER else ""
        if inbox:
            n = conn.execute("SELECT count(*) AS n FROM items WHERE path LIKE %s",
                             (inbox.replace("%", r"\%").replace("_", r"\_") + "/%",)).fetchone()["n"]
            if n:
                lines.append(f"{n} file{'s' if n != 1 else ''} in {inbox}.")
    if not lines:
        return None
    return ("OneNAS daily summary", "\n".join(lines), "#/deadlines" if "due" in ev else "#/review")


def analytics_fmt(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


def run(conn, now=None):
    """Called by the worker every few minutes. Returns how many messages went out."""
    if not enabled():
        return 0
    now = now or datetime.now()
    msgs = alerts(conn)
    if now.hour == config.NOTIFY_DIGEST_HOUR and _once(conn, f"digest:{now.date()}", 23):
        d = digest(conn)
        if d:
            msgs.append((*d, "digest", "default"))
    sent = 0
    for title, body, path, event, prio in msgs:
        try:
            send(title, body, path, event, prio)
            sent += 1
        except NotifyError as e:
            log.warning("notification failed: %s", e)
            db.set_state(conn, "notify_error", str(e)[:300])
    if sent:
        db.set_state(conn, "notify_error", "")
    return sent
