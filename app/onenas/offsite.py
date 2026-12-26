"""Off-site backup: after each nightly backup, copy it somewhere that isn't this NAS (Backblaze B2,
Wasabi, Amazon S3, Cloudflare R2, MinIO, or another NAS over SFTP), so a fire, theft or a failed
array doesn't take the backups with it.

Everything sent is encrypted first with a passphrase you choose (rclone crypt: XSalsa20-Poly1305),
so the storage company can't read it. Without the passphrase the copies can't be restored: keep it
in your password manager. File names stay readable (onenas-2026-12-21_0300.dump.bin) so you can
tell copies apart. Only OneNAS's own backup files are ever deleted there, to keep the newest N.

To restore by hand on any computer with rclone, see `README.md` → Off-site backup."""
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from . import activity, config, db

log = logging.getLogger("onenas.offsite")
router = APIRouter()
BACKUP_DIR = os.environ.get("BACKUPS_MOUNT", "/backups")
DUMP = re.compile(r"^onenas-(\d{4}-\d{2}-\d{2}_\d{4})\.dump$")
KINDS = {"s3": "S3-compatible storage (Backblaze B2, Wasabi, Amazon S3, Cloudflare R2, MinIO)", "sftp": "Another computer or NAS over SFTP"}
ASKS_EVERY = 30                             # seconds between two looks at whether an rclone that may be stopped is to be (stopped_when)
_lock = threading.Lock()
_stop = threading.local()                   # .when: what says that the rclone this thread runs is to end


def configured():
    k = config.OFFSITE_KIND
    if not config.OFFSITE_PASSPHRASE or len(config.OFFSITE_PASSPHRASE) < 10:
        return False
    if k == "s3":
        return bool(config.OFFSITE_BUCKET and config.OFFSITE_KEY_ID and config.OFFSITE_SECRET)
    if k == "sftp":
        return bool(config.OFFSITE_HOST and config.OFFSITE_USER and config.OFFSITE_SECRET)
    return False


def _obscure(s):
    try:
        r = subprocess.run(["rclone", "obscure", "-"], input=s, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:            # it asks nobody anything: that's the NAS itself
        raise Slow("The NAS is too busy to begin with it. Try again in a few minutes") from None
    if r.returncode:
        raise RuntimeError("rclone obscure failed")
    return r.stdout.strip()


def _env():
    """rclone settings as environment variables: nothing secret is written to disk."""
    e = {"RCLONE_CONFIG": "/dev/null"}
    k = config.OFFSITE_KIND
    if k == "s3":
        e.update({"RCLONE_CONFIG_OFF_TYPE": "s3", "RCLONE_CONFIG_OFF_PROVIDER": "Other",
                  "RCLONE_CONFIG_OFF_ACCESS_KEY_ID": config.OFFSITE_KEY_ID, "RCLONE_CONFIG_OFF_SECRET_ACCESS_KEY": config.OFFSITE_SECRET,
                  "RCLONE_CONFIG_OFF_ENDPOINT": config.OFFSITE_ENDPOINT or "", "RCLONE_CONFIG_OFF_REGION": config.OFFSITE_REGION or "",
                  "RCLONE_CONFIG_OFF_NO_CHECK_BUCKET": "true"})
        base = f"off:{config.OFFSITE_BUCKET}/{config.OFFSITE_PATH}".rstrip("/")
    else:
        e.update({"RCLONE_CONFIG_OFF_TYPE": "sftp", "RCLONE_CONFIG_OFF_HOST": config.OFFSITE_HOST,
                  "RCLONE_CONFIG_OFF_PORT": str(config.OFFSITE_PORT or 22), "RCLONE_CONFIG_OFF_USER": config.OFFSITE_USER,
                  "RCLONE_CONFIG_OFF_PASS": _obscure(config.OFFSITE_SECRET), "RCLONE_CONFIG_OFF_SHELL_TYPE": "none"})
        base = f"off:{config.OFFSITE_PATH or 'onenas-backups'}".rstrip("/")
    if config.env("OFFSITE_TEST_DIR"):            # the tests: a local folder stands in for the storage
        e.update({"RCLONE_CONFIG_OFF_TYPE": "local"})
        base = "off:" + config.env("OFFSITE_TEST_DIR")
    e.update({"RCLONE_CONFIG_SAFE_TYPE": "crypt", "RCLONE_CONFIG_SAFE_REMOTE": base,
              "RCLONE_CONFIG_SAFE_PASSWORD": _obscure(config.OFFSITE_PASSPHRASE),
              "RCLONE_CONFIG_SAFE_FILENAME_ENCRYPTION": "off", "RCLONE_CONFIG_SAFE_DIRECTORY_NAME_ENCRYPTION": "false"})
    # Your files (offsite_files.py): beside the backups, in files/, with their names encrypted too
    e.update({"RCLONE_CONFIG_FILES_TYPE": "crypt", "RCLONE_CONFIG_FILES_REMOTE": base + "/files",
              "RCLONE_CONFIG_FILES_PASSWORD": e["RCLONE_CONFIG_SAFE_PASSWORD"],
              "RCLONE_CONFIG_FILES_FILENAME_ENCRYPTION": "standard", "RCLONE_CONFIG_FILES_DIRECTORY_NAME_ENCRYPTION": "true"})
    return e


class Slow(Exception):
    """The storage (or the NAS itself) took longer than it was given. On purpose no RuntimeError, which is what the storage said:
    where that may be passed over (an old copy it won't delete), not hearing from it mustn't be."""


class NotThere(RuntimeError):
    """The storage answered: that folder isn't there. Nothing was ever put in it, which can be as it should be."""


class Stopped(Exception):
    """rclone was ended before it was done, because what it was at isn't wanted for now (stopped_when)."""


@contextmanager
def stopped_when(so):
    """Within this, an rclone that this thread runs is ended once so() says so, and _rclone raises Stopped. so() is asked every
    ASKS_EVERY seconds, for hours: it keeps nothing meanwhile, and doesn't raise. With None nothing is asked, as outside of this."""
    _stop.when = so
    try:
        yield
    finally:
        _stop.when = None


def _until(cmd, timeout, env, so):
    """What subprocess.run does for _rclone, for an rclone that may be stopped. It's told to end and given a minute for it, not
    killed at once: it gives up the upload it's in the middle of then, so that nothing of that one stays there."""
    ends = time.monotonic() + timeout
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", env=env) as p:
        try:
            while True:
                try:
                    out, err = p.communicate(timeout=max(0, min(ASKS_EVERY, ends - time.monotonic())))
                    return subprocess.CompletedProcess(cmd, p.returncode, out, err)
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= ends:
                        raise
                    if so():
                        p.terminate()
                        try:
                            p.communicate(timeout=60)
                        except subprocess.TimeoutExpired:
                            pass
                        raise Stopped() from None
        finally:
            p.kill()                         # however this ends, it isn't left running (nothing happens to one that has ended)


def _rclone(args, timeout=3600):
    env = {**os.environ, **_env()}
    tries = [] if "--retries" in args else ["--retries", "3"]
    cmd = ["rclone", *args, *tries, "--low-level-retries", "5", "--stats", "0"]
    try:
        if so := getattr(_stop, "when", None):
            r = _until(cmd, timeout, env, so)
        else:
            r = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)      # it names files in whatever letters they have
    except subprocess.TimeoutExpired:
        raise Slow(_too_long(timeout)) from None
    if r.returncode:
        msg = r.stderr.strip().splitlines()          # not what it had put out: that's names, and all there is when the NAS ended it (short of memory)
        why = _plain(msg[-1] if msg else "rclone failed")
        raise NotThere(why) if r.returncode == 3 or "directory not found" in why else RuntimeError(why)       # 3: rclone's own number for it
    return r.stdout


def _too_long(seconds):
    """What to say when the time was up: minutes are for a question, hours are for copying."""
    if seconds < 3600:
        return f"The storage didn't answer in {seconds // 60} minutes, so OneNAS stopped waiting"
    h = seconds // 3600
    return f"It took longer than {h} hour{'s' if h != 1 else ''}, so OneNAS stopped it"


# What's wrong with the storage itself, in OneNAS's own words, and what rclone says then
AT_FAULT = {"The key ID or secret isn't right, or can't write to that bucket": ("SignatureDoesNotMatch", "InvalidAccessKeyId", "403"),
            "That bucket doesn't exist": ("NoSuchBucket", "404"),
            "The SFTP name or password isn't right": ("ssh: handshake failed", "unable to authenticate"),
            "Couldn't reach the storage": ("no such host", "connection refused", "i/o timeout")}


def _plain(m):
    """rclone's error, without anything secret and in fewer words."""
    for s in (config.OFFSITE_SECRET, config.OFFSITE_KEY_ID, config.OFFSITE_PASSPHRASE):
        if s:
            m = m.replace(s, "•••")
    m = re.sub(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d +((ERROR|NOTICE|CRITICAL) *: *)?", "", m)
    for fault, words in AT_FAULT.items():
        if any(w in m for w in words):
            return f"{fault} ({m[:160]})"
    return m[:300]


@contextmanager
def _connection(conn):
    """The database connection that was given, or with None one for just this. A copy takes hours: the pages need the
    connections meanwhile, and one that was kept is gone by the end when the database has restarted."""
    if conn is not None:
        yield conn
    else:
        with db.connect() as c:
            yield c


def _status(conn, **kw):
    kw["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connection(conn) as c:
        db.set_state(c, "offsite_status", json.dumps(kw))


def status(conn):
    try:
        s = json.loads(db.get_state(conn, "offsite_status") or "null")
    except ValueError:
        s = None
    return s


def local_backups():
    try:
        names = sorted((n for n in os.listdir(BACKUP_DIR) if DUMP.match(n)), reverse=True)
    except OSError:
        return []
    return names


def _just_restored(conn):
    """Nobody has said yet that the files are here (movein.py): until then the copies there are the old NAS's."""
    from . import changes
    return (changes.held(conn) or {}).get("by") == "move"


def _to_send(conn, force=False):
    """The backup that would go now: the newest, unless it has gone already (force: that one again). Else None."""
    if not configured() or _just_restored(conn):
        return None
    newest = local_backups()[:1]
    if not newest or (not force and db.get_state(conn, "offsite_last") == newest[0]):
        return None
    return newest[0]


def send(conn, force=False):
    """Send the newest backup if it hasn't gone yet, then keep the newest OFFSITE_KEEP there. conn: None, so that none is
    kept while it goes (_connection)."""
    with _connection(conn) as c:
        dump = _to_send(c, force)
    if not dump or not _lock.acquire(blocking=False):
        return None
    try:
        _status(conn, state="running", message=f"Sending {dump}", file=dump)
        from . import tasks
        stem = dump[:-5]
        files = [n for n in (dump, stem + ".env", stem + ".settings.json") if os.path.exists(os.path.join(BACKUP_DIR, n))]
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("\n".join(files) + "\n")
            listing = f.name
        try:
            t0 = time.time()
            with tasks.running("offsite", dump):
                _rclone(["copy", BACKUP_DIR, "safe:", "--files-from", listing], timeout=24 * 3600)       # it can't go on with half a file: cut short, it begins anew
            tasks.done("offsite", 1)
        finally:
            os.unlink(listing)
        kept = prune()
        with _connection(conn) as c:
            db.set_state(c, "offsite_last", dump)
        size = os.path.getsize(os.path.join(BACKUP_DIR, dump))
        _status(conn, state="done", message=f"Sent {dump} in {max(1, int(time.time() - t0))} s", file=dump, bytes=size, kept=kept)
        activity.log("system", f"Sent backup {dump} off-site", who="")
        return True
    except Exception as e:
        why = str(e)[:300]
        _status(conn, state="failed", message=why, file=dump)
        log.warning("off-site backup failed: %s", e)
    finally:
        _lock.release()
    try:                 # after the lock: it can take a minute, and Send now is to start in the meantime
        from . import notify
        if notify.enabled() and "backup" in config.NOTIFY_EVENTS and _first(conn, "offsite:fail"):
            notify.tell("Off-site backup failed", why, "#/settings/backups", "backup", "high")
    except Exception:
        pass
    return False


def _first(conn, key):
    """Whether this alert hasn't gone yet in the last day."""
    from . import notify
    with _connection(conn) as c:
        return notify._once(c, key, 24)


def prune():
    """Keep the newest OFFSITE_KEEP backups there. Returns how many are kept."""
    out = _rclone(["lsf", "safe:", "--files-only"], timeout=600)
    there = sorted({m.group(1) for m in (re.match(r"^(onenas-\d{4}-\d{2}-\d{2}_\d{4})\.", n) for n in out.splitlines()) if m}, reverse=True)
    keep = max(1, config.OFFSITE_KEEP)
    for stem in there[keep:]:
        for ext in (".dump", ".env", ".settings.json"):
            try:
                _rclone(["deletefile", f"safe:{stem}{ext}"], timeout=300)
            except RuntimeError:
                pass
    return min(len(there), keep)


def settle(conn):
    """Whoever sends a backup holds the lock from before it says "running" until it has said how that went. With
    the lock free, "running" is what a restart (an update, a power cut) left behind: say that it was cut short."""
    if (status(conn) or {}).get("state") != "running" or not _lock.acquire(blocking=False):
        return
    try:
        s = status(conn) or {}               # asked again: one that was just ending has said so by now
        if s.get("state") == "running":
            again = " OneNAS tries again within minutes." if _to_send(conn) else ""
            _status(conn, **{**s, "state": "failed", "message": f"Sending {s.get('file') or 'a backup'} was cut short when OneNAS restarted.{again}"})
    finally:
        _lock.release()


def start(every=900):
    from . import offsite_files

    def look(c):
        config.refresh(c)
        settle(c)
        offsite_files.settle(c)

    def loop():
        time.sleep(60)
        while True:
            try:
                with db.connect() as c:
                    look(c)                           # here too: one that ended while the database was away couldn't say how it went
                send(None)
                offsite_files.run(None)               # your chosen folders, nightly
            except Exception as e:
                log.info("off-site check failed: %s", e)
            time.sleep(every)
    try:
        with db.connect() as c:
            look(c)                                   # at once, not in a minute: nothing is being copied yet
    except Exception as e:
        log.info("off-site check failed: %s", e)
    threading.Thread(target=loop, name="offsite", daemon=True).start()


# ---------------------------------------------------------------- Settings → Backups
@router.get("/api/offsite")
def get_offsite():
    with db.connect() as c:
        s = status(c)
        last = db.get_state(c, "offsite_last")
    return {"configured": configured(), "kind": config.OFFSITE_KIND, "status": s, "last": last, "kinds": KINDS,
            "newest_local": (local_backups() or [None])[0]}


@router.post("/api/offsite/test")
def test(request: Request):
    """Write, read back and delete a small file there, through the encryption."""
    if not configured():
        raise HTTPException(400, "Fill in where to send backups, and a passphrase of at least 10 characters")
    name = f"onenas-test-{int(time.time())}.txt"
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, name), "w").write("OneNAS off-site test\n")
        try:
            _rclone(["copy", d, "safe:", "--include", name], timeout=120)
            got = _rclone(["cat", f"safe:{name}"], timeout=120)
            _rclone(["deletefile", f"safe:{name}"], timeout=120)
        except (RuntimeError, Slow) as e:
            raise HTTPException(400, str(e))
    if "OneNAS off-site test" not in got:
        raise HTTPException(400, "Wrote a test file but couldn't read it back")
    activity.log("system", "Tested off-site backup", request)
    return {"ok": True}


@router.post("/api/offsite/send")
def send_now(request: Request):
    if not configured():
        raise HTTPException(400, "Off-site backup isn't set up")
    if not local_backups():
        raise HTTPException(400, "There's no backup to send yet")
    # send() keeps quiet when it has nothing to do, and by then the answer has said that a backup is on its way
    with db.connect() as c:
        if _just_restored(c):
            raise HTTPException(409, "After a restore, nothing is sent off-site until you've said your files are here: press Finish the move on Home.")
    if _lock.locked():
        raise HTTPException(409, "A backup is already on its way there. This page shows how it goes.")

    threading.Thread(target=lambda: send(None, force=True), daemon=True).start()
    activity.log("system", "Started sending the newest backup off-site", request)
    return {"ok": True}
