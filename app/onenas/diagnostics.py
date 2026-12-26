"""Download diagnostics (System check): one text file that says how this OneNAS is doing, to send along
with a problem instead of running commands on the NAS. Versions, containers, settings that aren't secret,
how much is indexed and what failed, the last scans, the database's size, the drives as OneNAS sees them,
and the last warnings from each process. No file contents, no passwords, keys or tokens (and anything that
looks like one in a warning is blanked). It does name files that couldn't be read: that's usually the clue. But
nothing that's in somebody's private folder or in a locked one: whoever it's sent to has no business there."""
import json
import os
import platform
import re
import time
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from . import __version__, accounts, addons, changes, compact, config, db, keeplog, locked, reading, scanner, storage

router = APIRouter()
STATE_DIR = os.environ.get("STATE_DIR", "/state")
# Settings worth knowing that say nothing private (never the "about you" text, addresses of mail servers, or anything secret)
SAFE = ("scan_interval_min", "extract_workers", "reader_rests", "ollama_model", "vision_model", "filing_model", "ai_parallel", "embed_model", "vision_mode", "exclude_folders", "app_files", "app_files_keep")
STATES = ("last_scan", "scan_running", "ai_ok", "ai_adopted", "ai_threads", "system_dirs", "changes_since", "reader_wanted", "reader_rested", "reader_woken", "reader_resting")

_SECRET = re.compile(r"(?i)\b(pass(?:word|wd)?|token|secret|api[_-]?key|authorization|bearer|cookie|session)\b(\s*[=:]\s*|\s+)(\S+)")
_USERINFO = re.compile(r"://[^/\s:@]+:[^/\s@]+@")
_LONG = re.compile(r"\b[A-Za-z0-9+/_-]{32,}={0,2}\b")
_MAIL = re.compile(r"\b[\w.+-]+@([\w-]+\.[\w.-]+)\b")


def scrub(text: str) -> str:
    """Blank anything that looks like a password, key or token, and the name part of email addresses."""
    text = _USERINFO.sub("://***@", text)
    text = _SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    text = _MAIL.sub(lambda m: f"***@{m.group(1)}", text)
    return _LONG.sub("***", text)


def _named(conn) -> Callable[[str], str]:
    """Leaves out of a path, or of what was said of one, everything that's in a private or a locked folder: "Users/***". What comes
    after it on the line goes along, as a file's name can have any sign in it."""
    shut = [*locked.folders(conn), *scanner.locked_roads(conn), *([config.HOMES_FOLDER] if accounts.has_homes(conn) else [])]
    inside = re.compile(rf"(?<!\w)({'|'.join(map(re.escape, sorted(shut, key=len, reverse=True)))})/.+", re.S) if shut else None
    return lambda text: inside.sub(r"\1/***", text) if inside else text


def _host(url: str) -> str:
    return scrub(re.sub(r"^(\w+://[^/]+).*$", r"\1", url or "")) or "(none)"


def _tail(name: str, n: int) -> list[str]:
    try:
        with open(os.path.join(STATE_DIR, name), errors="replace") as f:
            return [ln.rstrip()[:400] for ln in f.readlines()[-n:]]
    except OSError:
        return ["(none)"]


def _mem_total() -> str:
    try:
        with open("/proc/meminfo") as f:
            kb = int(next(ln for ln in f if ln.startswith("MemTotal:")).split()[1])
        return f"{kb / 1048576:.1f} GB"
    except (OSError, StopIteration, ValueError):
        return "?"


def _error_kind(e: str | None) -> str:
    """A failure without the file it happened to, so the same trouble counts together."""
    e = re.sub(r"https?://\S+", "<address>", e or "(no reason kept)")
    e = re.sub(r"(/[^\s:'\"]+)+", "<path>", e)
    return re.sub(r"\d+", "N", e)[:110]


def build() -> str:
    from . import locked
    out: list[str] = []

    def section(title: str, *lines: Any) -> None:
        out.extend(["", f"== {title}", *[str(x) for x in lines]])

    def part(title: str, fn) -> None:
        try:
            section(title, *fn())
        except Exception as e:            # one part that can't be read mustn't cost the rest
            section(title, f"(couldn't be read: {type(e).__name__}: {e})")

    with db.connect() as c:
        named = _named(c)

        def by_folder(rows: Iterable[dict[str, Any]], most: int) -> str:
            n: dict[str, int] = {}
            for r in rows:
                f = named(r["f"])
                n[f] = n.get(f, 0) + r["n"]
            return ", ".join(f"{f} {k:,}" for f, k in sorted(n.items(), key=lambda fk: -fk[1])[:most]) or "none"
        out.append(f"OneNAS {__version__} diagnostics, {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
        out.append("No file contents, passwords, keys or tokens. It names files that couldn't be read, but nothing that's in a private folder or in one that's locked.")

        part("this NAS", lambda: [f"processor: {os.cpu_count()} cores, {platform.machine()}", f"memory: {_mem_total()}", f"kernel: {platform.release()}",
                                  f"time zone: {os.environ.get('TZ') or time.strftime('%Z')}, {time.strftime('%Y-%m-%d %H:%M')} there", f"main folder as mounted: {config.DATA_ROOT}",
                                  f"document reader: {os.environ.get('READER_CONFIG', 'tika-config.json')}, ceiling {os.environ.get('READER_LIMIT', '4g (default)')}",
                                  f"database ceiling: {os.environ.get('DB_LIMIT', '4g (default)')}"])

        def containers() -> list[str]:
            from . import apps, tasks
            rows = apps.listing()["apps"]
            project = next((a["project"] for a in rows if a["service"] == "worker" and "onenas" in a["image"]), "")
            # OneNAS's own; never the other apps on this NAS
            mine = [a for a in rows if (a["project"] == project if project else "onenas" in str(a.get("image")))]
            lines = [f"{a.get('service') or a.get('name')}: {a.get('state')}, cpu {a.get('cpu')}, memory {a.get('mem')}, image {a.get('image')}" for a in mine]
            procs = tasks._processes(c)
            lines += [f"{p} reports: {time.time() - float(s.get('at') or 0):.0f} s ago, cpu {s.get('cpu')}%, memory {(s.get('mem') or 0) / 1048576:.0f} MB, doing {', '.join(j['key'] for j in s.get('jobs', []) if j.get('active')) or 'nothing'}"
                      for p, s in procs.items()]
            return lines or ["(the updater hasn't listed them)"]
        part("containers", containers)

        def jobs() -> list[str]:
            from . import tasks
            left = {**tasks._waiting(c), **tasks._photos_left(c)}
            did = {r["key"]: r for r in c.execute("""SELECT key, coalesce(sum(n) FILTER (WHERE slot >= now() - interval '1 hour'), 0) AS hour,
                                                            coalesce(sum(n) FILTER (WHERE slot >= now() - interval '24 hours'), 0) AS day, max(slot) AS last
                                                     FROM task_counts GROUP BY key""")}
            lines = []
            for key in sorted(set(left) | set(did), key=lambda k: -int(left.get(k) or 0)):
                n, d = int(left.get(key) or 0), did.get(key)
                hour, day = (int(d["hour"]), int(d["day"])) if d else (0, 0)
                pace = hour or day / 24
                eta = f", about {n / pace:,.1f} h to go at that pace" if n and pace else (", and none done in the last day" if n else "")
                why = tasks.why_not(key)
                waits = f"{n:,} waiting" if key in left else "not known how many wait"
                lines.append(f"{key}: {waits}, {hour:,} done in the last hour, {day:,} in the last day{eta}{f' ({why})' if why else ''}")
            return lines or ["(nothing counted yet)"]
        part("background jobs: what's waiting, and the pace", jobs)

        def memory() -> list[str]:
            from . import tasks
            lines = []
            for p, s0 in tasks._processes(c).items():
                by = s0.get("mem_by") or {}
                lines += [f"{p} / {k}: {v['peak'] / 1048576:,.0f} MB in use when it last finished, grew by up to {max(0, v['grew']) / 1048576:,.0f} MB during one run"
                          for k, v in sorted(by.items(), key=lambda kv: -kv[1]["grew"])]
            return lines or ["(nothing yet: it's noted as jobs run)"]
        part("memory while each job ran (the whole container's, so other jobs are in it)", memory)

        part("settings (not the private ones)", lambda: [f"{k}: {[named(x) for x in v] if isinstance(v := config.current(k), list) else v}" for k in SAFE if k in config.SETTINGS])
        def addon_list() -> list[str]:
            lines = []
            for k, v in sorted(addons.installed(c, max_age=0).items()):
                try:
                    here = addons._manifest(addons.addons_dir() / k).get("version")
                except (OSError, ValueError):
                    here = "its files aren't here"
                lines.append(f"{k}: {here} (first added as {v.get('version')}, {v.get('at')})")
            return lines or ["(none)"]
        part("add-ons", addon_list)

        def ai() -> list[str]:
            a = reading.ai()
            alive = a.alive() if a is not None and hasattr(a, "alive") else None
            return [f"address: {_host(config.OLLAMA_URL)}", f"model: {config.OLLAMA_MODEL}", f"add-on loaded here: {a is not None}",
                    f"answering right now (from the pages): {alive}", f"worker says: {'not answering' if db.get_state(c, 'ai_ok') == '0' else 'fine, or nothing to ask it'}"]
        part("AI", ai)

        part("state", lambda: [f"{k}: {db.get_state(c, k)}" for k in STATES] + [f"on hold: {scrub(json.dumps({k: named(str(v)) for k, v in on.items()})) if (on := changes.held(c)) else 'no'}", f"folders met again inside a volume (left out there): {sorted(map(named, scanner.main_twice(c))) or 'no'}"])

        def scans() -> list[str]:
            rows = json.loads(db.get_state(c, "scan_stats") or "[]")
            return [f"{r['at']}: {r['files']:,} files in {r['seconds']} s, {r['removed']:,} gone, {r['to_read']:,} waiting to be read" for r in rows] or ["(none since 0.23.5)"]
        part("last full scans", scans)

        def index() -> list[str]:
            lines = ["by status: " + ", ".join(f"{r['status']} {r['n']:,}" for r in c.execute("SELECT status, count(*) AS n FROM items GROUP BY 1 ORDER BY 2 DESC")),
                     "by kind: " + ", ".join(f"{r['kind']} {r['n']:,}" for r in c.execute("SELECT coalesce(kind, '(not read yet)') AS kind, count(*) AS n FROM items GROUP BY 1 ORDER BY 2 DESC LIMIT 14")),
                     "read by: " + ", ".join(f"{r['by']} {r['n']:,}" for r in c.execute("SELECT coalesce(read_by, '-') AS by, count(*) AS n FROM items GROUP BY 1 ORDER BY 2 DESC"))]
            w, args = reading.waiting_sql()
            lines.append("waiting for the AI: " + (", ".join(f"{r['kind']} {r['n']:,}" for r in c.execute(f"SELECT coalesce(kind, '?') AS kind, count(*) AS n FROM items WHERE {w} GROUP BY 1 ORDER BY 2 DESC", args)) or "nothing"))
            # Pictures are the slow ones (the AI looks at each): which, and where, says whether they're papers or snapshots
            pics = f"FROM items WHERE kind = 'image' AND {w}"
            if c.execute(f"SELECT 1 {pics} LIMIT 1", args).fetchone():
                lines.append("pictures waiting for the AI, by type: " + ", ".join(f"{r['e']} {r['n']:,}" for r in c.execute(
                    f"SELECT coalesce(nullif(lower(ext), ''), '(none)') AS e, count(*) AS n {pics} GROUP BY 1 ORDER BY 2 DESC LIMIT 8", args)))
                lines.append("pictures waiting for the AI, by folder: " + by_folder(c.execute(
                    f"SELECT split_part(path, '/', 1) || '/' || split_part(path, '/', 2) AS f, count(*) AS n {pics} AND path LIKE '%%/%%/%%' GROUP BY 1", args), 8))
            lines.append("waiting for the rules (nothing in them for the AI): " + (", ".join(f"{r['kind']} {r['n']:,}" for r in c.execute(
                "SELECT coalesce(kind, '?') AS kind, count(*) AS n FROM items WHERE status = 'extracted' AND NOT " + reading._worth()[0] + " GROUP BY 1 ORDER BY 2 DESC", reading._worth()[1])) or "nothing"))
            vols = sorted(d["name"] for d in storage.configured(c))
            for v in vols:
                n = c.execute("SELECT count(*) AS n FROM items WHERE path LIKE %s", (v.replace("%", r"\%").replace("_", r"\_") + "/%",)).fetchone()
                lines.append(f"in {v}: {n['n']:,}")
            lines.append("biggest folders, two levels down: " + by_folder(c.execute(
                """SELECT CASE WHEN path LIKE '%%/%%/%%' THEN split_part(path, '/', 1) || '/' || split_part(path, '/', 2) WHEN path LIKE '%%/%%' THEN split_part(path, '/', 1)
                          ELSE '(not in a folder)' END AS f, count(*) AS n FROM items GROUP BY 1"""), 12))
            lines.append("files of no known kind, by type: " + (", ".join(f"{r['e']} {r['n']:,}" for r in c.execute(
                "SELECT coalesce(nullif(lower(ext), ''), '(none)') AS e, count(*) AS n FROM items WHERE kind = 'other' GROUP BY 1 ORDER BY 2 DESC LIMIT 25")) or "none"))
            lines.append("files of no known kind, by folder: " + by_folder(c.execute(
                """SELECT array_to_string((string_to_array(path, '/'))[1:least(4, array_length(string_to_array(path, '/'), 1) - 1)], '/') AS f, count(*) AS n
                   FROM items WHERE kind = 'other' GROUP BY 1"""), 25))
            left = json.loads(db.get_state(c, "app_files") or "null")
            if left:
                why: dict[str, int] = {}
                for x in left["folders"]:
                    why[x["why"]] = why.get(x["why"], 0) + 1
                lines.append(f"left out as programs' files: {left['count']:,} folders ({', '.join(f'{k} {n}' for k, n in why.items())}{' in the first ' + str(len(left['folders'])) if left['count'] > len(left['folders']) else ''}) and {left['files']:,} single files")
            return lines
        part("what's indexed", index)

        def failures() -> list[str]:
            kinds: dict[str, list[Any]] = {}
            for r in c.execute("SELECT path, error, tries FROM items WHERE status = 'error' ORDER BY updated_at DESC LIMIT 20000"):
                k = kinds.setdefault(_error_kind(named(r["error"] or "")), [0, named(r["path"])])
                k[0] += 1
            return [f"{n:,} x {scrub(k)}   e.g. {eg}" for k, (n, eg) in sorted(kinds.items(), key=lambda kv: -kv[1][0])[:20]] or ["(none)"]
        part("files that couldn't be read, by reason", failures)

        def database() -> list[str]:
            size = c.execute("SELECT pg_size_pretty(pg_database_size(current_database())) AS s").fetchone()["s"]
            room = compact.look(c)
            lines = [f"size: {size}", f"empty room that compacting would give back: about {room['free'] / 1e6:,.0f} MB ({', '.join(str(x['name']) + ' ' + format(x['free'] / 1e6, ',.0f') for x in room['tables'])}); last compacted: {room['last'] or 'never'}", f"connections: {c.execute('SELECT count(*) AS n FROM pg_stat_activity WHERE datname = current_database()').fetchone()['n']}"]
            for r in c.execute("""SELECT relname, pg_size_pretty(pg_total_relation_size(relid)) AS size, n_live_tup, n_dead_tup, last_autovacuum
                                  FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 8"""):
                lines.append(f"{r['relname']}: {r['size']}, {r['n_live_tup']:,} rows, {r['n_dead_tup']:,} to tidy, tidied {r['last_autovacuum'].isoformat(timespec='minutes') if r['last_autovacuum'] else 'never'}")
            return lines
        part("database", database)

        part("drives and volumes", lambda: storage.details_text(c).splitlines())
        part("updates (end of the log)", lambda: [scrub(x) for x in _tail("update.log", 40)])
        part("containers restarted by OneNAS", lambda: _tail("restarts.log", 20))
        logs = keeplog.recent(c)
        for p in ("worker", "intake", "web"):
            section(f"last warnings: {p}", *([scrub(named(x)) for x in logs.get(p, [])] or ["(none)"]))
        lines = [*out[:2], *locked.unsaid(c, "\n".join(out[2:]).split("\n"))]           # the first two are the same everywhere: one that's missing would tell
    return "\n".join(lines)[:900000] + "\n"


@router.get("/api/diagnostics")
def download():
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can do that")
    name = f"onenas-diagnostics-{datetime.now().strftime('%Y-%m-%d-%H%M')}.txt"
    return PlainTextResponse(build(), headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
