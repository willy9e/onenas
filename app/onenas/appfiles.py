"""Files that belong to programs rather than to you: a Mac's Library folder in a backup, a Python install, an app's
data folder on the NAS. Nobody looks for them, and a laptop's backup has tens of thousands, so scans leave
them out of the index: no search, no tags, no filing. Nothing on the disk changes.

A folder is one by the marks its program leaves in it, not by its name alone ("Library" can be a folder of
books). Where people's own files live inside one (iCloud Drive in a Mac's Library, the photos an app on the NAS
looks after), those stay. The setting app_files turns this off; app_files_keep names folders to index anyway.
"""
from __future__ import annotations

import os
import re

from . import config

# What people keep: these stay in the index inside an app's folder on the NAS
OWN_EXT = config.IMAGE_EXT | config.MEDIA_EXT | {
    ".3g2", ".mpg", ".mpeg", ".vob", ".ogv", ".m4b", ".pdf", ".doc", ".docx", ".odt", ".rtf", ".pages", ".xls", ".xlsx", ".xlsm", ".ods", ".numbers",
    ".ppt", ".pptx", ".key", ".odp", ".epub", ".mobi", ".azw", ".azw3", ".eml", ".msg", ".mbox", ".pst", ".psd", ".ai", ".3mf", ".stl", ".step", ".stp"}

MAC_LIBRARY = {"Application Support", "Caches", "Preferences", "Containers", "Group Containers", "Keychains", "LaunchAgents", "Saved Application State", "WebKit", "Cookies"}
MAC_KEEP = {"Mobile Documents", "CloudStorage"}          # iCloud Drive, and Dropbox, OneDrive and the like: people's files
MAC_SYSTEM = {"System", "Library", "Applications", "usr", "bin", "sbin", "private", "opt", "cores", "dev", "etc", "var", "tmp"}
WINDOWS_SYSTEM = {"Windows", "Program Files", "Program Files (x86)", "ProgramData", "PerfLogs", "Recovery", "$WinREAgent"}
# Made by one kind of program, and never a name for one's own folder
PROGRAM_DIRS = {"site-packages", "DerivedData", "bower_components", "__MACOSX", "GPUCache", "Code Cache", "CacheStorage", "ShaderCache", "GrShaderCache",
                "IndexedDB", "blob_storage"}
# What a NAS's own system keeps at the top of a drive (UGREEN's UGOS, Synology's DSM, QNAP). Never @home: that's people's
NAS_SYSTEM = re.compile(r"ugos[-_.].+|@(?:docker|app\w*|tmp|database|config\w*|sys\w*|snapshots?|recently-snapshot|recycle|s2s|sharesnap|sharebin)|#snapshot|lost\+found", re.I)
PERSONAL_DIRS = {"documents", "desktop", "downloads", "pictures", "photos", "movies", "music", "videos"}
COMPOSE = {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}
# Half-finished copies and downloads, locks, databases' side files
WORKING = re.compile(r"\.(?:part|partial|crdownload|tmp|temp|lock|lck|pid|sock|swp|swo|pyc|pyo|dump|dump\.age|dump\.gz)$|(?:\.db|\.sqlite3?)-(?:wal|shm|journal)$", re.I)
MACHINE = re.compile(r"(?:[0-9a-f]{16,}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$", re.I)      # a name no person gives, with no extension

SHOWN = 300            # folders listed in Settings


def folder(name: str, dirs: set[str], files: list[str], top: bool = False) -> tuple[str, str]:
    """What a folder with these things in it is: (why, how). how is "all" (leave out everything), "mac" (all but
    MAC_KEEP), "app" (all but people's own kinds of files), or "" when it's an ordinary folder. top: the main
    folder or a volume, which is never an app's as a whole."""
    if top:
        return "", ""
    have, fs = dirs, set(files)
    if name == "Library" and len(have & MAC_LIBRARY) >= 3:
        return "Mac settings and caches", "mac"
    if name == "AppData" and have & {"Local", "Roaming", "LocalLow"}:
        return "Windows settings and caches", "all"
    if "conda-meta" in have or "pyvenv.cfg" in fs:
        return "Python and its packages", "all"
    if "Manifest.db" in fs and fs & {"Info.plist", "Manifest.plist"}:
        return "An iPhone or iPad backup", "all"
    if fs & COMPOSE and ".git" not in have and not {d.lower() for d in have} & PERSONAL_DIRS:
        return "An app's folder on the NAS", "app"
    return "", ""


def child(name: str, siblings: set[str], top: bool = False) -> str:
    """Why the folder `name` is left out, going by its name and what's beside it, or "". top: it's at the top of
    the main folder or of a volume."""
    if top and NAS_SYSTEM.fullmatch(name):
        return "The NAS's own system"
    if name.startswith("."):
        return "Hidden: programs' settings"
    if name in PROGRAM_DIRS:
        return "Programs' caches and parts"
    if name in WINDOWS_SYSTEM and "Windows" in siblings and siblings & {"Users", "Program Files"}:
        return "Windows itself"
    if name in MAC_SYSTEM and {"System", "Library", "Users"} <= siblings:
        return "macOS itself"
    return ""


def loose(name: str, how: str = "") -> bool:
    """Is this file a program's, by its name? how: the kind of folder it's in (see folder())."""
    if name.startswith(".") or WORKING.search(name):
        return True
    ext = os.path.splitext(name)[1].lower()
    return bool(MACHINE.match(name)) or (how == "app" and ext not in OWN_EXT)


class Sorter:
    """Goes along with a walk (scanner.walk) and takes programs' folders and files out of it."""

    def __init__(self, volumes=()):
        self.volumes = set(volumes)
        self.keep = tuple(config.APP_FILES_KEEP)
        self.found: list[dict[str, str]] = []
        self.count = 0                     # folders
        self.files = 0                     # single files
        self._how: dict[str, str] = {}     # what folders still to come are, for being inside a program's
        self._passed: dict[str, set[str]] = {}     # what isn't gone into or indexed, of what's in a folder (takes)

    def _note(self, rel: str, why: str) -> None:
        self.count += 1
        if len(self.found) < SHOWN:
            self.found.append({"path": rel, "why": why})

    def _kept(self, rel: str) -> bool:
        return any(rel == k or rel.startswith(k + "/") for k in self.keep)

    def _leads(self, rel: str) -> bool:
        return any(k.startswith(rel + "/") for k in self.keep)

    def sort(self, rel: str, dirs: list[str], files: list[str], there: set[str] | None = None) -> tuple[list[str], list[str]]:
        """The folders to go into and the files to index, of what's in the folder `rel` ("" is the top). there: all
        the folders in it, also ones already left out for another reason (a .git says it's someone's code)."""
        if self._kept(rel):
            return dirs, files
        how, beside, top = self._how.pop(rel, ""), there or set(dirs), not rel or rel in self.volumes
        if not how:
            why, how = folder(rel.rpartition("/")[2], beside, files, top=top)
            if how:
                self._note(rel, why)
        under = rel + "/" if rel else ""
        if how in ("all", "mac"):
            go = []
            for d in dirs:
                if how == "mac" and d in MAC_KEEP or self._kept(under + d):
                    go.append(d)
                elif self._leads(under + d):          # only the way to a folder you want indexed
                    self._how[under + d] = "all"
                    go.append(d)
            return go, []
        go = []
        for d in dirs:
            why = child(d, beside, top)
            if why and not self._kept(under + d):
                self._note(under + d, why)
                if not self._leads(under + d):
                    continue
                self._how[under + d] = "all"
            elif how:
                self._how[under + d] = how
            go.append(d)
        mine = [f for f in files if not loose(f, how)]
        self.files += len(files) - len(mine)
        return go, mine

    def start(self, sub: str) -> bool:
        """Before a walk of just the folder `sub`: goes through the folders above it. False when it's inside
        a program's folder, so there's nothing in it to index."""
        rel, base = "", config.DATA_ROOT
        for part in sub.split("/"):
            try:
                with os.scandir(os.path.join(base, rel)) as it:
                    here = [(e.name, e.is_dir(follow_symlinks=False)) for e in it]
            except OSError:
                return True
            go, _ = self.sort(rel, [n for n, d in here if d], [n for n, d in here if not d])
            if part not in go and (part, True) in here:
                return False
            rel = f"{rel}/{part}" if rel else part
        return True

    def takes(self, rel: str) -> bool:
        """Whether a scan has the file at `rel` in the index, for one that's to be there before the next one: an upload, or
        what comes back from the Trash. What's in a folder is looked up once, as thousands of files can come back into one."""
        at = ""
        for part in rel.split("/"):
            if at not in self._passed:
                # As a scan has them (scanner.walk): a link to a folder is one too, and what it's called can say whose files these are
                here = next(os.walk(os.path.join(config.DATA_ROOT, at)), None)
                if here is None:
                    return True
                self._passed[at] = {*here[1], *here[2]}.difference(*self.sort(at, here[1], here[2]))
            if part in self._passed[at]:
                return False
            at = f"{at}/{part}" if at else part
        return True

    def report(self) -> dict[str, object]:
        return {"folders": self.found, "count": self.count, "files": self.files}
