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
import contextlib
import json
import logging
import os
import re
import threading
import time
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from . import accounts, activity, config, db, scanner

log = logging.getLogger("onenas.storage")
router = APIRouter()
STATE_DIR = os.environ.get("STATE_DIR", "/state")
MOUNTS = "/proc/self/mountinfo"        # what's mounted in OneNAS's own container
SYSTEM = re.compile(r"^/(proc|sys|dev|run|boot|etc|usr|bin|sbin|lib|lib64|opt|tmp|var|snap|rom|overlay|root|home/root)(/|$)")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,47}$")
MOST = 16              # volumes besides the main folder
# Where a volume can be for the updater to mount it: the test in updater.sh's drives_apply. It leaves out any other
# without a word, so one of those mustn't get on the list: it would show as added and "not connected" for ever.
MOUNTABLE = re.compile(r"^/[A-Za-z0-9/ ._@-]+$")
ODD_PATH = ("its path has characters other than the letters A to Z, numbers, spaces and . _ @ -. "
            "Mount it under a plainer name on the NAS, then look again")
LEVELS = {"raid0": "RAID 0 (striped, no redundancy)", "raid1": "RAID 1 (mirror)", "raid4": "RAID 4", "raid5": "RAID 5",
          "raid6": "RAID 6", "raid10": "RAID 10", "linear": "Linear (joined, no redundancy)", "single": "Single",
          "dup": "DUP (two copies on one drive)", "raid1c3": "RAID 1 (three copies)", "raid1c4": "RAID 1 (four copies)"}


def _file(name: str) -> str | None:
    # storage.old: the health service swaps the whole folder for a new one, and for an instant only the
    # previous one is there
    for d in ("storage", "storage.old"):
        try:
            with open(os.path.join(STATE_DIR, d, name), errors="replace") as f:
                return f.read()
        except OSError:
            continue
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
    """The NAS's devices (health.sh), with labels, filesystems and models filled in from the health
    container's own look at them where the main list doesn't say."""
    try:
        out = _flatten(json.loads(_file("lsblk.json") or "{}").get("blockdevices") or [])
    except ValueError:
        return []
    try:
        here = {str(b.get("kname") or b.get("name")): b for b in _flatten(json.loads(_file("lsblk-here.json") or "{}").get("blockdevices") or [])}
    except ValueError:
        here = {}
    for b in out:
        h = here.get(str(b.get("kname") or b.get("name"))) or {}
        for f in ("fstype", "label", "uuid", "model", "serial", "tran"):
            if b.get(f) in (None, "") and h.get(f) not in (None, ""):
                b[f] = h[f]
    return out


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


def _passed_by(rel: str) -> bool:
    """Whether scans go past this place in the main folder: it's left out in Settings, or in a folder they never go into."""
    names = rel.split("/")
    return (any(_within(f"/{rel}", f"/{e}") for e in config.EXCLUDE_FOLDERS if e) or scanner.system_top(names[0])
            or any(scanner.excluded(n) or config.library_dir(n) for n in names))


def _one_folder(a: str, b: str) -> bool:
    """Whether these two folders of the main folder are one and the same to OneNAS, as a disk that's mounted on both is."""
    try:
        return os.path.samefile(os.path.join(config.DATA_ROOT, a), os.path.join(config.DATA_ROOT, b))
    except OSError:
        return False                    # one of them isn't there


# ---------------------------------------------------------------- what the page shows
def overview(conn=None) -> dict[str, Any]:
    checked = (_file("checked") or "").strip() or None
    blocks = _blocks()
    by_k = {str(b.get("kname") or b.get("name")): b for b in blocks}
    by_path = {str(b.get("path")): b for b in blocks if b.get("path")}
    by_mm = {str(b.get("maj:min")): b for b in blocks if b.get("maj:min")}
    by_name = {str(b.get("name")): b for b in blocks if b.get("name")}         # /dev/mapper/vg-volume1 is "vg-volume1" to lsblk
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
    drives = configured(conn) if conn is not None else []
    added = {d["path"]: d["name"] for d in reversed(drives)}          # one that's in twice goes by its first name, as in scans
    other, since = another(drives), changed_since(drives)
    vols: dict[str, dict[str, Any]] = {}
    inside: dict[str, str] = {}         # the volumes that are mounted somewhere inside the main folder as well, and where in it
    unseen: dict[str, str] = {}         # and those that are only at a place there where OneNAS doesn't look
    cands: dict[str, list[tuple[dict[str, str], dict[str, Any] | None]]] = {}
    for m in parse_mountinfo(_file("mountinfo") or ""):
        mp = m["mp"]
        if mp == "/" or SYSTEM.match(mp) or "/@docker" in mp or "/docker/" in mp:
            continue
        b = by_path.get(m["source"]) or by_mm.get(m["majmin"]) or by_name.get(os.path.basename(m["source"]))
        # A device lsblk didn't list still counts when it's plainly a disk's filesystem: in the health
        # container, volumes on LVM (UGREEN, Synology, QNAP) can be missing from its list
        if not b and m["fstype"] not in ("zfs", "btrfs") and not (m["source"].startswith("/dev/") and m["fstype"] in DISK_FS):
            continue
        cands.setdefault(m["source"], []).append((m, b))
    for src, lst in cands.items():
        # One filesystem mounted in several places (bind mounts, a part of it at /home): keep its top. When
        # no mount shows the whole of it (a NAS that mounts a subvolume at /volume1 and another at /home),
        # the one that looks like a volume, then the shallowest part.
        lst.sort(key=lambda x: (x[0]["root"] != "/", not VOLUME_MP.match(x[0]["mp"]), x[0]["root"].count("/"), len(x[0]["mp"])))
        m, b = lst[0]
        mp = m["mp"]
        if hit := next((x[0]["mp"] for x in lst if x[0]["mp"] in added), None):
            mp = hit                                  # the place you added it by stays its name
            m = next(x[0] for x in lst if x[0]["mp"] == hit)
        k = str(b.get("kname")) if b else ""
        u = usage.get(mp) or {}
        under = disks_under(k) if k else []
        vols[mp] = {"path": mp, "fstype": m["fstype"], "device": src, "label": (b or {}).get("label") or "",
                    "total": u.get("total"), "free": u.get("free"), "disks": under,
                    "removable": bool((b or {}).get("rm")) or any(by_k.get(d, {}).get("tran") == "usb" for d in under),
                    "also": sorted({x[0]["mp"] for x in lst} - {mp}), "main_inside": ""}
        # The main folder may be in a part of this filesystem that's mounted somewhere else (/home is
        # /volume2/@home on a UGREEN): the volume can still be added, without that part twice
        if m["root"] == "/" and not _within(main, mp):
            for x, _b in lst:
                if x["root"] != "/" and _within(main, x["mp"]):
                    vols[mp]["main_inside"] = os.path.normpath(os.path.join(x["root"].lstrip("/"), os.path.relpath(main, x["mp"])))
        # Or the other way round: all that it shows is mounted somewhere inside the main folder too (the disk at /volume2
        # is at /volume1/data/media as well). Its files are indexed there then: added, each would be in OneNAS twice.
        # Unless that place is left out: then they're indexed nowhere, and adding it is the way to have them.
        if not _within(mp, main):
            for x, _b in lst:
                if x["mp"] != main and _within(x["mp"], main) and _within(m["root"], x["root"]):
                    place = os.path.normpath(os.path.join(os.path.relpath(x["mp"], main), os.path.relpath(m["root"], x["root"])))
                    (unseen if _passed_by(place) else inside).setdefault(mp, place)
    # nested mounts (a USB drive mounted inside /volume1) stay separate volumes
    volumes = []
    for mp, v in sorted(vols.items()):
        if _within(mp, main) and mp != main:
            v["indexed"], v["how"] = "inside", "Inside the main folder"
        elif _within(main, mp) or (not v["main_inside"] and any(_within(main, p) for p in v["also"])):
            v["indexed"], v["how"] = "main", "The main folder is on this volume" if mp != main else "The main folder"
        elif mp in added:
            v["indexed"], v["how"] = "added", f"Indexed as the folder “{added[mp]}”"
            if not MOUNTABLE.fullmatch(mp):
                v["how"] = f"On the list as the folder “{added[mp]}”, but OneNAS can't mount it: {ODD_PATH}"
            elif added[mp] in other:
                v["other"] = True
                v["how"] = (f"On the list as the folder “{added[mp]}”, but another disk is in its place now. OneNAS leaves this one alone, and keeps what "
                            f"it knows of the one that was added until that's back. To index this one instead, give its folder another name")
            elif added[mp] in since:
                v["how"] += ". It was connected after OneNAS had started, and OneNAS sees it when it's started again: Settings → Updates → Restart OneNAS"
            # One that was added before OneNAS noticed: which of its two places is to go is for you to say, the tags are on
            # the files of each. (Said only where OneNAS sees the two as one folder, and neither is left out already.)
            elif mp in inside and _one_folder(added[mp], inside[mp]) and not _passed_by(added[mp]):
                v["how"] += (f". It's inside the main folder too, as {inside[mp]}, so every file on it is in OneNAS twice. To have them once, untick it here, "
                             f"or leave {inside[mp]} out")
        elif mp in inside:
            v["indexed"], v["how"] = "inside", f"Inside the main folder already, as {inside[mp]}"
        else:
            v["indexed"], v["how"] = "no", "Not indexed" + (f". It's inside the main folder too, as {unseen[mp]}, where OneNAS doesn't look" if mp in unseen else "")
        if v["main_inside"] and v["indexed"] in ("no", "added"):
            v["how"] += f". The main folder is inside it ({v['main_inside']}); that part isn't indexed twice"
        v["system"] = "" if v["indexed"] != "no" else system_volume(v)
        v["name"] = added.get(mp) or suggest_name(mp, v["label"] if v["removable"] else "")      # a stick by its label, a volume by its place (pool1 says little)
        v["rel"] = (inside.get(mp) or os.path.relpath(mp, main)) if v["indexed"] == "inside" else (added.get(mp) or None)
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
    # Volumes whose drives couldn't be worked out: listed, but drive health and RAID warnings can't be tied to them
    unknown = [v["path"] for v in volumes if not v["disks"] and v["fstype"] != "zfs" and not v["system"]]
    return {"checked": checked, "available": checked is not None, "disks": disks, "volumes": volumes, "pools": pools, "lvm": lvm,
            "main": main, "unknown": unknown}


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


# ---------------------------------------------------------------- the NAS's own system volumes
# Where NAS systems keep themselves, not your files. Hidden on the page unless you ask for them: indexing
# one fills search with thousands of system files, and moving or renaming those can stop the NAS from starting.
DISK_FS = {"ext4", "ext3", "ext2", "xfs", "btrfs", "zfs", "exfat", "ntfs", "ntfs3", "fuseblk", "f2fs", "jfs", "reiserfs", "hfsplus", "apfs", "bcachefs", "vfat", "udf"}
SYSTEM_FS = {"squashfs", "overlay", "erofs", "cramfs", "iso9660", "romfs", "tmpfs", "ramfs", "vfat", "msdos", "efivarfs", "jffs2", "ubifs", "swap"}
SYSTEM_MP = re.compile(
    r"^/(rootfs|ugreen|overlay|rom|oem|factory|initrd|recovery|config|conf|cfg|ro|rw|firmware|efi|esp|\\.system"          # UGREEN, OpenWrt-like, generic
    r"|mnt/(factory|HDA_ROOT|ext|boot_config|config|overlay|rootfs|system|update|\.ix-apps|md9|md13)"                    # UGREEN, QNAP, TerraMaster, TrueNAS
    r"|volume0|share/\.system|var/db/system|var/lib/(ix-applications|kubelet|rancher|snapd|lxc|lxd|incus)"              # Asustor, TrueNAS
    r"|mnt2/(ROOT|rockstor_rockstor\w*)|usr/local/(etc|AppCentral)|DATA/\.casaos|media/(root|boot)\w*"                # Rockstor, Asustor, CasaOS/ZimaOS
    r"|run/\w+|sysroot|ostree|nix|gnu)(/|$)", re.I)                                                                   # image-based systems
SYSTEM_LABEL = re.compile(r"^(efi|esp|boot\w*|root\w*|system\w*|recovery|factory|config|swap|oem|firmware|ugreen-\w+|qts_boot\w*|synoboot\w*|unraid|truenas\w*|boot-pool|casaos\w*|zimaos\w*|hassos\w*|omv\w*)$", re.I)
SYSTEM_ZFS = re.compile(r"^(boot-pool|freenas-boot|rpool/ROOT|bpool)(/|$)|/(\.system|ix-applications|ix-apps|\.ix-apps)(/|$)", re.I)
VOLUME_MP = re.compile(r"^/(volume\d+|volumeUSB\d+/\w+|mnt/(user|disk\d+|cache\w*|pool\w*|[^/]+)|share/[^/.][^/]*|srv/[^/]+|media/[^/]+|export/[^/]+|DATA|data\w*|storage\w*|tank\w*)$")


def system_volume(v: dict[str, Any]) -> str:
    """Why this looks like part of the NAS's own system ('' when it doesn't)."""
    mp, fs = v["path"], v["fstype"]
    if fs in ("vfat", "msdos"):              # a boot partition, unless it's a stick or card you plugged in
        return "" if v["removable"] or (v["total"] or 0) >= 4 * 1024 ** 3 else "A boot partition"
    if fs in SYSTEM_FS:
        return "A read-only part of the system"
    if SYSTEM_MP.match(mp) or (fs == "zfs" and SYSTEM_ZFS.search(v["device"])):
        return "Where the NAS keeps its own system"
    if v["label"] and SYSTEM_LABEL.match(v["label"]):
        return "Where the NAS keeps its own system"
    if not v["removable"] and v["total"] and v["total"] < 12 * 1024 ** 3:
        return "Too small to be a volume for files: most likely part of the system"
    return ""


def suggest_name(mp: str, label: str = "") -> str:
    n = label or os.path.basename(mp.rstrip("/")) or "Drive"
    n = re.sub(r"[^A-Za-z0-9 ._-]", "", n.lstrip("@.")).strip() or "Drive"
    return n[:1].upper() + n[1:48]


def pool_problems(info: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in info["pools"] if p["state"] not in ("healthy", "checking")]


# ---------------------------------------------------------------- the volumes OneNAS indexes besides the main folder
def configured(conn, key: str = "drives") -> list[dict[str, str]]:
    try:
        v = json.loads(db.get_state(conn, key) or "[]")
        return [d for d in v if isinstance(d, dict) and d.get("path") and d.get("name")]
    except ValueError:
        return []


def same_volume(v: dict[str, str], d: dict[str, str]) -> bool:
    """Whether two choices are about one volume. It's known by its disk, or by its place when the health service doesn't tell the disk."""
    return v["uuid"] == d["uuid"] if v.get("uuid") and d.get("uuid") else v["path"] == d["path"]


def removed(conn, key: str = "drives_removed") -> list[str]:
    """Volumes taken off the list which OneNAS may still have mounted: until the pages have started again without
    them (tidy_removed). A scan leaves them out: read in once more, their files would count as deleted after that."""
    try:
        v = json.loads(db.get_state(conn, key) or "[]")
    except ValueError:
        return []
    on = {d["name"] for d in configured(conn)}
    return [n for n in v if isinstance(n, str) and n not in on] if isinstance(v, list) else []


def swapped(conn) -> list[str]:
    """Volumes on the list that another one has taken the place of, under the same folder name, until a scan has read
    what's there now (read_in). What it doesn't find of the one before went away with that one: nobody deleted it, and a
    few hundred deletions are the alarm for ransomware. The files can't be forgotten as soon as it's chosen: it may be the
    same stick, mounted somewhere else today, and then they're all there, and keep their tags."""
    try:
        v = json.loads(db.get_state(conn, "drives_swapped") or "[]")
    except ValueError:
        return []
    on = {d["name"] for d in configured(conn)}
    return [n for n in v if isinstance(n, str) and n in on] if isinstance(v, list) else []


def swapped_in(conn) -> list[str]:
    """Those of them that OneNAS has been started with by now, going by the file the updater starts it with. As long as the
    updater hasn't come to it, or when Docker refused the new one and the one before is back, that's the one a scan reads:
    what's gone from it was deleted by somebody, and that's news as ever."""
    names = swapped(conn)
    try:
        with open(os.path.join(STATE_DIR, "drives.compose.yml"), encoding="utf-8") as f:
            has = {os.path.basename(v["target"]): v["source"] for v in json.load(f)["services"]["worker"]["volumes"]}
    except (OSError, ValueError, LookupError, TypeError):
        return names                       # the inbox's container can't see that folder
    on = {(d["name"], d["path"]) for d in configured(conn)}
    return [n for n in names if (n, has.get(n)) in on]


def read_in(conn, away: list[str]) -> None:
    """A full scan is done, with all volumes but `away` there: what's gone from them after this was deleted by somebody.
    Not before OneNAS has started again with the last choice, though: until then the scan read what was there before. (Or
    with a part of it, when Docker refused another volume that's on the list too.)"""
    if not swapped(conn) and all(d.get("uuid") for d in configured(conn)):
        return
    with conn.transaction():
        conn.execute("SELECT 1 FROM state WHERE key = 'drives' FOR UPDATE")          # a choice made this moment waits for this
        _note_disks(conn, away)
        if swapped(conn) and (applied() == _digest(configured(conn)) or why_not()):
            read = set(swapped_in(conn)) - set(away)
            db.set_state(conn, "drives_swapped", json.dumps([n for n in swapped(conn) if n not in read]))


def _still_its_folder(name: str) -> bool:
    """For the name of a volume that was just taken off: it's still mounted there, or an empty folder is all it left.
    With something of somebody's in it, it's a folder like any other, and a volume would hide that."""
    full = os.path.join(config.DATA_ROOT, name)
    try:
        return _is_mounted(full) or not os.listdir(full)
    except OSError:
        return True                        # pulled out: until OneNAS has restarted, its mount gives nothing but errors


def forget(conn, name: str) -> None:
    """The files of a volume that's off the list leave the index, and not as deletions."""
    db.delete_many(conn, "items", "path = %s OR path LIKE %s", (name, name.replace("%", r"\%").replace("_", r"\_") + "/%"))


def applied() -> str | None:
    try:
        with open(os.path.join(STATE_DIR, "drives-applied")) as f:
            return f.read().strip()
    except OSError:
        return None


def why_not() -> str | None:
    """Why the updater couldn't start OneNAS with the last list it was given: the end of its log, as it wrote it down."""
    if os.path.exists(os.path.join(STATE_DIR, "drives-request")):
        return None                        # there's a newer list, which it hasn't tried yet
    try:
        with open(os.path.join(STATE_DIR, "drives-error"), encoding="utf-8", errors="replace") as f:
            said = f.read().strip()
    except OSError:
        return None
    # its log's last five lines, and the ones from before it began are about something else
    return (said.rpartition(" applying drives\n")[2] or said)[-2000:] or None


def _updater() -> bool:
    """Whether the updater, which starts OneNAS again with the list, is there. It says it's alive every half minute,
    but an older one didn't while it built or downloaded something, which can take a slow NAS half an hour: only a
    longer silence means that it has stopped."""
    try:
        return time.time() - os.path.getmtime(os.path.join(STATE_DIR, "updater-alive")) < 3600
    except OSError:
        return False


def _digest(drives: list[dict[str, str]]) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(sorted((d["path"], d["name"]) for d in drives)).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- which disk a volume is
# A volume is added by the place the NAS mounts it at, and for a USB drive that place is the socket's (/volumeUSB1/usbshare,
# /mnt/@usb/sdc1): another stick that's in it when OneNAS starts would be taken for the first one, whose files would count as
# deleted and lose their tags. So the filesystem's UUID is kept with the volume ("uuid", which the health service reads off
# the NAS), and one whose place holds another disk counts as not there until the owner says it's the new one. A volume
# without one, a share on another computer or one that was added before this, goes by its place alone.
_BORN = time.time()        # OneNAS's containers keep what was mounted when they started: a look from before that says nothing about it
LOOK_WAIT = 180            # seconds the health service has for a look that's asked of it (it takes half a minute at most): after that it isn't there
LOOK_MOST = 900            # or it says that it is, and is waiting for drives that have to wake up: then it has this long
SCAN_WAIT = 60             # and a scan waits this long for it
_asked = 0.0               # when this process asked it to look (time.monotonic(): a NAS often sets its clock just after it came on)


def _disks() -> dict[str, tuple[str, str]]:
    """The UUID of the filesystem at each place the NAS has one mounted, as far as the health service's list tells, and the
    number the NAS has it under now ("8:33")."""
    blocks = _blocks()
    by_path = {str(b.get("path")): b for b in blocks if b.get("path")}
    by_mm = {str(b.get("maj:min")): b for b in blocks if b.get("maj:min")}
    by_name = {str(b.get("name")): b for b in blocks if b.get("name")}
    out: dict[str, tuple[str, str]] = {}
    for m in parse_mountinfo(_file("mountinfo") or ""):
        b = by_path.get(m["source"]) or by_mm.get(m["majmin"]) or by_name.get(os.path.basename(m["source"])) or {}
        out[m["mp"]] = str(b.get("uuid") or ""), m["majmin"]              # the last that was mounted at a place is the one that's seen there
    return {mp: d for mp, d in out.items() if d[0]}


def _uuids() -> dict[str, str]:
    return {mp: uuid for mp, (uuid, _) in _disks().items()}


def _looks() -> bool:
    """Whether the health service is there. It says so at each of its turns, and one takes minutes when drives have to wake up."""
    try:
        return time.time() - os.path.getmtime(os.path.join(STATE_DIR, "health-alive")) < LOOK_MOST
    except OSError:
        return False


def _ask() -> None:
    """Has the health service look now. The worker, which does the scans, can only read the folder where that's asked for: it
    leaves word in the database, and the web app passes it on (pass_on)."""
    try:
        open(os.path.join(STATE_DIR, "storage-request"), "w").close()
    except OSError:
        with contextlib.suppress(Exception), db.connect() as c:
            db.set_state(c, "look_wanted", "1")


def pass_on() -> None:
    """In the web app, every few seconds: the look that the worker wants (_ask)."""
    with db.connect() as c:
        if db.get_state(c, "look_wanted") != "1":
            return
        db.set_state(c, "look_wanted", "0")
    open(os.path.join(STATE_DIR, "storage-request"), "w").close()


def _knows() -> str:
    """Whether the health service's list tells which disks OneNAS was started with: "yes" when it has looked since then;
    "wait" while a look that was asked for is still to come; "no" when none came, as the service isn't running: a volume goes
    by its place alone then, as it did before, since "not connected" for good would be worse. (The same for the inbox's
    container, which can't see the list.)"""
    global _asked
    if not os.path.isdir(STATE_DIR):
        return "no"
    looked = None
    for d in ("storage", "storage.old"):
        try:
            looked = os.path.getmtime(os.path.join(STATE_DIR, d, "lsblk.json"))
            break
        except OSError:
            continue
    if looked is not None and looked >= int(_BORN):
        return "yes"
    if not _asked:
        _asked = time.monotonic()
        _ask()
    waited = time.monotonic() - _asked
    return "wait" if waited < LOOK_WAIT or waited < LOOK_MOST and _looks() else "no"


def unsure(drives: list[dict[str, str]]) -> bool:
    """Whether it isn't known yet which disks are in the places of the volumes that have one written down."""
    return any(d.get("uuid") for d in drives) and _knows() == "wait"


def another(drives: list[dict[str, str]]) -> set[str]:
    """The volumes, by their folders' names, whose place holds another disk than the one that was added."""
    if not any(d.get("uuid") for d in drives) or _knows() != "yes":
        return set()
    now = _uuids()
    return {d["name"] for d in drives if d.get("uuid") and now.get(d["path"], d["uuid"]) != d["uuid"]}


def _has_another(d: dict[str, str], now: dict[str, tuple[str, str]]) -> bool:
    """Whether what OneNAS has mounted for a volume is something else than the disk that's in its place on the NAS `now`."""
    here = _mount_on(os.path.join(config.DATA_ROOT, d["name"])) if d["path"] in now else None
    return here is not None and here["majmin"] != now[d["path"]][1]


def changed_since(drives: list[dict[str, str]]) -> set[str]:
    """The volumes whose disk was put in its place, or put back there, after OneNAS had started. OneNAS keeps what it was
    started with: another stick, or what's left of one that was pulled out, which can be listed for a while yet. So they
    count as not there until it has started again, or a scan would take what it doesn't find there for deleted."""
    if not any(d.get("uuid") for d in drives) or _knows() != "yes":
        return set()
    now = _disks()
    return {d["name"] for d in drives if d.get("uuid") and _has_another(d, now)}


def _note_disks(conn, away: list[str]) -> None:
    """After a full scan: writes down the disk of each volume that has none yet (it was added before OneNAS kept them, or the
    health service couldn't read it then) and that the scan has read, so not of those in `away`. It's the one in its place."""
    drives = configured(conn)
    if all(d.get("uuid") for d in drives) or _knows() != "yes":
        return
    now = _disks()
    new = [{**d, "uuid": now[d["path"]][0]} if not d.get("uuid") and d["name"] not in away and d["path"] in now and not _has_another(d, now) else d
           for d in drives]
    if new != drives:
        db.set_state(conn, "drives", json.dumps(new))


def disks_anew(conn, names: set[str]) -> None:
    """After a restore, once the files are said to be here: a backup has the disks of the NAS it was made on written down,
    and this can be another one. For these volumes, whose files are on what's in their places now, that's forgotten, and
    the scan that comes next notes the disks they're on here (_note_disks). One that isn't mounted, with its files there all
    the same, is no volume here: they were copied into the main folder, under the name it had. It leaves the list, or it would
    be waited for as one that isn't connected, and no scan would ever go into what's a folder like any other now."""
    def in_main(name: str) -> bool:
        return (not _is_mounted(os.path.join(config.DATA_ROOT, name))
                and conn.execute("SELECT 1 FROM items WHERE starts_with(path, %s) LIMIT 1", (name + "/",)).fetchone() is not None)
    with conn.transaction():
        conn.execute("SELECT 1 FROM state WHERE key = 'drives' FOR UPDATE")          # a choice made this moment waits for this
        drives = configured(conn)
        now = [{"path": d["path"], "name": d["name"]} if d["name"] in names else d for d in drives if d["name"] not in names or not in_main(d["name"])]
        if now != drives:
            db.set_state(conn, "drives", json.dumps(now))


def _mount_on(full: str) -> dict[str, str] | None:
    """What's mounted on this folder, by the container's own list of mounts."""
    try:
        with open(MOUNTS, errors="replace") as f:
            return {m["mp"]: m for m in parse_mountinfo(f.read())}.get(os.path.realpath(full))
    except OSError:
        return None


def filesystem(name: str) -> list[str | None]:
    """Which filesystem an added volume is now ("": the one the main folder is on), to tell it from another disk's at the same place
    (apart). First what a filesystem has of its own. Its UUID, by the NAS's list of devices. And the number that the kernel has for it,
    which it makes from the UUID for ext4 and btrfs, and ZFS has one of its own: so that tells them apart also where lsblk can't look
    into a volume (one on LVM, on a Synology). Then what can be said of any disk, for a stick with exFAT, NTFS or XFS whose UUID the
    NAS doesn't tell: the kernel's number is the device's there, so every stick in that socket has the same one, and the same stick
    can have another one tomorrow. The size, the label, and the disk's serial number. None for what isn't known."""
    full = os.path.join(config.DATA_ROOT, name)
    here = _mount_on(full) or {}
    source = here.get("source", "")
    is_it = (("path", source), ("maj:min", here.get("majmin")), ("name", os.path.basename(source)))          # as overview() finds it
    blocks = _blocks()
    b = next((b for key, v in is_it if v for b in blocks if b.get(key) == v), {})
    try:
        st = os.statvfs(full)
        number, size = st.f_fsid, st.f_blocks * st.f_frsize
    except OSError:
        number = size = 0                # as from a filesystem that has no number
    major, _, minor = here.get("majmin", "").partition(":")
    device = int(major) << 8 | int(minor) & 0xff | (int(minor) & ~0xff) << 12 if major.isdigit() and minor.isdigit() else None       # as the kernel writes it
    own = str(number) if number and number != device else None
    if not source.startswith("/dev/"):   # a pool, or a share on another computer, whose size changes with whatever else is on it
        return [b.get("uuid") or None, own]
    disk = next((d for d in blocks if d.get("serial") and str(d.get("kname") or d.get("name")) in b.get("parents", ())), {})
    return [b.get("uuid") or None, own, str(number) if number and not own else None, str(size) if size else None,
            b.get("label") or None, b.get("serial") or disk.get("serial") or None]


def apart(was: list[str | None], now: list[str | None]) -> bool:
    """Whether those are two filesystems, by what's known of both (filesystem): by the first of the two that are its own, or else by any
    of the rest."""
    for a, b in list(zip(was, now))[:2]:
        if a and b:
            return a != b
    if any(x[1] and len(y) > 2 and y[2] for x, y in ((was, now), (now, was))):          # one has a number of its own, and the other only the device's
        return True
    return any(a and b and a != b for a, b in list(zip(was, now))[2:])


def _is_mounted(full: str) -> bool:
    """Whether a volume is mounted on this folder. ismount() can't tell when it's the volume that the main folder is a part
    of: it goes by the filesystem's number, and that's the same for both then. The container's own list of mounts can."""
    return os.path.ismount(full) or _mount_on(full) is not None


def _only_its_folder(full: str, path: str) -> bool:
    """Whether what's mounted on this folder is the NAS's own one at the volume's path, and not the volume: Docker takes what's
    there when OneNAS starts. It isn't empty any more once something was sent to it, and then it goes for the volume."""
    here = _mount_on(full)
    if not here:
        return False
    nas = parse_mountinfo(_file("mountinfo") or "")
    around = max((m for m in nas if m["mp"] != path and _within(path, m["mp"])), key=lambda m: len(m["mp"]), default={"mp": "/", "root": "/"})
    own = os.path.normpath(os.path.join(around["root"], os.path.relpath(path, around["mp"])))
    return here["root"] == own and not any(m["mp"] == path and m["root"] == own for m in nas)      # /home can be a part of a disk that's called /home


def wait_for_look(conn) -> None:
    """Before a scan: a moment for the health service to say which disks OneNAS was started with."""
    drives = configured(conn)
    for _ in range(SCAN_WAIT // 2):
        if not unsure(drives):
            break
        time.sleep(2)


def _not_its_disk(drives: list[dict[str, str]]) -> set[str]:
    return {d["name"] for d in drives if d.get("uuid")} if unsure(drives) else another(drives) | changed_since(drives)


def offline(conn) -> list[str]:
    """Added volumes that aren't there right now (unplugged, not mounted yet, with another disk in their place, or connected
    since OneNAS has started): the scanner leaves their files in the index instead of counting them as deleted. One that has
    its disk written down counts as not there yet for as long as the health service hasn't said which disks OneNAS was
    started with."""
    drives = configured(conn)
    other = _not_its_disk(drives)
    out = []
    for d in drives:
        full = os.path.join(config.DATA_ROOT, d["name"])
        try:
            empty = not os.listdir(full)
        except OSError:
            empty = True
        if empty or not _is_mounted(full) or _only_its_folder(full, d["path"]) or d["name"] in other:
            out.append(d["name"])
    return out


def away(conn, rel: str) -> bool:
    """Is this a place on an added volume that isn't there right now? A scan takes one with nothing on it for that. But a new
    one has nothing on it either until its first file is moved there: it is there when a drive is mounted on its folder,
    and OneNAS knows of no file on it."""
    d = next((d for d in configured(conn) if d["name"] == rel.split("/")[0]), None)
    if not d or d["name"] not in offline(conn):
        return False
    full = os.path.join(config.DATA_ROOT, d["name"])
    try:
        if os.listdir(full) or not _is_mounted(full) or _only_its_folder(full, d["path"]) or _not_its_disk([d]):
            return True
    except OSError:
        return True
    return bool(conn.execute("SELECT 1 FROM items WHERE starts_with(path, %s) LIMIT 1", (d["name"] + "/",)).fetchone())


def not_there(conn, rel: str) -> str:
    """Why nothing can go to this place right now, "" as a rule: no photo from a phone, no attachment, nothing that's moved. On an added
    volume that isn't there it would be in the empty folder that the volume leaves on the NAS, and out of sight as soon as that is back.
    The same in the main folder, when that's empty and OneNAS is on hold with the question why (scanner.main_empty): an encrypted one
    is, after a restart, until somebody has unlocked it."""
    if away(conn, rel):
        return "The drive it goes to isn't connected right now"
    if rel.split("/")[0] not in {d["name"] for d in configured(conn)} and scanner.main_gone(conn):
        return "The main folder isn't there right now. If it's encrypted, it has to be unlocked first"
    return ""


def cant_tell(conn) -> list[str]:
    """Added volumes of which it isn't known here whether another disk is in their place: the inbox's container can't see the
    health service's list (_knows). What was cut short with one of them waits for the web app (organize.recover)."""
    return [] if os.path.isdir(STATE_DIR) else [d["name"] for d in configured(conn) if d.get("uuid")]


def request_apply(drives: list[dict[str, str]]) -> None:
    tmp = os.path.join(STATE_DIR, "drives.json.tmp")
    with open(tmp, "w") as f:               # the updater mounts them by place and name: which disk each one is, is OneNAS's to know
        json.dump({"drives": [{"path": d["path"], "name": d["name"]} for d in drives], "digest": _digest(drives)}, f)
    os.replace(tmp, os.path.join(STATE_DIR, "drives.json"))
    open(os.path.join(STATE_DIR, "drives-request"), "w").close()
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(STATE_DIR, "drives-next"))


# ---------------------------------------------------------------- API
def _owner():
    if not accounts.runs_it():
        raise HTTPException(403, "Only the owner can change drives")


@router.get("/api/storage")
def get_storage(request: Request):
    from . import locked
    with db.connect() as c:
        info = overview(c)
        drives = configured(c)
        info["drives"] = [{"path": d["path"], "name": d["name"]} for d in drives]
        # (or OneNAS has just started, and the health service hasn't said yet which disks it was started with)
        info["pending"] = bool(drives or os.path.exists(os.path.join(STATE_DIR, "drives.json"))) and applied() != _digest(drives) or unsure(drives)
        info["error"] = why_not() if info["pending"] else None
        info["offline"] = offline(c) if not info["pending"] else []
        info["exclude_folders"] = locked.unsaid(c, list(config.EXCLUDE_FOLDERS))
        apps = info["app_files"] = json.loads(db.get_state(c, "app_files") or "null")
        if apps:                # what the last scan met: a folder can have been locked since
            told = locked.named(c, request, apps["folders"])
            apps["count"], apps["folders"] = apps["count"] - len(apps["folders"]) + len(told), told
        info["updater"] = _updater()
        return info


REAL = re.compile(r" - (ext[234]|xfs|btrfs|zfs|exfat|ntfs3?|fuseblk|f2fs|vfat|squashfs|udf|bcachefs) ")


def details_text(c) -> str:
    from . import __version__
    info = overview(c)
    mounts = [ln for ln in (_file("mountinfo") or "").splitlines() if REAL.search(ln) and "docker" not in ln and "containerd" not in ln]
    devs = [f"{'  ' * len(b['parents'])}{b.get('name')} {b.get('type')} {b.get('size')} {b.get('fstype') or '-'} {b.get('label') or '-'} {b.get('tran') or ''}".rstrip()
            for b in _blocks() if not str(b.get("name", "")).startswith(("zram", "ram"))]
    shown = [f"{v['path']} {v['fstype']} {v['indexed']} disks={','.join(v['disks']) or '?'}{' system' if v['system'] else ''}{' also=' + ','.join(v['also']) if v['also'] else ''}" for v in info["volumes"]]
    text = "\n".join([f"OneNAS {__version__}, main folder {info['main']}, checked {info['checked']}, devices from {(_file('lsblk-from') or '?').strip()}", "", "== mounted (from the NAS)", *mounts, "", "== devices (lsblk)", *devs,
                      "", "== RAID (mdstat)", (_file("mdstat") or "").strip(), "", "== what OneNAS lists", *shown])
    return text[:60000]


@router.get("/api/storage/details")
def details():
    """What OneNAS sees of this NAS's volumes and drives, as text to paste into a bug report when a volume
    is missing or wrongly labelled. Mount points, device names, sizes and labels; no file names, no serial numbers."""
    _owner()
    with db.connect() as c:
        return {"text": details_text(c)}


@router.post("/api/storage/refresh")
def refresh():
    _owner()
    open(os.path.join(STATE_DIR, "storage-request"), "w").close()
    return {"ok": True}


# One choice of volumes at a time (the web app is one process). The files of one that's taken off can take minutes to
# leave the index: a choice made meanwhile waits for that, or OneNAS would be started again in the middle of it, and
# the updater could be left with the older list of the two.
_choosing = threading.Lock()


@router.post("/api/storage/drives")
def set_drives(request: Request, body: dict = Body(...)):
    """body: {drives: [{path, name}]} — the volumes besides the main folder to index, as a whole list. With other: true
    for one that's on the list, the disk that's in its place now is the one to go on with (see another)."""
    _owner()
    asked = body.get("drives")
    if not isinstance(asked, list) or not all(isinstance(d, dict) for d in asked):
        raise HTTPException(400, "Send drives as a list with a path and a name for each volume, or an empty one for none")
    if len(asked) > MOST:                  # the ones past it, left out without a word, would count as taken off the list
        n = len(asked) - MOST
        raise HTTPException(400, f"OneNAS indexes up to {MOST} volumes besides the main folder. Untick {n} volume{'s' if n != 1 else ''}.")
    with _choosing, db.connect() as c:
        info = overview(c)
        can = {v["path"]: v for v in info["volumes"] if v["indexed"] in ("no", "added")}
        # On the list, and not on the NAS right now (unplugged, not mounted yet after a restart): it can stay.
        # Left off for a change to another volume, all its files would be forgotten, with their tags.
        there = {v["path"] for v in info["volumes"]}
        away = {d["path"]: d["name"] for d in configured(c) if d["path"] not in there}
        want: list[dict[str, str]] = []
        names: set[str] = set()
        taken: set[str] = set()             # volumes whose place holds another disk, which is the new one from now on
        top = set(os.listdir(config.DATA_ROOT)) if os.path.isdir(config.DATA_ROOT) else set()
        before, gone = {d["name"]: d["path"] for d in configured(c)}, set(removed(c))
        disks, now, new = {(d["path"], d["name"]): d.get("uuid") for d in configured(c)}, _uuids(), another(configured(c))
        for d in asked:
            path, name = str(d.get("path") or ""), str(d.get("name") or "").strip()
            if path not in can and path not in away:
                if rel := next((v["rel"] for v in info["volumes"] if v["path"] == path and v["indexed"] == "inside"), None):
                    raise HTTPException(400, f"{path} is inside the main folder already, as {rel}, so its files are indexed there. Adding it would put each of them in OneNAS twice")
                raise HTTPException(400, f"{path or 'That'} isn't a volume OneNAS can add")
            if not MOUNTABLE.fullmatch(path):
                raise HTTPException(400, f"OneNAS can't mount {path}: {ODD_PATH}")
            if name != away.get(path, name):
                raise HTTPException(400, f"{path} isn't connected right now. Connect it before giving its folder another name")
            for w in want:                 # its files would be there under two names, each a "copy" of the other
                if w["path"] == path:
                    raise HTTPException(400, f"{path} is in the list twice, as “{w['name']}” and “{name}”. Once is enough")
                inner, outer = (path, w["path"]) if _within(path, w["path"]) else (w["path"], path)
                # Two that are on the list already can stay, or nothing could be changed on it any more: the pages send the
                # whole list each time. A scan goes into the inner one just once (scanner.walk).
                if _within(inner, outer) and not {inner, outer} <= {x["path"] for x in configured(c)}:
                    raise HTTPException(400, f"{inner} is inside {outer}, so its files are in there already. Choose one of the two")
            if not NAME.match(name) or name.lower() in ("users", "imports", "photos") or name.startswith("_"):
                raise HTTPException(400, f"“{name}” can't be used as a folder name: letters, numbers, spaces, dots and dashes")
            if name.lower() in names:
                raise HTTPException(400, f"Two volumes are both called “{name}”")
            if name in top and name not in before and not (name in gone and _still_its_folder(name)):
                raise HTTPException(400, f"The main folder already has a folder called “{name}”. Choose another name")
            names.add(name.lower())
            # Which disk it is: the one in its place when it's added. One that's on the list stays the disk it was, whatever
            # is there today, unless this says that it's the new one. (One without, a scan notes: read_in.)
            took = d.get("other") is True and name in new and (path, name) in disks
            uuid = now.get(path) if took or (path, name) not in disks else disks[(path, name)]
            want.append({"path": path, "name": name, **({"uuid": uuid} if uuid else {})})
            if took:
                taken.add(name)
        from . import accounts, locked, offsite_files
        accounts.volumes_chosen(c, configured(c), want)          # before anything is made for them: it may say no
        for d in want:                     # the folder each one is mounted on
            try:
                os.makedirs(os.path.join(config.DATA_ROOT, d["name"]), exist_ok=True)
            except OSError:
                # A drive that was pulled out can leave a mount there that only gives errors, until OneNAS has
                # restarted: also when it's plugged in again, or another one is to take its place
                if d["name"] not in before and d["name"] not in gone:
                    raise
        # the main folder, where it's inside a volume being added: left out there, so nothing is indexed twice
        twice = {f"{d['name']}/{can[d['path']]['main_inside']}" for d in want if d["path"] in can and can[d["path"]].get("main_inside")}
        if twice - set(config.EXCLUDE_FOLDERS):
            from . import setup
            setup._save(c, "exclude_folders", sorted(set(config.EXCLUDE_FOLDERS) | twice))
            setup._reload(c)
        off = sorted((set(before) | gone) - {d["name"] for d in want})
        # (one that comes back right after it was taken off can be another one too, and the old one is still mounted)
        other = set(swapped(c)) | taken | {d["name"] for d in want if d["name"] in gone or before.get(d["name"], d["path"]) != d["path"]}
        was = configured(c)
        with c.transaction():              # before its files go, which can take a while: a scan that's under way goes by it
            db.set_state(c, "drives", json.dumps(want))
            db.set_state(c, "drives_removed", json.dumps(off))
            db.set_state(c, "drives_swapped", json.dumps([d["name"] for d in want if d["name"] in other]))
            # nor is the copy off-site of one that's new here, at another place, or said to be another disk now, cleared out for that one's files
            offsite_files.may_be_another(c, [d["name"] for d in want if d["name"] in taken or before.get(d["name"]) != d["path"]])
            locked.volumes_chosen(c, was, want)
            open(os.path.join(STATE_DIR, "drives-next"), "w").close()       # there until the updater has been asked for it (start)
        try:
            for name in off:               # they leave the index now, not as deletions on the next scan, and with them what a failed try left
                forget(c, name)
        finally:
            if taken:
                # The places are as they were, so the list would count as applied already. It is once the updater has started
                # OneNAS again: until then what's mounted here is the disk from before
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(STATE_DIR, "drives-applied"))
            request_apply(want)            # the list is saved: the updater has to have it, also when the database went away meanwhile
    activity.log("settings", "Indexed volumes: " + (", ".join(f"{d['name']} ({d['path']})" for d in want) or "only the main folder"), request)
    return {"ok": True, "pending": True}


def start() -> None:
    """Tidies up after the volumes that were taken off, beside OneNAS's start and not before it: when forgetting a big
    one's files was cut short, the rest can still take minutes. The updater hadn't been asked for the new list then, so it
    is now. (Only then: a list it was asked for and Docker refused isn't tried again by itself, nor one out of a backup.)"""
    def tidy() -> None:
        try:
            with _choosing, db.connect() as c:
                tidy_removed(c)
                if os.path.exists(os.path.join(STATE_DIR, "drives-next")):
                    request_apply(configured(c))
        except Exception as e:           # scans go on leaving those volumes out (removed), and the next start tries again
            log.warning("couldn't tidy up after a volume that was taken off the list: %s", e)
    threading.Thread(target=tidy, name="volumes", daemon=True).start()


def former(conn) -> list[str]:
    """The names of all volumes that were ever taken off the list, and aren't on it now. A folder called that is another one than the
    volume's: it stayed because something was in it (a .DS_Store is enough), or a phone made it again to send its photos there."""
    return removed(conn, "drives_former")


def tidy_removed(conn) -> None:
    """At start: the empty folders left where a removed volume used to be mounted."""
    left = []
    db.set_state(conn, "drives_former", json.dumps(sorted({*former(conn), *removed(conn)})))
    for n in removed(conn):
        full = os.path.join(config.DATA_ROOT, n)
        if _is_mounted(full):
            left.append(n)
            continue
        try:
            os.rmdir(full)
        except OSError:
            pass                         # gone, or not empty: someone put files there; leave it
        forget(conn, n)                  # what a scan had put back when it was stopped for the restart; none has read what's there now
    db.set_state(conn, "drives_removed", json.dumps(left))


def is_offline(conn, name: str) -> bool:
    return name in offline(conn)


def updated_recently(seconds: int = 300) -> bool:
    try:
        return time.time() - os.path.getmtime(os.path.join(STATE_DIR, "storage", "checked")) < seconds
    except OSError:
        return False
