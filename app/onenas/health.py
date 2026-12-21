"""Drive health, from the SMART reports the health container leaves in /state/smart (health/health.sh).

Each drive gets one status: ok, warn (something is wearing out: reallocated or pending sectors,
an SSD near the end of its rated life, running hot) or fail (the drive says it's failing). Drives
that don't share SMART data (most USB enclosures) are listed as unknown.
"""
import glob
import json
import os
import time
from typing import Any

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


def drive(d):
    """One smartctl -j -a report, boiled down to what a person needs."""
    dev = d.get("device") or {}
    name = d.get("model_name") or d.get("model_family") or d.get("product") or dev.get("name") or "Drive"
    serial = str(d.get("serial_number") or "")
    out: dict[str, Any] = {"name": name, "device": dev.get("name") or "", "type": dev.get("protocol") or dev.get("type") or "",
           "serial": serial[-4:] if serial else "", "size": (d.get("user_capacity") or {}).get("bytes"),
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


def info():
    alive = (_read(os.path.join(STATE_DIR, "health-alive")) or "").strip()
    online = alive.isdigit() and time.time() - int(alive) < 180
    smart = os.path.join(STATE_DIR, "smart")
    if os.path.exists(os.path.join(smart, "off")):
        return {"online": online, "drives": [], "note": "Drive health is off (DRIVE_HEALTH=off in .env)."}
    drives = []
    for p in sorted(glob.glob(os.path.join(smart, "[0-9]*.json")), key=lambda p: int(os.path.basename(p)[:-5])):
        try:
            drives.append(drive(json.loads(_read(p) or "{}")))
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
