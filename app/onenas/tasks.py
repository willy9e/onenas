"""What OneNAS is doing right now, what's waiting its turn, and the CPU and memory it uses.

Each process that works in the background (worker, intake, web) says what it's on: running() around
a job, note() with the file it's at, done() with how many it finished. A small thread per process
(start()) writes that to the state table, with the container's own CPU and memory, every 5 seconds
while there's work and every 30 when there isn't. The Tasks page and the sidebar read it (/api/tasks,
/api/tasks/now); how much is waiting is counted from the files themselves, so it's always true.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, addons, config, db, memo

log = logging.getLogger("onenas.tasks")
router = APIRouter()

PROCESSES = ("worker", "intake", "web")
RECENT = 20              # a job that did something this many seconds ago still counts as being worked on
STALE = 150              # no word from a process for this long: it isn't running (or is stuck)
STATE_DIR = os.environ.get("STATE_DIR", "/state")

# key -> (name shown, icon, what it does, needs the AI)
TASKS: dict[str, tuple[str, str, str, bool]] = {
    "update": ("Updating OneNAS", "repeat", "Downloading and starting the new version", False),
    "backup": ("Backing up", "cloud", "OneNAS's database and settings, nightly", False),
    "scan": ("Looking for new files", "folder", "Checks every folder for files added, changed or removed", False),
    "compact": ("Compacting the database", "status", "Gives the room left by removed files back to the drive (System check). Search and the lists pause meanwhile", False),
    "read": ("Reading files", "file", "Text, dates and details from new and changed files (with OCR for scans)", False),
    "ai": ("Tagging and filing", "ask", "Each file's kind, sender, date, amount, tags and a folder for it (by the AI, if you added it)", True),
    "inbox": ("Inbox", "camera", "New scans and files dropped in the inbox", False),
    "mail": ("Email", "bell", "Attachments from the connected mailbox", False),
    "ocr": ("Making PDFs searchable", "search", "PDFs you asked to make searchable", False),
    "faces": ("Finding faces", "users", "Looks for people in photos, for the People page", False),
    "thumbs": ("Making thumbnails", "photo", "Ahead of time, so folders and photos open with their pictures ready", False),
    "photo_text": ("Reading text in photos", "eye", "Signs, receipts and labels, so search finds them", False),
    "similar": ("Comparing photos", "similar", "Fingerprints for Similar photos", False),
    "meaning": ("Learning what files are about", "search", "So search finds them by meaning, not only by their words", False),
    "pictures": ("Learning what's in photos", "photo", "So you can search photos by what's in them, like “dog on the beach”", False),
    "library": ("Sorting the library", "film", "Movies, TV, books and audiobooks: titles, covers and descriptions", False),
    "automations": ("Automations", "wand", "Your “when this arrives, do that” rules", False),
    "sensitive": ("Checking for sensitive photos", "shield", "So they can be blurred or hidden", True),
    "transcribe": ("Transcribing recordings", "music", "Speech in audio and video, so search finds it", False),
    "captions": ("Describing Immich photos", "photo", "So you can search photos by what's in them", True),
    "versions": ("Keeping earlier versions", "history", "A copy of each document when it changes", False),
    "verify": ("Bit-rot check", "shield", "Re-reads stored files to catch damage", False),
    "import": ("Importing", "upload", "A Google Takeout or iCloud export", False),
    "cloud": ("Copying from cloud drives", "cloud", "Connected cloud drives, onto the NAS", False),
    "offsite": ("Off-site backup", "cloud", "Sends the newest backup and your chosen folders away from home", False),
    "measure": ("Measuring the NAS", "chart", "Sizes of every folder, for Analytics (daily)", False),
    "small": ("Small jobs", "more", "Search words, dates in documents, tidier names, and add-ons", False),
}

_lock = threading.Lock()
_now: dict[str, dict[str, Any]] = {}         # jobs running in this process: key -> {since, detail, thread}
_did: dict[str, float] = {}                  # key -> when it last finished something
_last_detail: dict[str, str] = {}
_counts: dict[str, int] = {}                 # finished since the last write
_paused = threading.Event()
_holds = 0                                   # how many of the worker's loops wait for whoever is using OneNAS (holding)
_local = threading.local()
_started = False


# ---------------------------------------------------------------- what a job calls
@contextmanager
def running(key: str, detail: str = "") -> Iterator[None]:
    beat()
    before = getattr(_local, "key", None)
    _local.key = key
    m0 = _mem_bytes()
    with _lock:
        _now[key] = {"since": time.time(), "detail": detail}
    try:
        yield
    finally:
        _local.key = before
        m1 = _mem_bytes()
        with _lock:
            _now.pop(key, None)
            if m0 is not None and m1 is not None:
                # This container's memory when the job ended, and the most it grew during one run. Other
                # threads' jobs are in it too, so it points at a job more than it measures one.
                was = _mem_by.get(key) or {"peak": 0, "grew": 0}
                _mem_by[key] = {"peak": max(was["peak"], m1), "grew": max(was["grew"], m1 - m0)}


_mem_by: dict[str, dict[str, int]] = {}
_beat = 0.0


def beat() -> None:
    """Still getting through the work: what the container's health check looks at (alive.py)."""
    global _beat
    if time.time() - _beat < 15:
        return
    _beat = time.time()
    try:
        from . import alive
        with open(alive.FILE, "w"):
            pass
    except OSError:
        pass


# ---------------------------------------------------------------- quiet when there's nothing to do
_woke = 0.0


def wake() -> None:
    """Something was changed in the page: the background loops look again now instead of at their next
    slow turn. At most one note every ten seconds."""
    global _woke
    if time.time() - _woke < 10:
        return
    _woke = time.time()
    try:
        with db.connect() as c:
            db.set_state(c, "wake", str(int(_woke)))
    except Exception:
        pass


def idle_wait(conn, short: float, quiet_passes: int, most: float = 120.0) -> None:
    """Sleep between passes that found nothing: `short` at first, and after a few quiet passes up to
    `most`, looking every ten seconds only at whether anything was asked for or changed."""
    beat()
    if quiet_passes < 5:
        time.sleep(short)
        return
    was = db.get_state(conn, "wake")
    end = time.time() + most
    while time.time() < end:
        time.sleep(10)
        beat()
        r = {x["key"]: x["value"] for x in conn.execute("SELECT key, value FROM state WHERE key IN ('wake', 'scan_requested', 'analytics_requested', 'mail_requested')")}
        if r.get("wake") != was or "1" in (r.get("scan_requested"), r.get("analytics_requested"), r.get("mail_requested")):
            return


RESTS: list[Callable[[], Any]] = []       # called every minute in each process: give back memory nobody's using
OFTEN: list[Callable[[], Any]] = []       # called every 15 seconds


def note(detail: str) -> None:
    """The file the job on this thread is at."""
    beat()
    key = getattr(_local, "key", None)
    if key:
        with _lock:
            if key in _now:
                _now[key]["detail"] = detail
            _last_detail[key] = detail


def done(key: str, n: int) -> None:
    if n > 0:
        with _lock:
            _counts[key] = _counts.get(key, 0) + n
            _did[key] = time.time()


# ---------------------------------------------------------------- pause, only at night, and how much CPU
# What can be paused. Looking for new files, backups, email and keeping earlier versions carry on.
PAUSABLE = ("read", "ai", "ocr", "faces", "thumbs", "photo_text", "similar", "pictures", "meaning", "library", "sensitive", "transcribe",
            "captions", "verify", "measure")
CONTROL: dict[str, Any] = {"paused_until": None, "night_all": False, "night": [23, 7], "jobs": {}, "cpu": 100}
_control: dict[str, Any] = dict(CONTROL)
_cpus_set: int | None = None


def load_control(conn) -> dict[str, Any]:
    global _control
    _control = {**CONTROL, **_json(db.get_state(conn, "task_control"))}
    return _control


def is_night(c: dict[str, Any], hour: int | None = None) -> bool:
    a, b = (int(x) % 24 for x in c["night"])
    h = time.localtime().tm_hour if hour is None else hour
    return a <= h < b if a < b else (h >= a or h < b)


def why_not(key: str, c: dict[str, Any] | None = None) -> str:
    """Why this job isn't to run now ("" when it may)."""
    c = c or _control
    if key not in PAUSABLE:
        return ""
    if float(c.get("paused_until") or 0) > time.time():
        return "Paused"
    mode = c["jobs"].get(key) or ("night" if c["night_all"] else "")
    if mode == "auto":
        return ""
    if mode == "off":
        return "You paused this one"
    if mode == "night" and not is_night(c):
        return f"Waits for tonight ({c['night'][0]}:00 to {c['night'][1]}:00)"
    return ""


def limit_cpu(percent: int) -> int:
    """Keep this process, and the helpers it starts (OCR, ffmpeg, LibreOffice), on some of the cores."""
    global _cpus_set
    allc = sorted(range(os.cpu_count() or 1))
    want = max(1, round(len(allc) * max(5, min(100, percent)) / 100))
    if want == _cpus_set or not hasattr(os, "sched_setaffinity") or (_cpus_set is None and want >= len(allc)):
        return want
    for tid in os.listdir("/proc/self/task"):              # one call per thread; new ones take after these
        try:
            os.sched_setaffinity(int(tid), allc[-want:])
        except (OSError, ValueError):
            pass
    _cpus_set = want
    return want


def run(key: str, fn: Callable[..., Any], *args: Any) -> int:
    """Run one batch of a job, counted and shown while it runs. Returns how many it did."""
    if why_not(key):
        return 0
    with running(key):
        n = int(fn(*args) or 0)
    done(key, n)
    return n


_idle: dict[tuple[str, str], float] = {}


def run_rested(key: str, fn: Callable[..., Any], *args: Any) -> int:
    """run(), but a job that had nothing to do isn't asked again for a minute. For the loop that goes
    through many small jobs: while one has a backlog, the others' "anything new?" would be asked
    after every batch, and some of those questions read the whole index."""
    k = (key, getattr(fn, "__qualname__", str(fn)))
    if time.time() < _idle.get(k, 0.0):
        return 0
    n = run(key, fn, *args)
    _idle[k] = 0.0 if n else time.time() + 60
    return n


def run_for(key: str, fn: Callable[..., Any], *args: Any, seconds: float = 15.0) -> int:
    """run_rested(), but batch after batch for up to `seconds`. For quick jobs on this NAS's own processor
    (photo search, thumbnails, faces) that share a loop with others: one small batch a turn meant a
    backlog of thousands moved at the pace of the slowest job in the loop."""
    k = (key, getattr(fn, "__qualname__", str(fn)))
    if time.time() < _idle.get(k, 0.0):
        return 0
    end, total = time.time() + seconds, 0
    while True:
        n = run(key, fn, *args)
        total += n
        if not n:
            _idle[k] = time.time() + 60
            break
        if time.time() >= end or _paused.is_set():
            break
    return total


@contextmanager
def holding() -> Iterator[None]:
    """The heavy jobs are waiting because someone is using OneNAS (background.wait_while_busy). Two of the worker's loops
    do: it's over when the last of them goes on."""
    global _holds
    with _lock:
        _holds += 1
        _paused.set()
    try:
        yield
    finally:
        with _lock:
            _holds -= 1
            if not _holds:
                _paused.clear()


# ---------------------------------------------------------------- CPU and memory of this container
def _read(path: str) -> str:
    with open(path) as f:
        return f.read()


def _cpu_seconds() -> float | None:
    """CPU time this container has used, its helpers (LibreOffice, ffmpeg) included."""
    try:
        for line in _read("/sys/fs/cgroup/cpu.stat").splitlines():
            if line.startswith("usage_usec"):
                return int(line.split()[1]) / 1e6
    except (OSError, ValueError, IndexError):
        pass
    try:
        return int(_read("/sys/fs/cgroup/cpuacct/cpuacct.usage")) / 1e9
    except (OSError, ValueError):
        return None


def _mem_bytes() -> int | None:
    """Memory in use, without the file cache the system can take back (as `docker stats` counts it)."""
    for used, stat, field in (("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory.stat", "inactive_file"),
                              ("/sys/fs/cgroup/memory/memory.usage_in_bytes", "/sys/fs/cgroup/memory/memory.stat", "total_inactive_file")):
        try:
            cache = next((int(x.split()[1]) for x in _read(stat).splitlines() if x.split()[0] == field), 0)
            return max(0, int(_read(used)) - cache)
        except (OSError, ValueError, IndexError):
            continue
    return None


def _mem_total() -> int | None:
    try:
        return int(next(x for x in _read("/proc/meminfo").splitlines() if x.startswith("MemTotal")).split()[1]) * 1024
    except (OSError, ValueError, StopIteration):
        return None


# ---------------------------------------------------------------- the reporting thread
def snapshot() -> dict[str, Any]:
    t = time.time()
    with _lock:
        jobs = [{"key": k, "since": v["since"], "detail": v["detail"], "active": True} for k, v in _now.items()]
        have = set(_now)
        jobs += [{"key": k, "since": at, "detail": _last_detail.get(k, ""), "active": False}
                 for k, at in _did.items() if k not in have and t - at < RECENT]
        mem_by = {k: dict(v) for k, v in _mem_by.items()}
    return {"at": t, "jobs": jobs, "paused": _paused.is_set(), "mem_by": mem_by}


def flush(conn) -> None:
    """Add what's been finished to this ten minutes' counts."""
    with _lock:
        counts = dict(_counts)
        _counts.clear()
    for k, n in counts.items():
        conn.execute("""INSERT INTO task_counts (key, slot, n) VALUES (%s, date_bin('10 minutes', now(), 'epoch'::timestamptz), %s)
                        ON CONFLICT (key, slot) DO UPDATE SET n = task_counts.n + EXCLUDED.n, at = now()""", (k, n))


def start(process: str) -> None:
    global _started
    if _started:
        return
    _started = True
    try:
        with db.connect() as c0:
            load_control(c0)                               # before the first job, not five seconds in
    except Exception:
        pass

    def loop() -> None:
        cpu, at, wrote, had, pruned, checked, rested = _cpu_seconds(), time.time(), 0.0, True, 0.0, 0.0, time.time()
        while True:
            time.sleep(5)
            try:
                if OFTEN and int(time.time() / 5) % 3 == 0:
                    for often in OFTEN:
                        try:
                            often()
                        except Exception as e:
                            log.info("%s: %s", getattr(often, "__name__", "often"), e)
                if time.time() - rested >= 60:
                    rested = time.time()
                    from . import faces, meaning, pictures
                    for rest in (meaning.rest, pictures.rest, faces.rest, *RESTS):
                        try:
                            rest()
                        except Exception as e:
                            log.info("rest: %s", e)
                if time.time() - checked >= 10:
                    checked = time.time()
                    with db.connect() as c:
                        ctl = load_control(c)
                    if process != "web":                  # pages always get the whole NAS
                        limit_cpu(int(ctl.get("cpu") or 100))
                snap = snapshot()
                busy = bool(snap["jobs"])
                if not busy and not had and time.time() - wrote < 60:
                    continue
                c2, t2 = _cpu_seconds(), time.time()
                snap["cpu"] = round(max(0.0, c2 - cpu) / max(0.1, t2 - at) * 100, 1) if c2 is not None and cpu is not None else None
                snap["mem"] = _mem_bytes()
                cpu, at = c2, t2
                with db.connect() as c:
                    db.set_state(c, f"tasks:{process}", json.dumps(snap))
                    flush(c)
                    if t2 - pruned > 3600:
                        c.execute("DELETE FROM task_counts WHERE slot < now() - interval '8 days'")
                        pruned = t2
                wrote, had = t2, busy
            except Exception as e:
                log.info("couldn't report tasks: %s", e)
    threading.Thread(target=loop, name="tasks", daemon=True).start()


# ---------------------------------------------------------------- reading it back
def _json(raw: str | None) -> dict[str, Any]:
    try:
        v = json.loads(raw or "null")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _file(name: str) -> dict[str, Any]:
    try:
        return _json(_read(os.path.join(STATE_DIR, name)))
    except OSError:
        return {}


def _processes(conn) -> dict[str, dict[str, Any]]:
    rows = {r["key"][6:]: _json(r["value"]) for r in conn.execute("SELECT key, value FROM state WHERE key LIKE 'tasks:%%'")}
    return {p: rows[p] for p in PROCESSES if rows.get(p)}


def _jobs(conn, procs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """What's being worked on, from every process and from the services that keep their own status."""
    t = time.time()
    out: dict[str, dict[str, Any]] = {}
    for p in procs.values():
        if t - float(p.get("at") or 0) > STALE:
            continue
        for j in p.get("jobs") or []:
            if j.get("key") in TASKS:
                out[j["key"]] = {"key": j["key"], "detail": str(j.get("detail") or ""), "active": bool(j.get("active"))}
    from . import backups
    bk = backups.said() or {}           # (not the file as it is: a "running" that's left there on a full disk isn't one)
    if bk.get("state") == "running":
        out["backup"] = {"key": "backup", "detail": str(bk.get("message") or ""), "active": True}
    up = _file("update-status.json")
    if up.get("state") == "running":
        out["update"] = {"key": "update", "detail": str(up.get("message") or ""), "active": True}
    order = list(TASKS)
    return sorted(out.values(), key=lambda j: (not j["active"], order.index(j["key"])))


def _containers(procs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """OneNAS's containers with their CPU (percent of one core) and memory (bytes): live for the ones
    that report themselves, up to a minute old for the rest (from the updater, as on Apps)."""
    from . import apps
    rows = apps.listing()["apps"]
    project = next((a["project"] for a in rows if a["service"] == "worker" and "onenas" in a["image"]), "")
    t = time.time()
    label = {"web": "Pages", "worker": "Background work", "intake": "Inbox, email and scans", "db": "Database", "tika": "Document reader (Tika)",
             "backup": "Backups", "health": "Drive health", "updater": "Updater", "docedit": "Document editor",
             "ai-ollama": "AI on this NAS", "remote-tailscale": "Remote access (Tailscale)", "remote-cloudflare": "Remote access (Cloudflare)",
             "remote-pangolin": "Remote access (Pangolin)"}
    out: dict[str, dict[str, Any]] = {}
    for a in rows:
        if project and a["project"] == project and a["service"] and a["state"] == "running":
            out[a["service"]] = {"name": label.get(a["service"], a["service"]), "cpu": a["cpu"], "mem": _bytes(a["mem"]), "live": False}
    for p, s in procs.items():
        if t - float(s.get("at") or 0) <= STALE and (s.get("cpu") is not None or s.get("mem") is not None):
            out[p] = {"name": label[p], "cpu": s.get("cpu"), "mem": s.get("mem"), "live": True}
    return sorted(out.values(), key=lambda x: -(x["mem"] or 0))


def _bytes(s: str | None) -> int | None:
    """Docker's "512.3MiB" as bytes."""
    import re
    m = re.match(r"([\d.]+)\s*([KMGT]?)i?B", s or "", re.I)
    return int(float(m.group(1)) * 1024 ** " KMGT".index(m.group(2).upper() or " ")) if m else None


def _usage(boxes: list[dict[str, Any]]) -> dict[str, Any]:
    cores = os.cpu_count() or 1
    cpu = [b["cpu"] for b in boxes if b["cpu"] is not None]
    mem = [b["mem"] for b in boxes if b["mem"] is not None]
    return {"cpu": round(min(100.0, sum(cpu) / cores), 1) if cpu else None, "mem": sum(mem) if mem else None,
            "mem_total": _mem_total(), "cores": cores}


def _counted() -> dict[str, bool]:
    """Of the jobs that can be turned off, or lack what they need here: whose waiting files are counted."""
    from . import faces, meaning, media_text
    return {"faces": faces.available() and config.FACES, "photo_text": config.PHOTO_TEXT, "sensitive": _sensitive_on(),
            "transcribe": media_text.transcribe_enabled(), "verify": config.INTEGRITY_DAYS > 0, "library": config.LIBRARY_MENU,
            "pictures": _pictures_on(), "meaning": config.MEANING_SEARCH and meaning.ready()}


def _waiting(conn) -> dict[str, int]:
    """How many files each job still has ahead of it: the same conditions the jobs pick their work by."""
    from . import integrity, library, meaning, media_text, photo_text, pictures, sensitive, similar, thumbs
    on = _counted()
    more = {"library": library.left(conn) if on["library"] else 0}
    if on["verify"]:
        more["verify"] = integrity.left(conn)       # not what's on a drive that's unplugged, nor what couldn't be checked today
    if on["pictures"]:
        more["pictures"] = conn.execute(f"SELECT count(*) AS n {pictures.TODO}").fetchone()["n"]
    if on["meaning"]:
        more["meaning"] = meaning.left(conn)
    lo = int(db.get_state(conn, "thumbs_ahead_low") or 0)
    top = db.get_state(conn, "thumbs_ahead_top")
    r = conn.execute("""
        SELECT count(*) FILTER (WHERE status = 'new') AS read, count(*) FILTER (WHERE status = 'extracted') AS ai,
               count(*) FILTER (WHERE ocr_state = 'queued') AS ocr,
               count(*) FILTER (WHERE kind = 'image' AND NOT faces_checked) AS faces,
               count(*) FILTER (WHERE kind = 'image' AND phash IS NULL AND ext = ANY(%s)) AS similar,
               count(*) FILTER (WHERE kind = 'image' AND status = 'done' AND NOT photo_text_checked AND lower(ext) = ANY(%s)
                                AND size <= %s AND coalesce(text_content, '') = '') AS photo_text,
               count(*) FILTER (WHERE kind IN ('image', 'video') AND (sensitive IS NULL OR sensitive_by = 'changed') AND status IN ('done', 'extracted')
                                AND lower(ext) = ANY(%s) AND size <= %s) AS sensitive,
               count(*) FILTER (WHERE status = 'done' AND transcript_state IS NULL AND kind = ANY(%s)) AS transcribe,
               count(*) FILTER (WHERE ext = ANY(%s) AND status <> 'error' AND (id < %s OR id > %s)) AS thumbs,
               count(*) FILTER (WHERE status = 'done' AND hash IS NOT NULL AND size > 0
                                AND coalesce(verified_at, added_at, '2000-01-01') < now() - make_interval(days => %s)) AS verify,
               count(*) FILTER (WHERE status = 'error') AS errors
        FROM items""", (list(similar.EXTS), list(photo_text.EXTS), photo_text.MAX_BYTES, list(sensitive.IMAGE_EXTS + sensitive.VIDEO_EXTS),
                        sensitive.MAX_BYTES, media_text.kinds(), thumbs.thumb_exts(), lo if top is not None else 2**62, int(top or 0),
                        max(1, config.INTEGRITY_DAYS))).fetchone()
    return {**{k: int(v) for k, v in r.items() if on.get(k, True)}, **more}


# These don't note in a file's own row that they've done it, so a kept count (memo.py) can't tell that they're getting on
ELSEWHERE = ("thumbs", "pictures", "library")


def _made(conn, since: Any) -> dict[str, int]:
    """How many files each of those has done from then on (flush)."""
    return {r["key"]: int(r["n"]) for r in conn.execute("SELECT key, sum(n) AS n FROM task_counts WHERE key = ANY(%s) AND slot > %s GROUP BY key",
                                                        (list(ELSEWHERE), since))}


def _left(conn, stale: float) -> dict[str, int]:
    """_waiting(), kept a while (memo.py), but counted anew when one of the jobs is turned on or off: that changes no file.
    What the jobs in ELSEWHERE have done since is taken off, as counting everything again takes seconds with a million files."""
    def count() -> tuple[Any, dict[str, int], dict[str, int]]:
        since = conn.execute("SELECT now() - interval '10 minutes' AS t").fetchone()["t"]          # these ten minutes' counts, and all after them
        # in this order: what's finished while it counts is taken off twice rather than never, and none are left when they're done
        return since, _made(conn, since), _waiting(conn)

    since, had, left = memo.get(conn, ("task-waiting", *(k for k, on in _counted().items() if on)), count, stale=stale)
    made = _made(conn, since)
    return {k: max(0, n - made.get(k, 0) + had.get(k, 0)) if k in ELSEWHERE else n for k, n in left.items()}


def _photos_left(conn) -> dict[str, int]:
    """Immich's photos aren't among the files counted above: the job that describes them knows how many are left, once it has been through them."""
    from . import media_text
    n = media_text.captions_left(conn) if _captions_on() else None
    return {} if n is None else {"captions": n}


def _owner() -> None:
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can see this")


@router.get("/api/tasks/now")
def now():
    """For the sidebar: the job being worked on, and OneNAS's CPU and memory. Cheap; asked often."""
    _owner()
    with db.connect() as c:
        procs = _processes(c)
        jobs = _jobs(c, procs)
        left = {**_left(c, stale=30), **_photos_left(c)} if jobs else {}
    for j in jobs:
        j.update(name=TASKS[j["key"]][0], icon=TASKS[j["key"]][1], left=left.get(j["key"]))
    return {"jobs": jobs, **_usage(_containers(procs))}


@router.get("/api/tasks")
def all_tasks():
    """The Tasks page: everything running, waiting (and why), and finished lately."""
    _owner()
    from . import backups, background, importer, media_text, offsite, offsite_files
    with db.connect() as c:
        procs = _processes(c)
        jobs = {j["key"]: j for j in _jobs(c, procs)}
        left = {**_left(c, stale=10), **_photos_left(c)}
        so_far = ""
        if _captions_on() and "captions" not in left:            # not known, which isn't none: say what is
            n = c.execute("SELECT count(*) AS n FROM photo_captions").fetchone()["n"]
            so_far = f"{n:,} photo{'' if n == 1 else 's'} described so far; how many are left isn't known yet"
        elif _captions_on() and (n := media_text.captions_aside(c)):       # those don't wait for their turn: they've had it
            so_far = f"{n:,} couldn't be described yet and {'is' if n == 1 else 'are'} tried again later"
        ai_down = db.get_state(c, "ai_ok") == "0" and "ai" in addons.installed(c)      # without the add-on, OneNAS reads files itself
        ctl = {**CONTROL, **_json(db.get_state(c, "task_control"))}
        from . import changes
        on_hold = changes.held(c)
        in_use = background.busy(c)
        done_rows = {r["key"]: r for r in c.execute(
            """SELECT key, max(at) AS at, coalesce(sum(n) FILTER (WHERE slot > now() - interval '70 minutes'), 0)::bigint AS hour,
                      coalesce(sum(n) FILTER (WHERE slot > now() - interval '1 day'), 0)::bigint AS day FROM task_counts GROUP BY key""")}
        last_scan = db.get_state(c, "last_scan")
        imp = importer.status(c) or {}
        off = _json(db.get_state(c, "offsite_status"))
        off_files = (offsite_files.status(c) or {}) if offsite_files.configured() else {}
        off_on = offsite.configured()
    t = time.time()
    worker_at = float((procs.get("worker") or {}).get("at") or 0)
    bk = backups.info()
    rows = []
    for key, (name, ic, what, needs_ai) in TASKS.items():
        d, j = done_rows.get(key), jobs.get(key)
        n, known = left.get(key), so_far if key == "captions" else ""
        r: dict[str, Any] = {"key": key, "name": name, "icon": ic, "what": what, "left": n, "detail": j["detail"] if j else "",
                             "hour": int(d["hour"]) if d else 0, "day": int(d["day"]) if d else 0,
                             "last": d["at"].isoformat() if d else None, "why": "", "progress": None}
        if j:
            r["state"] = "running"
        elif n or known:
            r["state"] = "waiting"
            r["why"] = ("The AI isn't answering, so this waits until it's back" if needs_ai and ai_down else
                        "Waits while someone is using OneNAS" if in_use and key in HEAVY else "Next in line")
        else:
            r["state"] = "idle"
        blocked = why_not(key, ctl)
        r["mode"] = (ctl["jobs"].get(key) or ("night" if ctl["night_all"] else "auto")) if key in PAUSABLE else None
        if blocked and r["state"] == "waiting":
            r["state"], r["why"] = "paused", blocked
        if known:
            r["why"] = f"{r['why']}. {known}" if r["why"] else known
        if key == "scan":
            r["last"] = last_scan or r["last"]
            r["why"] = f"Every {config.SCAN_INTERVAL_MIN} minutes"
        elif key == "backup":
            f = bk["files"][0] if bk["files"] else None
            r["last"] = f"{f['day']}T{f['time']}" if f else None
            if (bk["status"] or {}).get("state") == "failed":
                r["state"], r["why"] = "failed", str((bk["status"] or {}).get("message") or "The last backup failed")
            elif r["state"] == "idle":
                r["why"] = f"Every night at {bk['hour']}:00" if bk["online"] else "The backup service isn't running"
        elif key == "import" and imp.get("total"):
            r["progress"] = [int(imp.get("done") or 0), int(imp["total"])]
        elif key == "offsite":
            if not off_on:
                r["state"] = "off"
            elif on_hold and j:              # the newest backup is on its way, which goes there all the same
                r["why"] = changes.waits(on_hold)
                r["detail"] = " · ".join(filter(None, [r["detail"], f"Your chosen folders: {r['why']}" if offsite_files.configured() else ""]))
            elif on_hold and (on_hold.get("by") == "move" or off.get("state") != "failed"):
                r["state"], r["why"] = "paused", changes.waits(on_hold)
            elif on_hold:                    # your folders wait, but the newest backup still goes there (not after a restore): one that failed isn't behind the hold
                r["state"], r["why"] = "failed", " · ".join(filter(None, [str(off.get("message") or ""), changes.waits(on_hold)]))
            elif r["state"] == "idle":       # two copies in one row, the backup's and the one of the chosen folders: either can have failed
                bad = [who + str(s.get("message") or "") for who, s in (("", off), ("Your chosen folders: ", off_files)) if s.get("state") == "failed"]
                if bad:
                    r["state"], r["why"] = "failed", " · ".join(bad)
        elif key in SWITCHED and not SWITCHED[key]() and r["state"] == "idle":
            r["state"] = "off"
        # time left at the last hour's pace (only when it's been going a while, or it's a guess)
        r["eta"] = int(n / d["hour"] * 3600) if n and d and d["hour"] >= 20 and not (needs_ai and ai_down) else None
        rows.append(r)
    boxes = _containers(procs)
    return {"tasks": rows, "errors": left.get("errors", 0), "ai_ok": not ai_down, "in_use": in_use,
            "worker_ok": t - worker_at < STALE * 2, "containers": boxes, **_usage(boxes),
            "control": {**ctl, "paused": float(ctl["paused_until"] or 0) > t, "is_night": is_night(ctl)}}


@router.put("/api/tasks/control")
def set_control(request: Request, body: dict = Body(...)):
    """Pause (minutes, "morning", "on", or 0 to carry on), night hours, one job's own setting, the CPU share."""
    _owner()
    from datetime import datetime, timedelta
    with db.connect() as c:
        v = {**CONTROL, **_json(db.get_state(c, "task_control"))}
        said = []
        if "pause" in body:
            p = body["pause"]
            if p == "on":
                v["paused_until"] = time.time() + 10 * 365 * 86400
            elif p == "morning":
                now_ = datetime.now()
                seven = now_.replace(hour=7, minute=0, second=0, microsecond=0)
                v["paused_until"] = (seven if seven > now_ else seven + timedelta(days=1)).timestamp()
            else:
                try:
                    mins = max(0, min(7 * 1440, int(p or 0)))
                except (TypeError, ValueError):
                    raise HTTPException(400, "pause is a number of minutes")
                v["paused_until"] = time.time() + mins * 60 if mins else None
            said.append("Paused background work" if v["paused_until"] else "Resumed background work")
        if "night_all" in body:
            v["night_all"] = bool(body["night_all"])
            said.append("Background work only at night" if v["night_all"] else "Background work at any hour")
        if "night" in body:
            try:
                a, b = (int(x) for x in body["night"])
            except (TypeError, ValueError):
                raise HTTPException(400, "Night is two hours, like [23, 7]")
            if not (0 <= a <= 23 and 0 <= b <= 23) or a == b:
                raise HTTPException(400, "Pick two different hours")
            v["night"] = [a, b]
        if "cpu" in body:
            if body["cpu"] not in (25, 50, 75, 100):
                raise HTTPException(400, "CPU is 25, 50, 75 or 100 percent")
            v["cpu"] = body["cpu"]
            said.append(f"Background work may use {v['cpu']}% of the processor")
        for k, m in (body.get("jobs") or {}).items():
            if k not in PAUSABLE or m not in ("auto", "night", "off"):
                raise HTTPException(400, "That job can't be set that way")
            v["jobs"] = {**{x: y for x, y in v["jobs"].items() if x != k}, **({} if m == "auto" and not v["night_all"] else {k: m})}
        db.set_state(c, "task_control", json.dumps(v))
    if said:
        activity.log("settings", "; ".join(said), request)
    return {"ok": True}


# background.wait_while_busy comes before these (worker.py, its two loops). Not "small": only one of those many jobs waits
HEAVY = ("thumbs", "library", "faces", "pictures", "meaning", "transcribe", "captions", "sensitive")


def _faces_on() -> bool:
    from . import faces
    return bool(faces.available() and config.FACES)


def _transcribe_on() -> bool:
    from . import media_text
    return media_text.transcribe_enabled()


def _captions_on() -> bool:
    from . import reading
    from .connectors import immich
    return bool(config.PHOTO_CAPTIONS and immich.enabled() and reading.ai() is not None)


def _sensitive_on() -> bool:
    from . import reading
    return bool(config.SENSITIVE_CHECK and reading.ai() is not None)      # it's on from the start, but an AI has to look at them


def _pictures_on() -> bool:
    from . import pictures
    return bool(config.PICTURE_SEARCH and pictures.ready())               # a settings file brings it to a new NAS without its model


def _meaning_on() -> bool:
    from . import reading
    return reading.can_embed()              # with its own model, or an AI on another computer does it as it reads


SWITCHED: dict[str, Callable[[], bool]] = {
    "faces": _faces_on, "transcribe": _transcribe_on, "captions": _captions_on, "meaning": _meaning_on, "photo_text": lambda: bool(config.PHOTO_TEXT),
    "sensitive": _sensitive_on, "pictures": _pictures_on, "library": lambda: bool(config.LIBRARY_MENU), "verify": lambda: config.INTEGRITY_DAYS > 0, "mail": lambda: bool(config.MAIL_ENABLED),
    "versions": lambda: bool(config.VERSIONS), "measure": lambda: bool(config.VOLUME_SCAN),
}
