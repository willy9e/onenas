"""System check: tries everything OneNAS depends on, for real, and says how to fix what doesn't work.

The page (web/src/check.ts) asks for the list, then runs them one at a time, so a slow one (an AI
model that has to load) doesn't hold up the rest. Each check returns a state (ok, warn, fail, or off
when it isn't set up), what it found, and what to do. Results are kept so the page can show the last
run, and they never hold a password, key or address's credentials.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests
from fastapi import APIRouter, HTTPException, Request

from . import accounts, backups, compact, config, db, extract, health, mail, mailer, notify, offsite, targets, updates

log = logging.getLogger("onenas.selfcheck")
router = APIRouter()
STATE_DIR = config.env("STATE_DIR", "/state")
Result = dict[str, Any]


def _r(state: str, said: str, fix: str = "", link: str = "") -> Result:
    return {"state": state, "said": said, "fix": fix, "link": link}


def ok(said: str) -> Result:
    return _r("ok", said)


def warn(said: str, fix: str = "", link: str = "") -> Result:
    return _r("warn", said, fix, link)


def fail(said: str, fix: str = "", link: str = "") -> Result:
    return _r("fail", said, fix, link)


def off(said: str, fix: str = "", link: str = "") -> Result:
    return _r("off", said, fix, link)


def _host(url: str) -> str:
    """An address without anything private in it."""
    try:
        p = urlsplit(url)
        return f"{p.hostname or '?'}{':' + str(p.port) if p.port else ''}"
    except ValueError:
        return "that address"


# ---------------------------------------------------------------- the NAS and OneNAS itself
def files() -> Result:
    root = config.DATA_ROOT
    try:
        n = len(os.listdir(root))
    except OSError as e:
        return fail(f"Can't read your files ({e.strerror}).", "Check NAS_ROOT in .env on the NAS, then run install.sh.")
    if not n:
        return fail("The folder OneNAS looks at is empty.", "Check NAS_ROOT in .env on the NAS, and that the drive is mounted. Then run install.sh.")
    p = os.path.join(root, f".onenas-check-{os.getpid()}")
    try:
        with open(p, "w") as f:
            f.write("ok")
        os.unlink(p)
    except OSError as e:
        return fail(f"Can read your files, but not write there ({e.strerror}).", "Filing, uploads and edits need this. If you set PUID and PGID in .env, that account needs to be able to write to the folder.")
    du = shutil.disk_usage(root)
    free = du.free / du.total
    text = f"Can read and write your files. {du.free / 1e9:,.0f} GB free ({free:.0%})."
    return ok(text) if free > 0.05 else warn(text, "Nearly full. Clean up shows what's safe to remove.", "#/cleanup")


def database() -> Result:
    at = time.time()
    with db.connect() as c:
        r = c.execute("SELECT pg_database_size(current_database()) AS b, (SELECT count(*) FROM items) AS n").fetchone()
    ms = (time.time() - at) * 1000
    text = f"{r['n']:,} files in the index, {r['b'] / 1e6:,.0f} MB. Answered in {ms:,.0f} ms."
    with db.connect() as c:
        room = compact.look(c)
    if room["running"]:
        return warn(text + " It's being compacted now.", "Search and the lists may pause for a few minutes until it's done.", "#/tasks")
    if room["worth"]:
        return warn(f"{text} About {room['free'] / 1e9:.1f} GB of that is empty room left by files that were removed from the index.",
                    "Compact it to give that space back to the drive. Search and the lists pause for a few minutes while it runs; nothing is lost.", "act:dbCompact")
    if ms >= 1500:
        return warn(text, "That's slow. If the NAS is busy with something else, try again later.", "#/tasks")
    if room["free"] >= compact.SOME:             # nothing wrong with it, but it's yours to take back whenever you like
        return _r("ok", f"{text} About {room['free'] / 1e9:.1f} GB of that is empty room. It's used again for new files, or Compact gives it back to the drive.", "", "act:dbCompact")
    return ok(text)


def workers() -> Result:
    now = time.time()
    with db.connect() as c:
        intake = db.get_state(c, "intake_alive") or "0"
        try:
            w = json.loads(db.get_state(c, "tasks:worker") or "{}").get("at") or 0
        except (ValueError, AttributeError):
            w = 0
        up = updates.info(c)["updater_online"]
    down = [n for n, good in (("worker", now - float(w) < 180), ("intake", intake.isdigit() and now - int(intake) < 180), ("updater", up),
                              ("backup", backups.info()["online"]), ("health", health.info()["online"])) if not good]
    if not down:
        return ok("The worker, inbox, updater, backup and drive health services are all running.")
    bad = [d for d in down if d in ("worker", "intake")]
    text = f"Not answering: {', '.join(down)}."
    fix = "Restart them on the Apps page. If that doesn't help, run install.sh on the NAS."
    return fail(text, fix, "#/apps") if bad else warn(text, fix, "#/apps")


def restarts() -> Result:
    """Containers the updater had to restart because they stopped answering (state/restarts.log)."""
    try:
        with open(os.path.join(config.env("STATE_DIR", "/state"), "restarts.log")) as f:
            rows = [ln.split() for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        rows = []
    week = [(at, n) for at, n in (r[:2] for r in rows if len(r) >= 2) if (datetime.now(timezone.utc) - datetime.fromisoformat(at.replace("Z", "+00:00"))).days < 7]
    if not week:
        return ok("Nothing had to be restarted this week.")
    names = ", ".join(sorted({n for _, n in week}))
    text = f"Restarted {len(week)} time{'s' if len(week) != 1 else ''} this week because it stopped answering: {names}."
    return warn(text, "Once is nothing to worry about. If it keeps happening, the NAS may be short of memory: the Apps page shows what uses it.", "#/apps") if len(week) >= 3 else ok(text)


def system() -> Result:
    """ffmpeg, LibreOffice and the rest, refreshed about monthly (updates.system_info)."""
    s = updates.system_info()
    if s["state"] == "failed":
        return warn(f"The last refresh of the system tools didn't work. {s['message']}", "Try it again in Settings → Updates. The log is in state/system-refresh.log on the NAS.", "#/settings/updates")
    if not s["auto"]:
        return off("The monthly refresh is off, so tools like ffmpeg and LibreOffice don't get security fixes.", "Turn it on in Settings → Updates.", "#/settings/updates")
    if not s["done"]:
        return ok("The first monthly refresh of the system tools runs tonight.")
    days = (datetime.now(timezone.utc) - datetime.fromisoformat(s["done"])).days
    text = f"System tools (ffmpeg, LibreOffice…) refreshed {'today' if days < 1 else f'{days} day' + ('s' if days != 1 else '') + ' ago'}."
    return ok(text) if days < 45 else warn(text, "It should happen about monthly. Press Refresh now.", "#/settings/updates")


def reading() -> Result:
    """Tika reads documents; LibreOffice draws thumbnails of Office files."""
    try:
        r = requests.put(f"{config.TIKA_URL}/tika/text", data=b"OneNAS check 4711", headers={"Accept": "text/plain", "Content-Type": "text/plain"}, timeout=30)
        good = r.ok and "4711" in r.text
    except requests.RequestException:
        good = False
    if not good:                         # resting while there's nothing to read, or only just started? give it time
        from . import reader
        with db.connect() as c:
            waking = reader.wake(c)
        for _ in range(24 if waking else 6):
            time.sleep(5)
            if extract.tika_up():
                return ok("Reads documents. The reader was resting (it stops while there's nothing to read) and started again in time." if waking
                          else "Reads documents. The reader was just starting.")
        if waking:
            return warn("The document reader was resting (it stops while there's nothing to read) and is still starting. New documents wait for it.",
                        "Press Again in a few minutes.", "#/apps")
        return fail("The document reader (Tika) isn't answering, so new documents can't be searched by their text.", "Restart it on the Apps page. It needs a minute to start.", "#/apps")
    try:
        os.makedirs(os.path.join(config.env("CACHE_DIR", "/cache")), exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=config.env("CACHE_DIR", "/cache")):
            pass
    except OSError as e:
        return warn(f"Reads documents, but can't save thumbnails ({e.strerror}).", "Check that the cache folder next to OneNAS can be written to.")
    if not shutil.which("soffice"):
        return warn("Reads documents. LibreOffice is missing, so Word and Excel files get no thumbnails.", "Install the newest version in Settings → Updates.", "#/settings/updates")
    return ok("Reads documents, and can save thumbnails.")


def drives() -> Result:
    h = health.info()
    if not h["drives"]:
        return off(h.get("note") or "No drive reports yet.")
    bad = [d for d in h["drives"] if d["status"] == "fail"]
    meh = [d for d in h["drives"] if d["status"] == "warn"]
    if bad:
        return fail(f"{', '.join(d['name'] for d in bad)}: failing.", "Copy anything that matters off it, and replace it soon.", "#/status")
    if meh:
        return warn(f"{', '.join(d['name'] for d in meh)}: needs attention.", "Open the drive on the Status page to see why.", "#/status")
    try:
        from . import storage
        lost = storage.overview()["unknown"]
    except Exception:
        lost = []
    if lost:
        return warn(f"{len(h['drives'])} drive{'s' if len(h['drives']) != 1 else ''} healthy, but OneNAS can't tell which drives {', '.join(lost[:4])} {'is' if len(lost) == 1 else 'are'} on, so a failing drive wouldn't be tied to {'it' if len(lost) == 1 else 'them'}.",
                    "Please report it: Settings → Drives & folders → Copy details gives the text to send.", "#/settings/drives")
    return ok(f"{len(h['drives'])} drive{'s' if len(h['drives']) != 1 else ''}, all healthy.")


# ---------------------------------------------------------------- safety
def backup() -> Result:
    b = backups.info()
    if not b["online"]:
        return fail("The backup service isn't running.", "Run install.sh once on the NAS to add it.")
    if not b["files"]:
        return warn("No backup yet.", "Press Back up now.", "#/settings/backups")
    last = b["files"][0]
    try:
        age = (datetime.now() - datetime.strptime(f"{last['day']} {last['time']}", "%Y-%m-%d %H:%M")).total_seconds() / 86400
    except ValueError:
        age = 0.0
    v = b["verify"]
    if v and v.get("ok") is False:
        return fail("The newest backup didn't restore when it was tested.", "Make a new one, then test it.", "#/settings/backups")
    if age > 2:
        return warn(f"The last backup is {age:.0f} days old.", "Press Back up now, and look at what it says.", "#/settings/backups")
    return ok(f"Last backup {last['day']} {last['time']}." + (" It was test-restored and works." if v and v.get("ok") else ""))


def off_site() -> Result:
    if not offsite.configured():
        return off("Not set up. A copy somewhere else survives fire, theft or a failed NAS.", "Pick where it goes and a passphrase.", "#/settings/offsite")
    name = f"onenas-test-{int(time.time())}.txt"
    try:
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, name), "w") as f:
                f.write("OneNAS off-site test\n")
            offsite._rclone(["copy", d, "safe:", "--include", name], timeout=120)
            got = offsite._rclone(["cat", f"safe:{name}"], timeout=120)
            offsite._rclone(["deletefile", f"safe:{name}"], timeout=120)
    except (RuntimeError, offsite.Slow) as e:
        return fail(f"Couldn't use it: {str(e)[:200]}", "Check the address, keys and passphrase.", "#/settings/offsite")
    if "OneNAS off-site test" not in got:
        return fail("Wrote a test file there but couldn't read it back.", "Check the passphrase hasn't changed.", "#/settings/offsite")
    return ok("Sent a test file there, read it back and deleted it.")


# ---------------------------------------------------------------- the AI, photos and video
def immich() -> Result:
    if not config.IMMICH_URL:
        return off("Not connected. Photos shows the ones in your folders.", "", "#/settings/immich")
    try:
        targets.check(config.IMMICH_URL)
        r = requests.post(f"{config.IMMICH_URL}/api/search/metadata", json={"page": 1, "size": 1}, headers={"x-api-key": config.IMMICH_API_KEY or ""}, timeout=10, allow_redirects=False)
        if r.status_code in (401, 403):
            return fail("Immich answered, but refused the API key.", "Make a new one in Immich: Account Settings → API Keys.", "#/settings/immich")
        r.raise_for_status()
    except (UnicodeError, requests.exceptions.InvalidHeader):
        return fail("The API key has a character in it that can't be in a key.", "Copy it again, all of it.", "#/settings/immich")
    except (targets.BadTarget, requests.RequestException):
        return fail(f"No answer from Immich at {_host(config.IMMICH_URL)}.", "Check that Immich is running, and its address.", "#/settings/immich")
    return ok("Connected, and the key works.")


def pictures() -> Result:
    from . import faces, pictures as pic
    parts = []
    if config.FACES:
        if not faces.available():
            return warn("The part that finds faces is missing.", "Install the newest version in Settings → Updates.", "#/settings/updates")
        parts.append("Finding faces works.")
    if not config.PICTURE_SEARCH:
        return off(" ".join([*parts, "Searching photos by what's in them is off."]), "Turn it on at the top of Photos.", "#/photos")
    if not pic.ready():
        return fail("Photo search is on, but its model isn't here.", "Turn it on again in Photos to download it.", "#/photos")
    try:
        pic.text_vector("a dog on the beach")
    except Exception as e:
        return fail(f"Photo search didn't start ({type(e).__name__}).", "Its processor may be too old for it. Turn it off in Photos' options.")
    with db.connect() as c:
        n = pic.state(c)["left"]
    return ok(" ".join([*parts, "Photo search works." + (f" {n:,} photos still to learn." if n else "")]))


def video() -> Result:
    from . import player
    chip = player.hw(fresh=True)
    try:
        s = player.speed_test()
    except (OSError, subprocess.SubprocessError):
        return fail("ffmpeg didn't work, so some videos can't be played.", "Install the newest version in Settings → Updates.", "#/settings/updates")
    cpu, fast = s["cpu"], s["chip"]
    if fast:
        text = f"The graphics chip converts 1080p {fast:g}× as fast as it plays (the processor alone: {cpu or 0:g}×)."
        return ok(text) if fast >= 1.5 else warn(text, "Slow for a graphics chip. Videos may stop to load.")
    said = f"The processor converts 1080p {cpu or 0:g}× as fast as it plays."
    why = {"none": "No graphics chip was found.", "off": "Using the graphics chip is turned off in Settings → Photos & media → Movies & books.",
           "denied": "There's a graphics chip, but OneNAS may not use it.", "failed": "There's a graphics chip, but it couldn't convert video.", "ok": "The graphics chip stopped partway."}[chip["state"]]
    fix = {"denied": f"Add RENDER_GID={chip['said'].split()[-1]} to .env on the NAS, then run install.sh." if chip["said"] else "",
           "failed": f"It said: {chip['said'][-160:]}" if chip["said"] else ""}.get(chip["state"], "")
    if cpu and cpu >= 1.5:
        return ok(f"{said} {why}") if chip["state"] in ("none", "off") else warn(f"{said} {why}", fix)
    return warn(f"{said} {why}", (fix + " " if fix else "") + "Videos your browser can't play as they are will stop to load. Pick 720p in the player, or save them as MP4 (H.264).")


# ---------------------------------------------------------------- getting things in and out
def email_in() -> Result:
    if not config.MAIL_ENABLED:
        return off("Email import is off.", "", "#/settings/inbox")
    try:
        n = mail.test(config.MAIL_HOST, config.MAIL_PORT or 993, config.MAIL_USER, config.MAIL_PASSWORD, config.MAIL_FOLDER)
    except mail.MailError as e:
        return fail(str(e)[:200], "Gmail and iCloud need an app password, not your normal one.", "#/settings/inbox")
    return ok(f"Signed in to your email: {n:,} message{'' if n == 1 else 's'} in {config.MAIL_FOLDER or 'INBOX'}.")


def email_out() -> Result:
    if not mailer.ready():
        return off("Sending email isn't set up. Password resets and the weekly summary need it.", "", "#/settings/reset")
    try:
        mailer.sign_in()
    except mailer.SendError as e:
        return fail(str(e), "", "#/settings/reset")
    return ok("Signed in to the server that sends email.")


def alerts() -> Result:
    if not notify.enabled():
        return off("Alerts are off.", "Pick how to get them. ntfy is free and needs no account.", "#/settings/alerts")
    if not config.ONENAS_URL:
        extra = " They can't link back here until you fill in the address you open OneNAS at."
    else:
        extra = ""
    errors = []
    for ch in notify.channels():
        try:
            notify._send_one(ch, "OneNAS test", "Alerts are working.", None, "test", "default")
        except notify.NotifyError as e:
            errors.append(f"{ch[3]}: {str(e)[:120]}")
    if errors:
        return fail("; ".join(errors), "Check its settings.", "#/settings/alerts")
    return _r("warn" if extra else "ok", "Sent you a test alert. You should have it by now." + extra, "", "#/settings/alerts" if extra else "")


def cloud_drives() -> Result:
    from . import cloud
    with db.connect() as c:
        rs = cloud.remotes(c)
        if not rs:
            return off("No cloud drives connected.", "", "#/settings/cloud")
        bad, fix = [], []
        for r in rs:
            try:
                cloud.test(c, r["name"])
            except cloud.NoRclone as e:
                return fail(str(e), "Install the newest version in Settings → Updates.", "#/settings/updates")
            except Exception as e:
                bad.append(f"{r['name']}: {str(e)[:120]}")
                fix.append("Check that the NAS reaches the internet, then try again." if isinstance(e, cloud.Unreachable) else
                           "Its sign-in may have expired. Remove it and connect it again; files already copied stay.")
    if bad:
        return fail("; ".join(bad), " ".join(dict.fromkeys(fix)), "#/settings/cloud")
    return ok(f"{len(rs)} cloud drive{'s' if len(rs) != 1 else ''} connected.")


def editor() -> Result:
    from . import addon_services, addons
    with db.connect() as c:
        have = "docedit" in addons.installed(c, max_age=0)
    if not have:
        return off("The Document editor add-on isn't installed.", "", "#/addons")
    try:
        up = requests.get("http://docedit/healthcheck", timeout=5).text.strip() == "true"
    except requests.RequestException:
        up = False
    if up:
        return ok("Its server is running.")
    st = addon_services.status("docedit")
    if st["error"]:
        return fail(f"Its server didn't start: {str(st['error'])[-200:]}", "It needs about 2 GB of free memory.", "#/addons")
    if st["waiting"] or st["pulling"]:
        return warn("Its server is still downloading (about 1.5 GB).", "Check again in a few minutes.")
    return fail("Its server isn't answering.", "Restart it on the Apps page. It takes a minute or two to start.", "#/apps")


CHECKS: dict[str, tuple[str, str, Callable[[], Result]]] = {
    "files": ("Your files", "folder", files),
    "database": ("Database", "status", database),
    "workers": ("Background services", "tasks", workers),
    "restarts": ("Restarts", "history", restarts),
    "system": ("System tools", "box", system),
    "reading": ("Reading documents", "file", reading),
    "drives": ("Drives", "drive", drives),
    "backup": ("Backups", "shield", backup),
    "offsite": ("Off-site copy", "cloud", off_site),
    "pictures": ("Faces and photo search", "photo", pictures),
    "immich": ("Immich", "photo", immich),
    "video": ("Playing videos", "film", video),
    "alerts": ("Alerts", "bell", alerts),
    "email_in": ("Email import", "mail", email_in),
    "email_out": ("Sending email", "mail", email_out),
    "cloud": ("Cloud drives", "cloud", cloud_drives),
    "editor": ("Document editor", "pen", editor),
}


def _checks() -> dict[str, tuple[str, str, Callable[[], Result]]]:
    from . import addons
    return {**CHECKS, **{k: v for x in addons.active() for k, v in x.checks.items()}}


def _last(conn) -> dict[str, Any]:
    try:
        v = json.loads(db.get_state(conn, "selfcheck") or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _row(k: str, last: dict[str, Any]) -> dict[str, Any]:
    name, icon, _ = _checks()[k]
    r = last.get(k) or {}
    return {"key": k, "name": name, "icon": icon, "state": r.get("state"), "said": r.get("said") or "", "fix": r.get("fix") or "", "link": r.get("link") or "",
            "at": r.get("at"), "seconds": r.get("seconds")}


def _owner() -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can do that")


@router.get("/api/selfcheck")
def listing():
    _owner()
    from . import __version__
    with db.connect() as c:
        last = _last(c)
    return {"version": __version__, "checks": [_row(k, last) for k in _checks()]}


@router.post("/api/selfcheck/{key}")
def run(key: str, request: Request):
    _owner()
    if key not in _checks():
        raise HTTPException(404, "No such check")
    at = time.time()
    try:
        r = _checks()[key][2]()
    except Exception as e:
        log.warning("check %s: %s", key, e, exc_info=True)
        r = fail(f"The check itself stopped: {type(e).__name__}.", "See the web container's log on the Apps page.", "#/apps")
    r = {**r, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seconds": round(time.time() - at, 1)}
    with db.connect() as c, c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(7411)")          # several can finish at once
        db.set_state(c, "selfcheck", json.dumps({**_last(c), key: r}))
        return _row(key, {key: r})
