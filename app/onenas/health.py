"""Drive health, from the SMART reports the health container leaves in /state/smart (health/health.sh).

Each drive gets one status: ok, warn (something is wearing out: reallocated or pending sectors,
an SSD near the end of its rated life, running hot) or fail (the drive says it's failing). Drives
that don't share SMART data (most USB enclosures) are listed as unknown.
"""
import glob
import json
import os
import threading
import time
from typing import Any

import re
from datetime import date

from fastapi import APIRouter, HTTPException

STATE_DIR = os.environ.get("STATE_DIR", "/state")
router = APIRouter()

ATA_WATCH = {5: "reallocated sectors", 197: "sectors waiting to be reallocated", 198: "unreadable sectors",
             187: "uncorrectable errors", 188: "command timeouts"}


def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def key_of(d) -> str:
    """A drive's lasting name in links: its serial number (the device name, /dev/sda, can change)."""
    serial = re.sub(r"[^A-Za-z0-9_-]", "", str(d.get("serial_number") or ""))
    return serial or re.sub(r"[^A-Za-z0-9_-]", "", ((d.get("device") or {}).get("name") or "drive").replace("/dev/", ""))


def drive(d):
    """One smartctl -j -a report, boiled down to what a person needs."""
    dev = d.get("device") or {}
    name = d.get("model_name") or d.get("model_family") or d.get("product") or dev.get("name") or "Drive"
    serial = str(d.get("serial_number") or "")
    out: dict[str, Any] = {"name": name, "device": dev.get("name") or "", "type": dev.get("protocol") or dev.get("type") or "",
           "key": key_of(d), "serial": serial[-4:] if serial else "", "size": (d.get("user_capacity") or {}).get("bytes"),
           "temp": (d.get("temperature") or {}).get("current"), "hours": (d.get("power_on_time") or {}).get("hours"),
           "status": "ok", "notes": []}
    msgs = [m.get("string", "") for m in (d.get("smartctl") or {}).get("messages", []) if m.get("severity") == "error"]
    passed = (d.get("smart_status") or {}).get("passed")
    if passed is None:
        out["status"] = "unknown"
        out["notes"].append("This drive doesn't share its health data (common for USB drives)." if not msgs else msgs[0][:160])
        return out
    if passed is False:
        out["status"] = "fail"
        out["notes"].append("The drive reports that it is failing. Copy anything important off it and replace it.")
    for a in (d.get("ata_smart_attributes") or {}).get("table", []):
        raw = (a.get("raw") or {}).get("value") or 0
        if a.get("id") in ATA_WATCH and raw > 0:
            out["notes"].append(f"{raw:,} {ATA_WATCH[a['id']]}")
            if out["status"] == "ok":
                out["status"] = "warn"
        if a.get("when_failed") == "now" and out["status"] != "fail":
            out["status"] = "fail"
            out["notes"].append(f"{a.get('name', 'An attribute').replace('_', ' ')} is past its failure threshold")
    nv = d.get("nvme_smart_health_information_log") or {}
    if nv:
        if nv.get("critical_warning"):
            out["status"] = "fail"
            out["notes"].append("The SSD has raised a critical warning")
        used = nv.get("percentage_used")
        if used is not None:
            out["wear"] = used
            if used >= 90 and out["status"] == "ok":
                out["status"] = "warn"
                out["notes"].append(f"{used}% of its rated life used")
        if (nv.get("media_errors") or 0) > 0:
            out["notes"].append(f"{nv['media_errors']:,} media errors")
            if out["status"] == "ok":
                out["status"] = "warn"
        spare, thr = nv.get("available_spare"), nv.get("available_spare_threshold")
        if spare is not None and thr is not None and spare < thr:
            out["status"] = "fail"
            out["notes"].append("Its spare blocks have run out")
    if isinstance(out["temp"], (int, float)) and out["temp"] >= 60:
        out["notes"].append(f"Running hot: {out['temp']}°C")
        if out["status"] == "ok":
            out["status"] = "warn"
    return out


def _usb() -> dict[str, bool]:
    """Which drives are plugged in by USB, by serial number and by device name (the NAS's own list of them, storage.py)."""
    from . import storage
    names: dict[str, bool] = {}
    serials: dict[str, bool] = {}
    for b in storage._blocks():
        if b.get("type") == "disk" and b.get("tran"):
            usb = b["tran"] == "usb"
            names[f"/dev/{b.get('kname') or b.get('name')}"] = usb
            serial = re.sub(r"[^A-Za-z0-9_-]", "", str(b.get("serial") or ""))
            if serial:
                serials[serial] = usb
    return {**names, **serials}


def by_usb(d, known: dict[str, bool]) -> bool | None:
    """Is this drive on USB? By its serial number first: /dev/sda can be another drive after a restart. None when it can't be told."""
    dev = d.get("device") or {}
    name, typ = str(dev.get("name") or ""), str(dev.get("type") or "")
    for k in (key_of(d), name):
        if k in known:
            return known[k]
    if typ.startswith(("usb", "snt")):              # smartctl's names for the chips in USB enclosures
        return True
    return False if name.startswith("/dev/nvme") else None


def info():
    alive = (_read(os.path.join(STATE_DIR, "health-alive")) or "").strip()
    online = alive.isdigit() and time.time() - int(alive) < 180
    smart = os.path.join(STATE_DIR, "smart")
    if os.path.exists(os.path.join(smart, "off")):
        return {"online": online, "drives": [], "note": "Drive health is off (DRIVE_HEALTH=off in .env)."}
    drives = []
    known = _usb()
    for p in sorted(glob.glob(os.path.join(smart, "[0-9]*.json")), key=lambda p: int(os.path.basename(p)[:-5])):
        try:
            d = json.loads(_read(p) or "{}")
            drives.append({**drive(d), "usb": by_usb(d, known)})
        except (ValueError, TypeError, AttributeError):
            continue
    checked = (_read(os.path.join(smart, "checked")) or "").strip() or None
    note = None
    if not online and not drives:
        note = "Drive health isn't running on the NAS. Update OneNAS or run install.sh to add it."
    elif not drives and checked:
        note = "No drives were found. The NAS may not let containers read them."
    return {"online": online, "drives": drives, "checked": checked, "note": note}


@router.get("/api/drives")
def get_health():
    return info()


@router.post("/api/drives/check")
def check_now():
    if not info()["online"]:
        raise HTTPException(409, "Drive health isn't running on the NAS. Update OneNAS or run install.sh to add it.")
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(os.path.join(STATE_DIR, "health-request"), "w") as f:
        f.write("1")
    return {"ok": True}


# ---------------------------------------------------------------- one drive, in full
# What each watched reading means, and what to do (shown when it isn't zero)
EXPLAIN = {
    5: ("Reallocated sectors", "Spots on the disk that went bad and were swapped for spare ones. A handful that never grows is common; a number that keeps going up means the drive is wearing out."),
    196: ("Reallocation events", "How many times the drive has had to swap out a bad spot."),
    197: ("Sectors waiting to be reallocated", "Spots the drive couldn't read and will swap out the next time they're written. Often the first sign of trouble."),
    198: ("Unreadable sectors", "Spots that couldn't be read even when the drive checked itself. Data stored there may be lost."),
    187: ("Uncorrectable errors", "Reads the drive couldn't fix with its error correction."),
    188: ("Command timeouts", "Requests the drive took too long to answer: often a loose or bad cable or a power problem, not the disk itself."),
    199: ("Cable errors (CRC)", "Data damaged on the way between the drive and the NAS: almost always the cable or the connector, not the disk."),
}
ADVICE = {
    "ok": "Nothing to do. OneNAS reads it again every hour and tells you if that changes.",
    "warn": "Make sure what's on this drive is backed up (Settings → Backups → Your files off-site). Watch whether the numbers below grow: if they do over the next weeks, plan to replace the drive.",
    "fail": "Copy anything important off this drive now, and replace it. A drive that reports failing can stop working without more warning.",
    "unknown": "This drive doesn't share its health, so OneNAS can't tell. USB enclosures often hide it; a drive inside the NAS usually doesn't.",
}


def _files() -> list[str]:
    return sorted(glob.glob(os.path.join(STATE_DIR, "smart", "[0-9]*.json")), key=lambda p: int(os.path.basename(p)[:-5]))


def _find(key: str, folder: str = "") -> dict | None:
    base = os.path.join(STATE_DIR, "smart", folder) if folder else None
    paths = glob.glob(os.path.join(base, "[0-9]*.json")) if base else _files()
    for p in paths:
        try:
            d = json.loads(_read(p) or "{}")
        except ValueError:
            continue
        if key_of(d) == key:
            return d
    return None


def _ata_written(d) -> int | None:
    for a in (d.get("ata_smart_attributes") or {}).get("table", []):
        if a.get("id") == 241 or a.get("name") == "Total_LBAs_Written":
            raw = (a.get("raw") or {}).get("value")
            if raw:
                return int(raw) * int(d.get("logical_block_size") or 512)
    return None


def readings(d) -> dict[str, Any]:
    """The numbers worth keeping day by day, and comparing."""
    nv = d.get("nvme_smart_health_information_log") or {}
    att = {a.get("id"): (a.get("raw") or {}).get("value") for a in (d.get("ata_smart_attributes") or {}).get("table", [])}
    return {"temp": (d.get("temperature") or {}).get("current"), "hours": (d.get("power_on_time") or {}).get("hours"),
            "reallocated": att.get(5), "pending": att.get(197), "uncorrectable": att.get(198) if att.get(198) is not None else att.get(187),
            "crc": att.get(199), "wear": nv.get("percentage_used"), "media_errors": nv.get("media_errors"),
            "written": nv["data_units_written"] * 512000 if nv.get("data_units_written") is not None else _ata_written(d)}


def detail(d, prev: dict | None) -> dict[str, Any]:
    s = {**drive(d), "usb": by_usb(d, _usb())}
    nv = d.get("nvme_smart_health_information_log") or {}
    rot = d.get("rotation_rate")
    kind = "NVMe SSD" if nv else "SSD" if rot == 0 else f"Hard drive ({rot:,} rpm)" if isinstance(rot, int) and rot > 0 else (s["type"] or "Drive")
    facts = [("Model", d.get("model_name") or s["name"]), ("Family", d.get("model_family")), ("Serial number", d.get("serial_number")),
             ("Firmware", d.get("firmware_version")), ("Kind", kind), ("Form factor", (d.get("form_factor") or {}).get("name")),
             ("Where", None if s["usb"] is None else "Connected by USB" if s["usb"] else "Inside the NAS"),
             ("Connection", (d.get("interface_speed") or {}).get("current", {}).get("string") or d.get("sata_version", {}).get("string")),
             ("Sector size", f"{d.get('logical_block_size')} / {d.get('physical_block_size')} bytes" if d.get("logical_block_size") else None),
             ("Device", s["device"])]
    now, before = readings(d), readings(prev) if prev else {}
    t = d.get("temperature") or {}
    attrs = []
    for a in (d.get("ata_smart_attributes") or {}).get("table", []):
        raw = (a.get("raw") or {}).get("value")
        attrs.append({"id": a.get("id"), "name": (a.get("name") or "").replace("_", " "), "value": a.get("value"), "worst": a.get("worst"),
                      "thresh": a.get("thresh"), "raw": (a.get("raw") or {}).get("string") or str(raw), "failing": a.get("when_failed") in ("now", "past"),
                      "watch": a.get("id") in EXPLAIN and bool(raw)})
    nvme = [{"name": k.replace("_", " ").capitalize(), "raw": str(v)} for k, v in nv.items() if not isinstance(v, (list, dict))]
    issues = []
    for a in attrs:
        if a["watch"] or a["failing"]:
            name, what = EXPLAIN.get(a["id"], (a["name"], "This reading is past the limit the maker set for it."))
            was = before.get({5: "reallocated", 197: "pending", 198: "uncorrectable", 199: "crc"}.get(a["id"] or 0, ""), None)
            issues.append({"name": name, "value": a["raw"], "what": what, "was": None if was is None else str(was)})
    if nv.get("media_errors"):
        issues.append({"name": "Media errors", "value": str(nv["media_errors"]), "what": "Data the SSD couldn't read back correctly.", "was": None})
    if nv.get("percentage_used") is not None and nv["percentage_used"] >= 80:
        issues.append({"name": "Rated life used", "value": f"{nv['percentage_used']}%", "what": "How much of the writing the maker rated it for has been done. Past 100% it may still work, but plan a replacement.", "was": None})
    tests = []
    for x in ((d.get("ata_smart_self_test_log") or {}).get("standard") or {}).get("table", [])[:10]:
        tests.append({"kind": (x.get("type") or {}).get("string", ""), "result": (x.get("status") or {}).get("string", ""),
                      "passed": (x.get("status") or {}).get("passed"), "hours": x.get("lifetime_hours")})
    for x in (d.get("nvme_self_test_log") or {}).get("table", [])[:10]:
        res = (x.get("self_test_result") or {}).get("string", "")
        tests.append({"kind": (x.get("self_test_code") or {}).get("string", ""), "result": res, "passed": "without error" in res.lower(), "hours": x.get("power_on_hours")})
    return {**s, "advice": ADVICE.get(s["status"], ""), "facts": [{"label": k, "value": str(v)} for k, v in facts if v not in (None, "")],
            "readings": now, "previous": before or None, "temp_min": t.get("lifetime_min"), "temp_max": t.get("lifetime_max"),
            "power_cycles": d.get("power_cycle_count") or nv.get("power_cycles"), "unsafe_shutdowns": nv.get("unsafe_shutdowns"),
            "errors_logged": ((d.get("ata_smart_error_log") or {}).get("summary") or {}).get("count") or nv.get("num_err_log_entries"),
            "issues": issues, "attributes": attrs, "nvme": nvme, "tests": tests,
            "can_test": bool(d.get("ata_smart_data") or nv or d.get("ata_smart_attributes"))}


@router.get("/api/drives/{key}")
def get_drive(key: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
        raise HTTPException(400, "bad drive")
    d = _find(key)
    if not d:
        raise HTTPException(404, "That drive isn't in the latest check")
    out = detail(d, _find(key, "prev"))
    from . import db
    with db.connect() as c:
        out["history"] = c.execute("""SELECT day, temp, hours, reallocated, pending, uncorrectable, wear, written FROM drive_history
                                      WHERE key = %s ORDER BY day DESC LIMIT 365""", (key,)).fetchall()[::-1]
    out["checked"] = (_read(os.path.join(STATE_DIR, "smart", "checked")) or "").strip() or None
    out["test_running"] = _testing(_asked_as(d.get("device") or {}))
    return out


_asking = threading.Lock()         # one request is written at a time (the web app is one process)
WAIT = 10.0                        # seconds a request waits for the health container to take the one before it
_asked: dict[str, float] = {}      # the drives whose self-test was asked for since OneNAS started, and when (see _testing)


def _asked_as(dev) -> str:
    """How a drive's self-test is asked for: "<device> <type>". The type belongs to it, as the drives on a RAID controller are
    all reached by one device."""
    return f"{dev.get('name') or ''} {dev.get('type') or 'auto'}"


def _testing(drive: str) -> bool:
    """Whether this drive's self-test (_asked_as) is running, or waiting to be started. It's said of that drive alone: said
    of all, as it was, no other drive's test could be asked for from its page for those three minutes.
    health.sh notes which drives' are under way (smart/test-on, a line for each: when it's done, and the drive). An older
    one writes down a time only, for whichever it started last: then it's the drives OneNAS has asked for itself in that
    time, and where it knows of none (it was started since), any of them, as before."""
    if (_read(os.path.join(STATE_DIR, "health-test")) or "").strip() == drive:
        return True
    now = time.time()
    on = _read(os.path.join(STATE_DIR, "smart", "test-on"))
    if on is not None:
        return any(done.isdigit() and int(done) > now and which == drive for done, _, which in (line.partition(" ") for line in on.splitlines()))
    until = (_read(os.path.join(STATE_DIR, "smart", "test-until")) or "0").strip()
    if not until.isdigit() or int(until) <= now:
        return False
    lately = {n for n, at in _asked.items() if now - at < 240}         # half a minute until it's taken, and three for the test
    return drive in lately or not lately


@router.post("/api/drives/{key}/test")
def start_test(key: str):
    """Ask the health container to start the drive's short self-test (about two minutes)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
        raise HTTPException(400, "bad drive")
    if not info()["online"]:
        raise HTTPException(409, "Drive health isn't running on the NAS. Update OneNAS or run install.sh to add it.")
    d = _find(key)
    dev = (d or {}).get("device") or {}
    name, typ = dev.get("name") or "", dev.get("type") or ""
    if not d or not re.fullmatch(r"/dev/[A-Za-z0-9/_-]{1,40}", name) or not re.fullmatch(r"[A-Za-z0-9,_-]{0,30}", typ):
        raise HTTPException(404, "That drive isn't in the latest check")
    # One request at a time, as in apps._ask. health.sh takes this one file every few seconds (an older one every
    # thirty), and a second drive's test asked for before that took the first one's place: that was never
    # started, though both were answered as started. The same drive's again is the one that's waiting.
    req, line = os.path.join(STATE_DIR, "health-test"), _asked_as(dev) + "\n"
    until = time.monotonic() + WAIT
    mine = _asking.acquire(timeout=WAIT)
    try:
        while mine and _read(req) not in (None, line) and time.monotonic() < until:
            time.sleep(0.25)
        waiting = _read(req)
        if not mine or waiting not in (None, line):
            raise HTTPException(409, "The self-test asked for just before this one hasn't started yet. Try again in half a minute.")
        if waiting is None:
            tmp = req + ".tmp"
            with open(tmp, "w") as f:
                f.write(line)
            os.replace(tmp, req)
        _asked[_asked_as(dev)] = time.time()
    finally:
        if mine:
            _asking.release()
    return {"ok": True}


def record(conn) -> int:
    """Today's readings for each drive (the worker, hourly), to show how they change. Kept two years."""
    n = 0
    for p in _files():
        try:
            d = json.loads(_read(p) or "{}")
        except ValueError:
            continue
        if (d.get("smart_status") or {}).get("passed") is None:
            continue
        r = readings(d)
        conn.execute("""INSERT INTO drive_history (key, day, temp, hours, reallocated, pending, uncorrectable, wear, written)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (key, day) DO UPDATE SET temp = EXCLUDED.temp, hours = EXCLUDED.hours, reallocated = EXCLUDED.reallocated,
                          pending = EXCLUDED.pending, uncorrectable = EXCLUDED.uncorrectable, wear = EXCLUDED.wear, written = EXCLUDED.written""",
                     (key_of(d), date.today(), r["temp"], r["hours"], r["reallocated"], r["pending"], r["uncorrectable"], r["wear"], r["written"]))
        n += 1
    conn.execute("DELETE FROM drive_history WHERE day < current_date - 730")
    return n
