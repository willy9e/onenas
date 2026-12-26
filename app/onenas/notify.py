"""Phone notifications: ntfy, Pushover, Telegram, or a webhook (e.g. Home Assistant).

Alerts (each sent once, then not again for a while; one that no place takes is kept for a later round):
  backup   a scheduled backup (Time Machine, File History, …) is overdue
  disk     the NAS is over 90% full
  update   a new OneNAS version is out
  signin   a browser OneNAS hasn't seen before signs in, or several wrong passwords in a row
Watched searches (a bell on a saved search) send new matches as they're found.
Daily digest at NOTIFY_DIGEST_HOUR (only when there's something to say):
  due      things due or ending in the next NOTIFY_DUE_DAYS days
  review   filing suggestions waiting in Review, and files sitting in the inbox
"""
import json
import logging
from datetime import datetime
from typing import Any

import requests

from . import analytics, config, db

log = logging.getLogger("onenas.notify")


class NotifyError(Exception):
    pass


def _main_ok():
    p = config.NOTIFY_PROVIDER
    if p in ("ntfy", "webhook"):
        return bool(config.NOTIFY_URL)
    if p in ("pushover", "telegram"):
        return bool(config.NOTIFY_TOKEN and config.NOTIFY_USER)
    return False


def channels() -> list[tuple[str, str, str, str]]:
    """Every place an alert goes: (kind, url or token, token or user, label). The main provider
    (NOTIFY_PROVIDER), plus ntfy, Pushover and email set up besides it."""
    out = []
    if _main_ok():
        p = config.NOTIFY_PROVIDER
        out.append((p, config.NOTIFY_URL if p in ("ntfy", "webhook") else config.NOTIFY_TOKEN,
                    config.NOTIFY_TOKEN if p == "ntfy" else config.NOTIFY_USER, p))
    if config.NTFY_URL and not (config.NOTIFY_PROVIDER == "ntfy" and config.NTFY_URL == config.NOTIFY_URL):
        out.append(("ntfy", config.NTFY_URL, config.NTFY_TOKEN, "ntfy"))
    if config.PUSHOVER_TOKEN and config.PUSHOVER_USER and not (config.NOTIFY_PROVIDER == "pushover" and config.PUSHOVER_USER == config.NOTIFY_USER):
        out.append(("pushover", config.PUSHOVER_TOKEN, config.PUSHOVER_USER, "Pushover"))
    if config.NOTIFY_EMAIL:
        from . import mailer
        if mailer.ready():
            out.append(("email", config.NOTIFY_EMAIL, "", "email"))
    return out


def enabled():
    return bool(channels())


def _link(path=""):
    return f"{config.ONENAS_URL}/{path.lstrip('/')}" if config.ONENAS_URL else None


NAMES = {"ntfy": "ntfy", "pushover": "Pushover", "telegram": "Telegram", "webhook": "the webhook", "email": "email"}


def names(chans) -> list[str]:
    """What each place is called in a sentence. Of two of a kind, the second is the one under "Also send the same alerts to"."""
    kinds = [ch[0] for ch in chans]
    return [NAMES[k] if kinds.count(k) == 1 else f"the {'second' if k in kinds[:n] else 'first'} {NAMES[k]} {'topic' if k == 'ntfy' else 'key'}"
            for n, k in enumerate(kinds)]


def send(title, body, path="", event="test", priority="default") -> list[tuple[str, str]]:
    """Send one message to every place set up (channels()). Raises NotifyError if none got it; one that fails while
    another works is logged, not raised. Hands back how it went at each, for whoever can say so: (the place's name, why
    it didn't get it or "")."""
    chans = channels()
    if not chans:
        raise NotifyError("Notifications are off")
    went = []
    for ch, name in zip(chans, names(chans)):
        try:
            _send_one(ch, title, body, _link(path), event, priority)
            went.append((name, ""))
        except NotifyError as e:
            went.append((name, str(e) or "it couldn't be sent"))
            log.warning("alert not sent to %s: %s", ch[3], e)
    if all(why for _, why in went):
        raise NotifyError("; ".join(f"{ch[3]}: {why}" for ch, (_, why) in zip(chans, went)))
    return went


def missed(went) -> str:
    """Of what send() hands back: the places that didn't get it and why, for a page to say. "" when each of them did."""
    return " ".join(f"Not sent to {name}: {why.rstrip('.')}." for name, why in went if why)


def _send_one(ch, title, body, url, event, priority):
    kind, a, b, _label = ch
    try:
        if kind == "ntfy":
            h = {"Title": title.encode("utf-8"), "Tags": {"backup": "warning", "disk": "warning", "space": "warning"}.get(event, "file_folder"),
                 "Priority": priority}
            if url:
                h["Click"] = url.encode("utf-8")
            if b:
                if not b.isascii():                  # it goes in a header, which takes plain letters only
                    raise NotifyError("The access token has a character in it that can't be in a token. Copy it again, all of it")
                h["Authorization"] = f"Bearer {b}"
            r = requests.post(a, data=body.encode("utf-8"), headers=h, timeout=15)
        elif kind == "pushover":
            d = {"token": a, "user": b, "title": title, "message": body, "priority": 1 if priority == "high" else 0}
            if url:
                d["url"], d["url_title"] = url, "Open OneNAS"
            r = requests.post("https://api.pushover.net/1/messages.json", data=d, timeout=15)
        elif kind == "telegram":
            text = f"*{_tg(title)}*\n{_tg(body)}" + (f"\n[Open OneNAS]({url})" if url else "")
            r = requests.post(f"https://api.telegram.org/bot{a}/sendMessage",
                              json={"chat_id": b, "text": text, "parse_mode": "MarkdownV2",
                                    "disable_web_page_preview": True}, timeout=15)
        elif kind == "webhook":
            r = requests.post(a, json={"title": title, "message": body, "event": event, "url": url}, timeout=15)
        elif kind == "email":
            from . import mailer
            try:
                mailer.send(a, f"OneNAS: {title}", body + (f"\n\n{url}" if url else ""))
            except Exception as e:
                raise NotifyError(f"Couldn't send the email ({e})")
            return
        else:
            raise NotifyError("unknown channel")
    except (requests.RequestException, ValueError) as e:     # ValueError: two dots in a row in the address, which requests doesn't look for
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
    out: list[Any] = []
    ev = set(config.NOTIFY_EVENTS)
    vol = db.get_state(conn, "analytics_volume")
    vol = json.loads(vol) if vol else None
    if vol and "backup" in ev:
        for b in analytics.told_backups(conn, vol):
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
        fc = analytics.forecast(conn)
        if fc["days_left"] is not None and fc["days_left"] < 60 and _once(conn, "space:forecast", 24 * 7):
            out.append(("The NAS will be full in about " + (f"{fc['days_left']} days" if fc["days_left"] > 1 else "a day"),
                        f"It's been filling by about {analytics_fmt(fc['per_day'])} a day; at that rate it's full around {fc['full_on']}.",
                        "#/analytics", "space", "default"))
    if "disk" in ev:
        from . import health
        for d in health.info()["drives"]:
            if d["status"] in ("warn", "fail") and _once(conn, f"drive:{d['serial'] or d['device']}:{d['status']}", 24 * 7 if d["status"] == "warn" else 24):
                what = "is failing" if d["status"] == "fail" else "needs attention"
                out.append((f"Drive {what}: {d['name']}", "; ".join(d["notes"])[:300] or "See Status for details.",
                            "#/status", "disk", "high" if d["status"] == "fail" else "default"))
    if "disk" in ev:
        from . import storage
        for p in storage.pool_problems(storage.overview()):
            if _once(conn, f"pool:{p['name']}:{p['state']}", 24):
                what = {"degraded": "is degraded", "rebuilding": "is rebuilding", "inactive": "has stopped", "failed": "has failed"}.get(p["state"], f"is {p['state']}")
                missing = (p["want"] or 0) - (p["have"] or 0)
                body = (f"{missing} of its {p['want']} drives {'is' if missing == 1 else 'are'} missing. " if missing > 0 else "") + \
                    ("It's copying data onto a drive now; keep the NAS on until it's done." if p["state"] == "rebuilding"
                     else "Your files are still there, but there's less protection until it's repaired in the NAS's storage manager.")
                out.append((f"Storage pool {p['name']} {what}", body, "#/status", "disk", "default" if p["state"] == "rebuilding" else "high"))
    if "disk" in ev:
        from . import integrity
        seen = int(db.get_state(conn, "integrity_alerted") or 0)
        new = integrity.new_issues(conn, seen)
        if new:
            db.set_state(conn, "integrity_alerted", str(new[-1]["id"]))
            out += integrity.alerts(new)        # "A file changed by itself", "A file can't be read"
    if "backup" in ev:
        from . import backups
        v = backups.info().get("verify")
        if v and v.get("ok") is False and _once(conn, f"verify:{v.get('at')}", 24 * 30):
            out.append(("A backup didn't restore", v.get("message") or "See Status → Backups.", "#/status", "backup", "high"))
    if "signin" in ev:
        out += signin_alerts(conn)
    if "due" in ev:
        from . import expiry
        out += expiry.alerts(conn)
        from . import automations
        out += automations.alerts(conn)
    out += watch_alerts(conn)
    from . import prefs
    if prefs.owner_prefs(conn)["apps.alerts"]:
        from . import apps
        for name in apps.listing()["updates"]:
            if _once(conn, f"app-update:{name}", 24 * 14):
                out.append((f"Update available: {name}", "A newer image is published for this app. Update it the way you installed it.",
                            "#/apps", "update", "default"))
    if "update" in ev:
        latest = db.get_state(conn, "update_latest") or ""
        from . import __version__, updates
        if latest and updates.ver(latest) and updates.ver(latest) > updates.ver(__version__) and _once(conn, f"update:{latest}", 24 * 365):
            out.append((f"OneNAS {latest} is available", "Install it from Settings → Updates.", "#/settings/updates", "update", "default"))
    return out


def signin_alerts(conn):
    """New browsers signing in, and runs of wrong passwords, since the last look."""
    out: list[Any] = []
    last = int(db.get_state(conn, "notify_activity_id") or 0)
    top = conn.execute("SELECT coalesce(max(id), 0) AS m FROM activity").fetchone()["m"]
    if not last:                              # first run: start from now, don't replay history
        db.set_state(conn, "notify_activity_id", top)
        return out
    rows = conn.execute("SELECT id, at, kind, detail, ip, agent, who FROM activity WHERE id > %s AND kind IN ('signin', 'signin_failed') "
                        "ORDER BY id LIMIT 500", (last,)).fetchall()
    db.set_state(conn, "notify_activity_id", top)
    for r in rows:
        if r["kind"] != "signin":
            continue
        seen = conn.execute("""SELECT 1 FROM activity WHERE kind = 'signin' AND id < %s AND agent IS NOT DISTINCT FROM %s
                               AND who = %s AND at > now() - interval '180 days' LIMIT 1""", (r["id"], r["agent"], r["who"])).fetchone()
        if not seen:
            who = f"{r['who']} signed in" if r["who"] else "New sign-in"
            out.append((f"{who} from {r['agent'] or 'an unknown browser'}",
                        f"{r['detail']}, from {r['ip'] or 'an unknown address'}. If this wasn't you, sign it out in Settings → Activity "
                        "and change the password.", "#/settings/security", "signin", "high"))
    fails = [r for r in rows if r["kind"] == "signin_failed"]
    if len(fails) >= 3 and _once(conn, "signin:fails", 6):
        ips = sorted({r["ip"] or "?" for r in fails})
        out.append((f"{len(fails)} wrong sign-in attempts", f"From {', '.join(ips[:5])}. OneNAS makes an address wait after 5 wrong "
                    "passwords. See Settings → Activity.", "#/settings/security", "signin", "high"))
    return out


# Every filter a search can be saved with (routes/search._search). One that is missing here is dropped
# from the watch, which then tells of new files the search itself would never list. How the results
# are sorted and how many come are the watch's own.
WATCH_KEYS = ("q", "kind", "category", "tag", "doc_type", "correspondent", "folder", "ext", "date_from", "date_to", "size_min", "size_max",
              "not_kind", "not_category", "sensitive", "person")


# How long a new file has to match. Most do when they come in, many only a while later: once their text is read, the AI
# has given them a category, tags or a sender, or their faces are known. One that's tagged after half a year isn't news.
WATCH_DAYS = 30


def watch_alerts(conn):
    """Saved searches with the bell on: the files that came in since it was switched on, match now and weren't told of
    yet (watch_told). watch_last_id is where the bell was switched on, and later the last file whose time is up."""
    out: list[Any] = []
    conn.execute("UPDATE saved_searches SET watch_last_id = (SELECT coalesce(max(id), 0) FROM items) WHERE watch AND watch_last_id IS NULL")
    watched = conn.execute("SELECT id, name, params, watch_last_id FROM saved_searches WHERE watch").fetchall()
    if not watched:
        return out
    from . import prefs
    from .routes import common
    # Search's options, "Never show these kinds" and categories: the search page leaves those out unless the search itself
    # asks for a kind, an ending or a category (withDefaults in search.ts). The bell counts what that page lists, so it does
    # the same. Saved searches are everybody's, and the alerts are the owner's: so are the options
    mine = prefs.owner_prefs(conn)
    no_kinds, no_categories = (",".join(str(x) for x in mine.get(k) or []) for k in ("search.exclude_kinds", "search.exclude_categories"))
    for s in watched:
        last = s["watch_last_id"]
        first = conn.execute("SELECT min(id) AS m FROM items WHERE id > %s AND added_at > now() - make_interval(days => %s)",
                             (last, WATCH_DAYS)).fetchone()["m"]
        old = conn.execute("SELECT max(id) AS m FROM items WHERE id > %s" + (" AND id < %s" if first else ""),
                           (last, first) if first else (last,)).fetchone()["m"]
        if old:                                       # their time is up: the next look begins after them
            last = old
            conn.execute("UPDATE saved_searches SET watch_last_id = %s WHERE id = %s", (last, s["id"]))
            conn.execute("DELETE FROM watch_told WHERE search_id = %s AND item_id <= %s", (s["id"], last))
        if not first:
            continue
        p: dict[str, Any] = {k: str(v) for k, v in (s["params"] or {}).items() if k in WATCH_KEYS}   # its filters, as text
        usual = {**({"not_kind": no_kinds} if no_kinds and not (p.get("kind") or p.get("ext")) else {}),
                 **({"not_category": no_categories} if no_categories and not p.get("category") else {})}
        try:
            where, params = common.build_where(common._filters(**{**p, **usual, "q": p.get("q", "").strip(), "_kw_filter": True}))
            new = conn.execute(f"""WITH told AS (INSERT INTO watch_told (search_id, item_id)
                                                 SELECT %s, id FROM items WHERE id > %s AND added_at > now() - make_interval(days => %s) {where}
                                                 ON CONFLICT DO NOTHING RETURNING item_id)
                                   SELECT coalesce(nullif(title, ''), name) AS name, count(*) OVER () AS n
                                   FROM items JOIN told ON item_id = id ORDER BY id DESC LIMIT 3""", (s["id"], last, WATCH_DAYS, *params)).fetchall()
        except Exception as e:
            log.info("watched search %s failed: %s", s["id"], e)
            continue
        if new:
            n = new[0]["n"]
            names = ", ".join(r["name"] for r in new) + (f" and {n - 3} more" if n > 3 else "")
            q = "&".join(f"{k}={requests.utils.quote(v)}" for k, v in p.items())
            out.append((f"{n} new in “{s['name']}”", names[:300], f"#/search?{q}", "watch", "default"))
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


# An alert is written down as told while it's made (_once, a reminder's sent_at, where the sign-ins were read up to). One
# that no place took, the alert service or the internet being away at that minute, is kept and goes out at a later
# round: for this many days, and no more than this many of them
KEEP_DAYS = 7
KEEP_MOST = 50


def _waiting(kept, now):
    """The alerts no place has taken yet, each with when it was made: (title, body, path, event, priority, at)."""
    try:
        rows = json.loads(kept or "[]")
    except ValueError:
        rows = []
    return [tuple(r) for r in rows if isinstance(r, list) and len(r) == 6 and now.timestamp() - r[5] < KEEP_DAYS * 86400]


def waiting(conn) -> int:
    """How many alerts are kept to go out later, for Settings to say beside the last error."""
    return len(_waiting(db.get_state(conn, "notify_unsent"), datetime.now()))


def tell(title, body, path="", event="test", priority="default") -> str:
    """send() for an alert that's made between two rounds, the moment something happens: a backup that failed, files through
    an upload link. One that no place takes just now is kept for the next round, as the round's own are. Hands back why it
    has to wait, or ""."""
    try:
        send(title, body, path, event, priority)
        return ""
    except NotifyError as e:
        log.warning("notification failed: %s", e)
        why = str(e)
    # Not among those the round keeps: it may be at it just now, in the other container, and writes those anew when it's done
    with db.connect() as c:
        c.execute("INSERT INTO state (key, value) VALUES ('notify_late', %s) "
                  "ON CONFLICT (key) DO UPDATE SET value = concat_ws(',', state.value, EXCLUDED.value)",
                  (json.dumps([title, body, path, event, priority, datetime.now().timestamp()]),))
    return why


def run(conn, now=None):
    """Called by the worker every few minutes. Returns how many messages went out."""
    if not enabled():
        return 0
    now = now or datetime.now()
    kept = db.get_state(conn, "notify_unsent")
    held = _waiting(kept, now)
    msgs = alerts(conn)
    if now.hour == config.NOTIFY_DIGEST_HOUR and _once(conn, f"digest:{now.date()}", 23):
        d = digest(conn)
        if d:
            msgs.append((*d, "digest", "default"))
            held = [m for m in held if m[3] != "digest"]               # an earlier day's summary that still waits has had its day
    late = conn.execute("DELETE FROM state WHERE key = 'notify_late' RETURNING value").fetchone()       # what tell() kept since the last round
    held += _waiting(f"[{late['value']}]" if late else None, now)
    # The new ones first, then those that wait. At the first that no place takes, the rest aren't tried in this round: each
    # would wait for its answer in turn. That one goes last: if it's the message itself they refuse, it isn't in the others' way
    line: list[tuple[Any, ...]] = [*((*m, None) for m in msgs), *held]
    sent, n, last, why = 0, 0, [], ""
    went: list[tuple[str, str]] = []
    try:
        for n, (title, body, path, event, prio, at) in enumerate(line):
            # one that comes late says when it's from: "in 3 days" and "95% used" were true then
            went = send(title, body + (f"\n(From {datetime.fromtimestamp(at):%b %-d, %H:%M}: it couldn't be sent then.)" if at else ""), path, event, prio)
            sent += 1
        n = len(line)
    except NotifyError as e:
        log.warning("notification failed: %s", e)
        last, why = [line[n]], str(e)[:300]
    finally:
        left = [[*m[:5], m[5] or now.timestamp()] for m in (*line[n + 1:], *last)]
        if len(left) > KEEP_MOST:
            left = sorted(left, key=lambda m: m[5])[-KEEP_MOST:]
        if json.dumps(left) != (kept or "[]"):
            db.set_state(conn, "notify_unsent", json.dumps(left))
    if why:
        db.set_state(conn, "notify_error", why)
    elif sent:           # a place that didn't take it while another did: said, too, or nobody would notice that it doesn't work
        db.set_state(conn, "notify_error", missed(went)[:300])
    return sent


# ---------------------------------------------------------------- the weekly email
def _size(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def weekly_text(conn):
    """The week in OneNAS, as plain text: new files, what got filed, what's waiting, coming up,
    backups and drives."""
    from . import backups, expiry, offsite, offsite_files
    L = []
    new = conn.execute("SELECT count(*) AS n, coalesce(sum(size), 0) AS b FROM items WHERE added_at > now() - interval '7 days'").fetchone()
    tops = conn.execute("""SELECT split_part(path, '/', 1) AS f, count(*) AS n FROM items WHERE added_at > now() - interval '7 days'
                           GROUP BY 1 ORDER BY 2 DESC LIMIT 4""").fetchall()
    L.append(f"New this week: {new['n']:,} file{'s' if new['n'] != 1 else ''} ({_size(new['b'])})"
             + (" — " + ", ".join(f"{t['f']} {t['n']}" for t in tops) if tops and new["n"] else ""))
    filed = conn.execute("SELECT count(*) AS n FROM moves WHERE moved_at > now() - interval '7 days' AND undone_at IS NULL AND suggestion_id IS NOT NULL").fetchone()["n"]
    pending = conn.execute("SELECT count(*) AS n FROM suggestions WHERE status = 'pending'").fetchone()["n"]
    L.append(f"Filed: {filed}. Waiting in Review: {pending}.")
    soon = [x for x in expiry.upcoming(conn, days=14, past=0)]
    if soon:
        L += ["", "Coming up in the next two weeks:"]
        L += [f"  {x['expires']:%a %b %-d}  {x['label']}: {x['title'] or x['name']}" + (f" (${float(x['amount']):,.2f})" if x.get("amount") else "") for x in soon[:10]]
        if len(soon) > 10:
            L.append(f"  …and {len(soon) - 10} more")
    L.append("")
    try:
        files = backups.listing()
        L.append(f"Backups: newest {files[0]['day']} {files[0]['time']}, {len(files)} kept." if files else "Backups: none found yet. Check Settings → Backups.")
    except Exception:
        pass
    try:
        st = offsite.status(conn)
        if offsite.configured() and st:
            L.append(f"Off-site: {st.get('message', '')} ({st.get('state')}).")
        st = offsite_files._shown(conn)[0] if offsite_files.configured() else None
        if st and st.get("state"):
            L.append(f"Your chosen folders off-site: {st.get('message', '')}" + ("" if st["state"] == "held" else f" ({st['state']})."))
    except Exception:
        pass
    try:
        from . import health
        bad = [d for d in health.info().get("drives", []) if d.get("status") in ("warn", "fail")]
        L.append(f"Drives: {len(bad)} need attention." if bad else "Drives: all healthy.")
    except Exception:
        pass
    try:
        import shutil
        du = shutil.disk_usage(config.DATA_ROOT)
        L.append(f"Space: {_size(du.free)} free of {_size(du.total)}.")
    except OSError:
        pass
    url = (config.ONENAS_URL or "").rstrip("/")
    if url:
        L += ["", f"Open OneNAS: {url}"]
    return "\n".join(L)


def weekly(conn, force=False, now=None):
    """Monday morning (after 7, NAS time), once a week. Returns True if sent."""
    from . import mailer, reset
    if not (config.WEEKLY_EMAIL or force):
        return False
    to = config.WEEKLY_EMAIL_TO or reset.recovery_email(conn)
    if not to or not mailer.ready():
        if force:
            raise mailer.SendError("Set an address for the weekly email, and set up sending email (Settings → Accounts → Password reset by email)")
        return False
    now = now or datetime.now()
    week = now.strftime("%G-W%V")
    if not force and (now.weekday() != 0 or now.hour < 7 or db.get_state(conn, "weekly_sent") == week):
        return False
    mailer.send(to, f"OneNAS this week ({now:%b %-d})", weekly_text(conn))
    if not force:
        db.set_state(conn, "weekly_sent", week)
    return True
