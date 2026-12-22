"""The NAS's storage: every drive, how they're grouped into RAID arrays and pools, the volumes on them,
and which of those OneNAS indexes.

OneNAS doesn't build or change RAID: the NAS's own system does (UGOS, Synology's DSM, TrueNAS...). The
health container reads the layout the kernel keeps (see health/health.sh) and this turns it into
something a person can read: each pool's RAID level, its drives, and whether it's healthy, degraded,
rebuilding or checking. Status shows the pools, and a degraded pool sends an alert.

Settings → Drives & folders (and the setup wizard) choose what's indexed: the main folder (NAS_ROOT),
plus any other volume, which then appears in Browse as a folder of its own at the top. Adding or removing
one asks the updater to mount it into OneNAS's containers (state/drives.compose.yml) and restart them.
Folders inside any of them can be left out (the exclude_folders setting).
"""
import json
import os
import re
import time
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db

router = APIRouter()
STATE_DIR = os.environ.get("STATE_DIR", "/state")
SYSTEM = re.compile(r"^/(proc|sys|dev|run|boot|etc|usr|bin|sbin|lib|lib64|opt|tmp|var|snap|rom|overlay|root|home/root)(/|$)")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,47}$")
LEVELS = {"raid0": "RAID 0 (striped, no redundancy)", "raid1": "RAID 1 (mirror)", "raid4": "RAID 4", "raid5": "RAID 5",
          "raid6": "RAID 6", "raid10": "RAID 10", "linear": "Linear (joined, no redundancy)", "single": "Single",
          "dup": "DUP (two copies on one drive)", "raid1c3": "RAID 1 (three copies)", "raid1c4": "RAID 1 (four copies)"}


def _file(name: str) -> str | None:
    try:
        with open(os.path.join(STATE_DIR, "storage", name), errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _unescape(s: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


# ---------------------------------------------------------------- parsers
def parse_mountinfo(text: str) -> list[dict[str, str]]:
    out = []
    for line in (text or "").splitlines():
        a, _, b = line.partition(" - ")
        f, g = a.split(), b.split()
        if len(f) < 5 or len(g) < 2:
            continue
        out.append({"majmin": f[2], "root": _unescape(f[3]), "mp": _unescape(f[4]), "fstype": g[0], "source": _unescape(g[1])})
    return out


def parse_mdstat(text: str) -> list[dict[str, Any]]:
    """/proc/mdstat → the software RAID arrays (mdadm)."""
    arrays: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in (text or "").splitlines():
        m = re.match(r"^(md\S*)\s*:\s*(\S+)\s*(.*)$", line)
        if m:
            words = m.group(3).split()
            words = [w for w in words if not w.startswith("(")]
            level = words[0] if words and not re.search(r"\[\d+\]", words[0]) else ""
            members = []
            for w in m.group(3).split():
                mm = re.match(r"^([A-Za-z0-9_-]+)\[(\d+)\](\((\w)\))?$", w)
                if mm:
                    members.append({"device": mm.group(1), "slot": int(mm.group(2)),
                                    "state": {"F": "failed", "S": "spare", "W": "write-mostly", "R": "replacement"}.get(mm.group(4) or "", "active")})
            cur = {"name": m.group(1), "active": m.group(2) == "active", "level": level, "members": members, "want": None, "have": None,
                   "map": "", "action": None, "progress": None, "finish": None, "read_only": "read-only" in m.group(3)}
            arrays.append(cur)
            continue
        if cur is None:
            continue
        st = re.search(r"\[(\d+)/(\d+)\]\s*\[([U_]+)\]", line)
        if st:
            cur["want"], cur["have"], cur["map"] = int(st.group(1)), int(st.group(2)), st.group(3)
        ac = re.search(r"(recovery|resync|reshape|check|repair)\s*=\s*([\d.]+)%(?:.*finish=([\d.]+)min)?", line)
        if ac:
            cur["action"], cur["progress"] = ac.group(1), float(ac.group(2))
            cur["finish"] = float(ac.group(3)) if ac.group(3) else None
        elif re.search(r"(resync|recovery)\s*=\s*(DELAYED|PENDING)", line):
            cur["action"] = "waiting"
        if not line.strip():
            cur = None
    return arrays


def _flatten(nodes: list[dict[str, Any]], parents: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    out = []
    for n in nodes or []:
        n = dict(n)
        kids = n.pop("children", None) or []
        n["parents"] = list(parents)
        out.append(n)
        out += _flatten(kids, parents + (str(n.get("kname") or n.get("name")),))
    return out


def _blocks() -> list[dict[str, Any]]:
    try:
        return _flatten(json.loads(_file("lsblk.json") or "{}").get("blockdevices") or [])
    except ValueError:
        return []


def _usage() -> dict[str, dict[str, int]]:
    out = {}
    for line in (_file("usage") or "").splitlines():
        mp, _, rest = line.partition("\t")
        p = rest.split()
        if len(p) == 3 and all(x.isdigit() for x in p):
            bs, total, avail = (int(x) for x in p)
            out[mp] = {"total": bs * total, "free": bs * avail}
    return out


def host_root() -> str:
    """The main folder as the NAS sees it (NAS_ROOT in .env)."""
    return os.path.normpath(os.environ.get("NAS_ROOT") or "/")


def _within(path: str, top: str) -> bool:
    return top == "/" or path == top or path.startswith(top.rstrip("/") + "/")


# ---------------------------------------------------------------- what the page shows
def overview(conn=None) -> dict[str, Any]:
    checked = (_file("checked") or "").strip() or None
    blocks = _blocks()
    by_k = {str(b.get("kname") or b.get("name")): b for b in blocks}
    by_path = {str(b.get("path")): b for b in blocks if b.get("path")}
    by_mm = {str(b.get("maj:min")): b for b in blocks if b.get("maj:min")}
    md = parse_mdstat(_file("mdstat") or "")
    usage = _usage()

    def disks_under(k: str) -> list[str]:
        """The physical drives a device sits on (a partition's disk, an array's members' disks...)."""
        b = by_k.get(k)
        if not b:
            return []
        if b.get("type") == "disk":
            return [k]
        out: list[str] = []
        for p in b.get("parents") or []:
            if by_k.get(p, {}).get("type") == "disk":
                out.append(p)
        # an md array or LVM volume is listed under each of its members by lsblk; collect them all
        for other in blocks:
            if str(other.get("kname")) == k and other.get("parents"):
                for p in other["parents"]:
                    if by_k.get(p, {}).get("type") == "disk" and p not in out:
                        out.append(p)
        return out

    # ---- volumes: what's mounted on the NAS that holds files
    main = host_root()
    vols: dict[str, dict[str, Any]] = {}
    cands: dict[str, list[tuple[dict[str, str], dict[str, Any] | None]]] = {}
    for m in parse_mountinfo(_file("mountinfo") or ""):
        mp = m["mp"]
        if mp == "/" or SYSTEM.match(mp) or "/@docker" in mp or "/docker/" in mp:
            continue
        b = by_path.get(m["source"]) or by_mm.get(m["majmin"])
        if not b and m["fstype"] not in ("zfs", "btrfs"):
            continue
        cands.setdefault(m["source"], []).append((m, b))
    for src, lst in cands.items():
        # one filesystem mounted in several places (bind mounts, a subfolder at /home): keep its top,
        # or the shallowest part of it that's mounted
        lst.sort(key=lambda x: (x[0]["root"].count("/") if x[0]["root"] != "/" else 0, len(x[0]["mp"])))
        m, b = lst[0]
        mp = m["mp"]
        k = str(b.get("kname")) if b else ""
        u = usage.get(mp) or {}
        under = disks_under(k) if k else []
        vols[mp] = {"path": mp, "fstype": m["fstype"], "device": src, "label": (b or {}).get("label") or "",
                    "total": u.get("total"), "free": u.get("free"), "disks": under,
                    "removable": bool((b or {}).get("rm")) or any(by_k.get(d, {}).get("tran") == "usb" for d in under)}
    # nested mounts (a USB drive mounted inside /volume1) stay separate volumes
    drives = configured(conn) if conn is not None else []
    added = {d["path"]: d["name"] for d in drives}
    volumes = []
    for mp, v in sorted(vols.items()):
        if _within(mp, main) and mp != main:
            v["indexed"], v["how"] = "inside", "Inside the main folder"
        elif _within(main, mp):
            v["indexed"], v["how"] = "main", "The main folder is on this volume" if mp != main else "The main folder"
        elif mp in added:
            v["indexed"], v["how"] = "added", f"Indexed as the folder “{added[mp]}”"
        else:
            v["indexed"], v["how"] = "no", "Not indexed"
        v["name"] = added.get(mp) or suggest_name(mp, v["label"])
        v["rel"] = os.path.relpath(mp, main) if v["indexed"] == "inside" else (added.get(mp) or None)
        volumes.append(v)

    # ---- pools
    pools: list[dict[str, Any]] = []
    for a in md:
        k = a["name"]
        member_disks = []
        for mem in a["members"]:
            dk = disks_under(mem["device"]) or [mem["device"]]
            member_disks.append({"device": mem["device"], "disk": dk[0], "state": mem["state"]})
        state = "healthy"
        if not a["active"]:
            state = "inactive"
        elif a["action"] in ("recovery", "reshape"):
            state = "rebuilding"
        elif a["want"] and a["have"] is not None and a["have"] < a["want"]:
            state = "degraded"
        elif a["action"] in ("resync", "check", "repair", "waiting"):
            state = "checking"
        if any(m["state"] == "failed" for m in a["members"]) and state == "healthy":
            state = "degraded"
        size = by_k.get(k, {}).get("size")
        on = [v["path"] for v in volumes if k in _chain(v["device"], by_path, blocks)]
        pools.append({"name": k, "kind": "mdadm", "level": LEVELS.get(a["level"], a["level"].upper() or "RAID"), "state": state,
                      "drives": member_disks, "want": a["want"], "have": a["have"], "map": a["map"], "action": a["action"],
                      "progress": a["progress"], "finish_min": a["finish"], "size": size, "volumes": on, "errors": None})
    for line in (_file("btrfs") or "").splitlines():
        p = line.split("\t")
        if len(p) < 6:
            continue
        uuid, label, profs, devs, miss, errs = p[:6]
        devices = devs.split()
        profiles = [x for x in profs.split() if x in LEVELS]
        multi = len(devices) > 1 or any(x not in ("single", "dup") for x in profiles)
        if not multi:
            continue
        on = [v["path"] for v in volumes if v["fstype"] == "btrfs" and any(d in _chain(v["device"], by_path, blocks) for d in devices)]
        missing = int(miss or 0)
        pools.append({"name": label or uuid[:8], "kind": "btrfs", "level": ", ".join(LEVELS.get(x, x) for x in profiles) or "btrfs",
                      "state": "degraded" if missing else "healthy",
                      "drives": [{"device": d, "disk": (disks_under(d) or [d])[0], "state": "active"} for d in devices],
                      "want": len(devices) + missing, "have": len(devices), "map": "", "action": None, "progress": None,
                      "finish_min": None, "size": None, "volumes": on, "errors": int(errs or 0)})
    for line in (_file("zfs") or "").splitlines():
        name, _, st = line.partition("\t")
        st = st.strip().upper()
        if name:
            pools.append({"name": name, "kind": "zfs", "level": "ZFS pool", "state": {"ONLINE": "healthy", "DEGRADED": "degraded"}.get(st, "failed" if st in ("FAULTED", "UNAVAIL", "SUSPENDED") else st.lower() or "unknown"),
                          "drives": [], "want": None, "have": None, "map": "", "action": None, "progress": None, "finish_min": None,
                          "size": None, "volumes": [v["path"] for v in volumes if v["fstype"] == "zfs" and v["device"].split("/")[0] == name], "errors": None})
    lvm = sorted({str(b.get("name")) for b in blocks if b.get("type") == "lvm"})

    # ---- drives
    disks = []
    for b in blocks:
        if b.get("type") != "disk" or str(b.get("name", "")).startswith(("loop", "zram", "ram", "mtdblock")) or (b.get("size") or 0) == 0:
            continue
        k = str(b.get("kname") or b.get("name"))
        in_pools = [p["name"] for p in pools if any(d["disk"] == k for d in p["drives"])]
        disks.append({"name": k, "model": (b.get("model") or "").strip(), "serial": re.sub(r"[^A-Za-z0-9_-]", "", str(b.get("serial") or "")),
                      "size": b.get("size"), "kind": "NVMe SSD" if b.get("tran") == "nvme" or k.startswith("nvme") else
                      ("eMMC" if k.startswith("mmcblk") else ("SSD" if b.get("rota") in (False, 0, "0") else "Hard drive")),
                      "usb": b.get("tran") == "usb", "pools": in_pools,
                      "volumes": [v["path"] for v in volumes if k in v["disks"]]})
    return {"checked": checked, "available": checked is not None, "disks": disks, "volumes": volumes, "pools": pools, "lvm": lvm,
            "main": main}


def _chain(device: str, by_path: dict[str, dict[str, Any]], blocks: list[dict[str, Any]]) -> list[str]:
    """A volume's device and everything it sits on (partition → array → LVM...), by kernel name."""
    b = by_path.get(device)
    if not b:
        return []
    k = str(b.get("kname"))
    out = [k]
    for x in blocks:
        if str(x.get("kname")) == k:
            out += [p for p in x.get("parents") or [] if p not in out]
    return out


def suggest_name(mp: str, label: str = "") -> str:
    n = label or os.path.basename(mp.rstrip("/")) or "Drive"
    n = re.sub(r"[^A-Za-z0-9 ._-]", "", n.lstrip("@.")).strip() or "Drive"
    return n[:1].upper() + n[1:48]


def pool_problems(info: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in info["pools"] if p["state"] not in ("healthy", "checking")]


# ---------------------------------------------------------------- the volumes OneNAS indexes besides the main folder
def configured(conn) -> list[dict[str, str]]:
    try:
        v = json.loads(db.get_state(conn, "drives") or "[]")
        return [d for d in v if isinstance(d, dict) and d.get("path") and d.get("name")]
    except ValueError:
        return []


def applied() -> str | None:
    try:
        with open(os.path.join(STATE_DIR, "drives-applied")) as f:
            return f.read().strip()
    except OSError:
        return None


def _digest(drives: list[dict[str, str]]) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(sorted((d["path"], d["name"]) for d in drives)).encode()).hexdigest()[:16]


def offline(conn) -> list[str]:
    """Added volumes that aren't there right now (unplugged, not mounted yet): the scanner leaves their
    files in the index instead of counting them as deleted."""
    out = []
    for d in configured(conn):
        full = os.path.join(config.DATA_ROOT, d["name"])
        try:
            empty = not os.listdir(full)
        except OSError:
            empty = True
        if empty or not os.path.ismount(full):
            out.append(d["name"])
    return out


def request_apply(drives: list[dict[str, str]]) -> None:
    tmp = os.path.join(STATE_DIR, "drives.json.tmp")
    with open(tmp, "w") as f:
        json.dump({"drives": drives, "digest": _digest(drives)}, f)
    os.replace(tmp, os.path.join(STATE_DIR, "drives.json"))
    open(os.path.join(STATE_DIR, "drives-request"), "w").close()


# ---------------------------------------------------------------- API
def _owner():
    if not accounts.is_owner():
        raise HTTPException(403, "Only the owner can change drives")


@router.get("/api/storage")
def get_storage():
    with db.connect() as c:
        info = overview(c)
        drives = configured(c)
        info["drives"] = drives
        info["pending"] = bool(drives or os.path.exists(os.path.join(STATE_DIR, "drives.json"))) and applied() != _digest(drives)
        info["offline"] = offline(c) if not info["pending"] else []
        info["exclude_folders"] = list(config.EXCLUDE_FOLDERS)
        info["updater"] = os.path.exists(os.path.join(STATE_DIR, "updater-alive"))
        return info


@router.post("/api/storage/refresh")
def refresh():
    _owner()
    open(os.path.join(STATE_DIR, "storage-request"), "w").close()
    return {"ok": True}


@router.post("/api/storage/drives")
def set_drives(request: Request, body: dict = Body(...)):
    """body: {drives: [{path, name}]} — the volumes besides the main folder to index, as a whole list."""
    _owner()
    with db.connect() as c:
        info = overview(c)
        can = {v["path"]: v for v in info["volumes"] if v["indexed"] in ("no", "added")}
        want: list[dict[str, str]] = []
        names: set[str] = set()
        top = set(os.listdir(config.DATA_ROOT)) if os.path.isdir(config.DATA_ROOT) else set()
        before = {d["name"] for d in configured(c)}
        for d in (body.get("drives") or [])[:16]:
            path, name = str(d.get("path") or ""), str(d.get("name") or "").strip()
            if path not in can:
                raise HTTPException(400, f"{path or 'That'} isn't a volume OneNAS can add")
            if not NAME.match(name) or name.lower() in ("users", "imports", "photos") or name.startswith("_"):
                raise HTTPException(400, f"“{name}” can't be used as a folder name: letters, numbers, spaces, dots and dashes")
            if name.lower() in names:
                raise HTTPException(400, f"Two volumes are both called “{name}”")
            if name in top and name not in before:
                raise HTTPException(400, f"The main folder already has a folder called “{name}”. Choose another name")
            names.add(name.lower())
            want.append({"path": path, "name": name})
        for d in want:                     # the folder each one is mounted on
            os.makedirs(os.path.join(config.DATA_ROOT, d["name"]), exist_ok=True)
        gone = before - {d["name"] for d in want}
        for name in gone:                  # its files leave the index now, not as deletions on the next scan
            like = name.replace("%", r"\%").replace("_", r"\_") + "/%"
            c.execute("DELETE FROM items WHERE path = %s OR path LIKE %s", (name, like))
        db.set_state(c, "drives", json.dumps(want))
        db.set_state(c, "drives_removed", json.dumps(sorted(gone | set(json.loads(db.get_state(c, "drives_removed") or "[]")) - {d["name"] for d in want})))
    request_apply(want)
    activity.log("settings", "Indexed volumes: " + (", ".join(f"{d['name']} ({d['path']})" for d in want) or "only the main folder"), request)
    return {"ok": True, "pending": True}


def tidy_removed(conn) -> None:
    """At start: the empty folders left where a removed volume used to be mounted."""
    try:
        names = json.loads(db.get_state(conn, "drives_removed") or "[]")
    except ValueError:
        return
    left = []
    for n in names:
        full = os.path.join(config.DATA_ROOT, n)
        if os.path.ismount(full):
            left.append(n)
            continue
        try:
            os.rmdir(full)
        except FileNotFoundError:
            pass
        except OSError:
            continue                     # not empty: someone put files there; leave it
    db.set_state(conn, "drives_removed", json.dumps(left))


def is_offline(conn, name: str) -> bool:
    return name in offline(conn)


def updated_recently(seconds: int = 300) -> bool:
    try:
        return time.time() - os.path.getmtime(os.path.join(STATE_DIR, "storage", "checked")) < seconds
    except OSError:
        return False
