"""What the API sends back: one place that says the shape of each response the web page uses.

Three things read this file:
- app/web/tools/gen_api_types.py writes app/web/src/api-types.ts from it, so the browser's types
  can't drift from the server's.
- responses.py checks real responses against it while the tests run (and in the local browser
  checks), and fails on a field that's missing, extra or of the wrong kind. Nothing is checked on
  the NAS, so it costs nothing there.
- People: a route's docstring can point here instead of describing its reply.

Fields follow JSON, not Python: dates and times are ISO text, Postgres numerics arrive as numbers.
NotRequired marks a field some replies leave out. To add a response: write its TypedDict, add it to
ROUTES, run `python app/web/tools/gen_api_types.py`. A test fails if api-types.ts is out of date.
"""
from typing import Any, Literal, NotRequired, TypedDict

ISODate = str          # "2026-12-21"
ISOTime = str          # "2026-12-21T15:03:00+00:00"
SqlNum = float         # a count or sum straight from SQL


# ---------------------------------------------------------------- files
class Suggestion(TypedDict):
    """A filing suggestion waiting in Review, as a file's details show it."""
    id: int
    to_path: str


class _ItemFields(TypedDict, total=False):
    ext: str | None
    kind: str | None
    size: int | None
    mtime: ISOTime | None
    title: str | None
    summary: str | None
    category: str | None
    tags: list[str]
    live_id: int | None             # for a Live Photo: the id of its video half
    status: str
    hash: str | None
    locked: bool
    doc_type: str | None
    correspondent: str | None
    amount: float | None
    doc_date: ISODate | None
    ocr_source: str | None
    sensitive: bool | None          # nudity or sexual content (sensitive.py); None: not checked yet
    snippet: str | None
    score: float
    meta: dict[str, Any] | None
    error: str | None
    mime: str | None
    ocr_state: str | None
    ocr_error: str | None
    pdf_lock: str | None            # a PDF with a password: "ask", "skip" or "open" (pdf_password.py)
    text_preview: str | None
    text_len: int | None
    copies: list["Copy"]
    conversion: "Conversion | None"  # the searchable PDF OneNAS made, and where the original went
    suggestion: Suggestion | None
    has_thumb: bool
    versions: int                   # earlier versions kept (a file's details)
    shipping: "ShippingInfo | None"  # the package a label or paper is about (shipping.py)
    damaged: bool                   # the bit-rot check found it changed without being saved
    bucket: str                     # a property's page: which bucket it went in
    # music
    artist: str | None
    album: str | None
    track_artist: str | None
    track: str | None
    length: str | None
    year: str | int | None          # a song's year tag, or the year a property's document is from
    genre: str | None
    position: float
    duration: float | None


class Item(_ItemFields):
    """A file OneNAS has indexed. Lists send some of these fields; a file's details send most."""
    id: int
    path: str
    name: str
    expires: NotRequired[ISODate | None]


class Due(_ItemFields):
    """A dated thing in Coming up: a document's date, or one from an add-on (a warranty or a lease ending).
    Those aren't files, so their id is null; they open at their link."""
    id: int | None
    name: str
    path: str
    expires: ISODate
    source: str                         # "document", or the add-on's kind ("inventory", "lease")
    what: str
    label: str
    warn_days: int
    days_left: int
    inventory_id: NotRequired[int]
    reminder_id: NotRequired[int]
    unit_id: NotRequired[int]
    property_id: NotRequired[int]
    file_id: NotRequired[int | None]
    link: NotRequired[str]             # where an add-on's entry opens (#/inventory)
    icon: NotRequired[str]


class Address(TypedDict, total=False):
    """A postal address read off a label; what it doesn't say is left out."""
    name: str
    company: str
    street: str
    city: str
    state: str
    zip: str
    country: str


# The package a file is about: its label, or a paper that mentions its tracking number (shipping.py)
ShippingInfo = TypedDict("ShippingInfo", {
    "carrier": str, "carrier_name": str, "number": str, "url": str | None,      # url: the carrier's page for this number
    "direct": bool,                 # false: the page is 17TRACK's, for a carrier without one that takes a number
    "label": bool, "direction": str,                                            # direction: "sent", "received" or ""
    "service": NotRequired[str], "weight": NotRequired[str], "postage": NotRequired[float], "shipped": NotRequired[ISODate],
    "from": NotRequired[Address], "to": NotRequired[Address]})


class Copy(TypedDict):
    id: int
    path: str


class Conversion(TypedDict):
    id: int
    original: str
    at: ISOTime


class SearchResult(TypedDict):
    results: list[Item]
    total: int
    note: NotRequired[str | None]
    corrected: NotRequired[str | None]
    original: NotRequired[str]


class FacetRow(TypedDict):
    v: str
    n: int


class YearRow(TypedDict):
    v: int
    n: int


class Facets(TypedDict):
    """How many files have each value, for the filters beside the results."""
    kind: list[FacetRow]
    category: list[FacetRow]
    doc_type: list[FacetRow]
    correspondent: list[FacetRow]
    tag: list[FacetRow]
    year: list[YearRow]


class BrowseFolder(TypedDict):
    name: str
    files: int
    bytes: int
    mtime: ISOTime | None
    locked: NotRequired[bool]


class BrowseResult(TypedDict):
    path: str
    folders: list[BrowseFolder]
    files: list[Item]
    more: NotRequired[bool]         # sent when the folder has more files than the 3,000 listed
    missing: NotRequired[bool]      # sent when there's no such folder on the NAS (the reply is still a 200)
    locked: NotRequired[bool]       # sent to the owner for a locked folder: what's in it is in /api/locked/list, once it's open


class Uploaded(TypedDict):
    """A file added in Browse (POST /api/fs/upload)."""
    path: str                       # where it is now: a taken name got (2)
    bytes: int
    id: int | None                  # None: a file OneNAS doesn't index (.DS_Store, a program's own, a folder that's left out)


TrashEntry = TypedDict("TrashEntry", {
    "path": str,                    # where it is in the Trash: "_to_delete/Docs/a.txt"
    "from": str,                    # where it was
    "folder": bool,                 # a folder that went in whole: one entry
    "files": NotRequired[int],      # how many are in such a folder
    "bytes": int,
    "at": ISOTime,                  # when it came in
    "empties": NotRequired[ISOTime],    # when it's deleted for good; absent when nothing is (Trash days 0), or not this by itself (some links)
})


class TrashList(TypedDict):
    """The Trash page (GET /api/trash)."""
    items: list[TrashEntry]         # the newest 5,000 at most, newest first
    bytes: int                      # of everything in the Trash, listed or not
    days: int                       # Trash days: 0 keeps everything
    total: int                      # how many things are in the Trash
    more: int                       # of those, how many `items` leaves out


class PutBack(TypedDict):
    """What was put back from the Trash (POST /api/trash/restore)."""
    restored: int
    paths: list[str]                # where each is now: a taken name got (2)
    errors: list[str]               # "path: why" for those that couldn't be put back, the first 20


class DeletedForGood(TypedDict):
    """What was deleted from the Trash for good (POST /api/trash/delete)."""
    deleted: int
    bytes: int                      # the room it took
    errors: list[str]               # "path: why" for what couldn't be deleted, the first 20


class SavedSearch(TypedDict):
    id: int
    name: str
    params: dict[str, str]
    watch: NotRequired[bool]
    watch_last_id: NotRequired[int | None]
    created_at: NotRequired[ISOTime]


# ---------------------------------------------------------------- photos
class _PhotoBase(TypedDict):
    id: str
    url: str


class Photo(_PhotoBase, total=False):
    """A photo or video in Immich. One opened from the map starts with only id and url."""
    name: str | None
    type: str | None
    taken: str | None
    duration: str | None
    live: str | None                # a Live Photo: the id of its video clip
    checksum: str | None
    place: str
    camera: str
    lens: str
    settings: str
    dims: str
    bytes: int
    people: list[str]
    caption: str | None
    sensitive: bool


class PhotoSearch(TypedDict):
    enabled: bool
    results: list[Photo]
    error: NotRequired[str]


class PhotoPage(TypedDict):
    enabled: bool
    items: list[Photo]
    next: int | None
    error: NotRequired[str]


class MapPhoto(TypedDict):
    id: str
    lat: float
    lon: float
    place: str
    sensitive: NotRequired[bool]    # only on the ones marked sensitive (sensitive.py), and then true


class MapFile(TypedDict):
    id: int
    lat: float
    lon: float
    name: str
    kind: str | None
    folder: str
    track: NotRequired[list[tuple[float, float]]]
    sensitive: NotRequired[bool]    # only on the ones marked sensitive, and then true


class MapPoints(TypedDict):
    """Geotagged Immich photos and NAS files."""
    immich: list[MapPhoto]
    files: list[MapFile]
    immich_error: str | None


# ---------------------------------------------------------------- review
class SuggestionGroup(TypedDict):
    key: str | None
    n: int
    folders: int        # how many of them are whole folders
    avg_conf: float
    renames: int        # of them, how many stay in their folder and only get another name
    examples: list[str]


class FoundFilms(TypedDict):
    """Folders with movies or shows in them that lie outside the Library's folders (films.py), by where they would go."""
    kind: str           # movie or show
    to: str
    n: int
    newest: int
    examples: list[str]


class SuggestionGroups(TypedDict):
    total: int
    matching: int       # how many fit the filters, also in groups past the 200 sent
    newest: int | None  # the last of those to come in: sent back as `upto`, a press takes only what was counted
    groups: list[SuggestionGroup]
    found: list[FoundFilms]


class QueueRow(TypedDict):
    """One suggestion waiting in Review, with what's known about its file."""
    id: int
    item_id: int
    from_path: str
    to_path: str
    reason: str | None
    confidence: float
    status: str
    error: str | None
    created_at: ISOTime
    decided_at: ISOTime | None
    summary: str | None
    category: str | None
    tags: list[str]
    size: int | None
    ext: str | None
    kind: str | None
    correspondent: str | None
    doc_type: str | None
    sensitive: bool     # marked sensitive: its picture is blurred for an account that blurs those
    folder: bool        # from_path and to_path are a whole folder's; item_id is the biggest video in it
    found: str | None   # movie or show: found by its name (films.py)


class HistoryRow(TypedDict):
    """A decision in Review's History, and whether it can still be undone."""
    id: int
    item_id: int
    from_path: str
    to_path: str
    status: str
    error: str | None
    decided_at: ISOTime | None
    confidence: float | None
    ext: str | None
    kind: str | None
    sensitive: bool     # as in QueueRow
    folder: bool        # as in QueueRow
    move_id: int | None
    undone_at: ISOTime | None
    has_pending: bool
    can_undo: bool


class History(TypedDict):
    rows: list[HistoryRow]
    counts: dict[str, int]
    total: int


class BulkFailure(TypedDict):
    id: int
    error: str


class BulkResult(TypedDict):
    done: list[int]
    failed: list[BulkFailure]


class ReviewView(TypedDict):
    """A saved Review view: the filters it sets."""
    name: str
    by: NotRequired[str]
    min: NotRequired[float]
    max: NotRequired[float]
    kind: NotRequired[str]
    src: NotRequired[str]
    q: NotRequired[str]


class Move(TypedDict):
    """A file moved or renamed (a bulk rename's moves share a batch)."""
    id: int
    suggestion_id: int | None
    item_id: int | None
    from_path: str
    to_path: str
    moved_at: ISOTime
    undone_at: ISOTime | None
    folder: bool        # a whole folder, filed by Review
    batch: str | None


class DupeFile(TypedDict):
    id: int
    path: str
    mtime: ISOTime | None
    ext: str | None
    kind: str | None


class DupeGroup(TypedDict):
    hash: str
    copies: int
    size: int
    wasted: int
    files: list[DupeFile]


class Duplicates(TypedDict):
    groups: list[DupeGroup]
    total_groups: int
    total_wasted: int
    trash_days: int     # the Trash deletes a copy set aside this many days after it went in; 0: never by itself


class Rule(TypedDict):
    """A filing rule."""
    id: int
    name: str
    enabled: bool
    field: Literal["any", "name", "path", "text"]
    match_type: Literal["contains", "regex", "ext"]
    pattern: str
    set_category: str | None
    add_tags: list[str]
    target_folder: str | None
    priority: int
    created_at: ISOTime


# ---------------------------------------------------------------- status
class DiskSpace(TypedDict):
    used: int
    total: int


class Verified(TypedDict):
    ok: bool
    at: str | None


class SidebarBackup(TypedDict):
    state: str
    label: str
    day: NotRequired[str]
    time: NotRequired[str]
    verified: NotRequired[Verified]


class Sidebar(TypedDict):
    """The sidebar's bottom card."""
    ai_ok: bool
    version: str
    disk: DiskSpace | None
    backup: SidebarBackup


# ---------------------------------------------------------------- tasks (tasks.py)
class TaskNow(TypedDict):
    key: str
    name: str
    icon: str
    detail: str                         # the file it's at
    active: bool                        # this very moment (false: did some seconds ago, between batches)
    left: int | None


class TasksNow(TypedDict):
    """The sidebar's line: what's being worked on, and OneNAS's CPU and memory."""
    jobs: list[TaskNow]
    cpu: float | None                   # percent of the whole processor
    mem: int | None
    mem_total: int | None
    cores: int


class Task(TypedDict):
    key: str
    name: str
    icon: str
    what: str
    state: str                          # running | waiting | paused | idle | failed | off
    why: str
    detail: str
    left: int | None
    hour: int                           # finished in the last hour, and day
    day: int
    last: str | None
    eta: int | None                     # seconds, at the last hour's pace
    progress: list[int] | None          # [done, total]
    mode: str | None                    # auto | night | off; null: it can't be paused


class TaskControl(TypedDict):
    """Pausing, only at night, and the CPU share (PUT /api/tasks/control)."""
    paused: bool
    paused_until: float | None
    night_all: bool
    night: list[int]                    # [from, to] hours
    is_night: bool
    jobs: dict[str, str]
    cpu: int                            # percent of the processor


class TaskContainer(TypedDict):
    name: str
    cpu: float | None                   # percent of one core
    mem: int | None
    live: bool                          # false: up to a minute old


class Tasks(TypedDict):
    tasks: list[Task]
    errors: int                         # files that couldn't be read
    ai_ok: bool
    in_use: bool
    worker_ok: bool
    control: TaskControl
    containers: list[TaskContainer]
    cpu: float | None
    mem: int | None
    mem_total: int | None
    cores: int


class StatusCount(TypedDict):
    status: str
    n: int


class CategoryCount(TypedDict):
    category: str
    n: int


class KindCount(TypedDict):
    kind: str | None
    n: int
    bytes: SqlNum


class Totals(TypedDict):
    n: int
    bytes: SqlNum


class ErrorRow(TypedDict):
    path: str
    error: str | None


class Stats(TypedDict):
    status: list[StatusCount]
    categories: list[CategoryCount]
    kinds: list[KindCount]
    totals: Totals
    pending: int
    errors: list[ErrorRow]
    state: dict[str, str | None]
    categories_all: list[str]
    immich: bool
    due_30: int
    due_counts: dict[str, int]       # Coming up in the next month, week, and overdue
    missing_details: int
    uncategorized: int               # read, but of no document type that's on the list


class MailImport(TypedDict):
    sender: str
    subject: str
    files: list[str]
    at: ISOTime


class OcrFailed(TypedDict):
    """A PDF that couldn't be made searchable, and why."""
    id: int
    name: str
    path: str
    lock: str | None                # it needs a password: "ask", or "skip" when you said not to ask
    why: str


class Intake(TypedDict):
    online: bool
    inbox: str
    in_inbox: int
    auto_file: bool
    mail_enabled: bool
    mail_last: str | None
    mail_error: str | None
    mail_recent: list[MailImport]
    mail_emails: int
    mail_files: int
    ocr: dict[str, int]
    ocr_failed: list[OcrFailed]
    pdf_unchecked: int


class BackupFile(TypedDict):
    file: str
    day: str
    time: str
    bytes: int
    env: bool                       # its .env (settings and keys) was saved beside it
    settings: bool                  # and its settings file


class BackupStatus(TypedDict, total=False):
    state: str
    message: str
    file: str
    bytes: int
    at: str


class BackupVerify(TypedDict, total=False):
    ok: bool
    file: str
    at: str
    items: int
    message: str


class Backups(TypedDict):
    online: bool
    status: BackupStatus | None
    files: list[BackupFile]
    count: int
    total_bytes: int
    keep: int
    hour: str
    dir: str
    verify_days: int
    verify: BackupVerify | None


class Drive(TypedDict):
    name: str
    key: str                        # its serial number: the link to its details
    device: str
    type: str
    serial: str
    size: int | None
    temp: int | None
    hours: int | None
    wear: NotRequired[int]
    usb: bool | None                # plugged in by USB, inside the NAS, or can't be told
    status: str
    notes: list[str]


class DriveFact(TypedDict):
    label: str
    value: str


class DriveReadings(TypedDict):
    temp: int | None
    hours: int | None
    reallocated: int | None
    pending: int | None
    uncorrectable: int | None
    crc: int | None
    wear: int | None
    media_errors: int | None
    written: int | None


class DriveIssue(TypedDict):
    name: str
    value: str
    what: str                       # what it means, in plain words
    was: str | None


class DriveAttribute(TypedDict):
    id: int | None
    name: str
    value: int | None
    worst: int | None
    thresh: int | None
    raw: str
    failing: bool
    watch: bool


class DriveNvme(TypedDict):
    name: str
    raw: str


class DriveTest(TypedDict):
    kind: str
    result: str
    passed: bool | None
    hours: int | None


class DriveDay(TypedDict):
    day: ISODate
    temp: int | None
    hours: int | None
    reallocated: int | None
    pending: int | None
    uncorrectable: int | None
    wear: int | None
    written: int | None


class DriveDetail(Drive):
    """One drive in full (Status → click a drive)."""
    advice: str
    facts: list[DriveFact]
    readings: DriveReadings
    previous: DriveReadings | None
    temp_min: int | None
    temp_max: int | None
    power_cycles: int | None
    unsafe_shutdowns: int | None
    errors_logged: int | None
    issues: list[DriveIssue]
    attributes: list[DriveAttribute]
    nvme: list[DriveNvme]
    tests: list[DriveTest]
    can_test: bool
    history: list[DriveDay]
    checked: str | None
    test_running: bool


class DriveHealth(TypedDict):
    online: bool
    drives: list[Drive]
    checked: NotRequired[str | None]
    note: NotRequired[str | None]


# ---------------------------------------------------------------- storage: drives, pools, volumes
class StorageDisk(TypedDict):
    name: str
    model: str
    serial: str
    size: int | None
    kind: str
    usb: bool
    pools: list[str]
    volumes: list[str]


class Text(TypedDict):
    text: str


class StorageVolume(TypedDict):
    path: str
    fstype: str
    device: str
    label: str
    total: int | None
    free: int | None
    disks: list[str]
    removable: bool
    also: list[str]                     # other places the same filesystem is mounted (/home on /volume1)
    main_inside: str                    # where in it the main folder is, when that's mounted elsewhere too ("@home/me")
    system: str                         # why it looks like the NAS's own system volume ("" when it doesn't): hidden unless asked for
    indexed: Literal["main", "inside", "added", "no"]
    how: str
    name: str
    rel: str | None
    other: NotRequired[bool]            # it's on the list, and another disk than the one that was added is in its place


class PoolDrive(TypedDict):
    device: str
    disk: str
    state: str


class StoragePool(TypedDict):
    name: str
    kind: Literal["mdadm", "btrfs", "zfs"]
    level: str
    state: str                      # healthy, degraded, rebuilding, checking, inactive, failed...
    drives: list[PoolDrive]
    want: int | None
    have: int | None
    map: str
    action: str | None
    progress: float | None
    finish_min: float | None
    size: int | None
    volumes: list[str]
    errors: int | None


class DriveChoice(TypedDict):
    path: str
    name: str


class AppFolder(TypedDict):
    path: str
    why: str


class AppFiles(TypedDict):
    """What the last scan left out of the index as programs' own (appfiles.py)"""
    folders: list[AppFolder]            # the first few hundred
    count: int
    files: int                          # single files, beside those folders


class Storage(TypedDict):
    checked: str | None
    available: bool
    disks: list[StorageDisk]
    volumes: list[StorageVolume]
    pools: list[StoragePool]
    lvm: list[str]
    main: str
    unknown: list[str]                  # volumes OneNAS can't tell the drives of
    drives: list[DriveChoice]
    pending: bool
    error: str | None                   # why the updater couldn't start OneNAS with the list that's pending
    offline: list[str]
    exclude_folders: list[str]
    app_files: AppFiles | None          # null before the first scan, or when it's turned off
    updater: bool


# ---------------------------------------------------------------- Apps (Docker containers)
class App(TypedDict):
    name: str
    image: str
    state: str
    health: str | None
    up_since: str | None
    up_seconds: int | None
    restarts: int
    exit_code: int | None
    project: str
    service: str
    ports: list[str]
    cpu: float | None
    mem: str | None
    mem_pct: float | None
    update: bool | None
    built_here: bool
    can_restart: bool


class Apps(TypedDict):
    online: bool
    apps: list[App]
    checked: str | None
    updates_checked: str | None
    problems: list[str]
    updates: list[str]


class AppLog(TypedDict):
    ready: bool
    text: str
    at: str | None


# ---------------------------------------------------------------- import a Google Takeout or iCloud export
class ImportCandidate(TypedDict):
    path: str
    size: int | None
    folder: bool


class ImportStatus(TypedDict):
    state: Literal["running", "done", "failed", "cancelled"]
    sources: list[str]
    done: int
    total: int
    imported: int
    duplicates: int
    dated: int
    bytes: int
    errors: list[str]          # the first 50 files that couldn't be imported, and why
    failed: NotRequired[int]   # how many there were (an import that an older OneNAS did doesn't say)
    folders: list[str]
    message: str
    at: str


class ImportState(TypedDict):
    candidates: list[ImportCandidate]
    status: ImportStatus | None


# ---------------------------------------------------------------- photos on the NAS (Photos without Immich)
class NasPhoto(TypedDict):
    id: int
    name: str
    kind: str
    path: str
    size: int | None
    sensitive: bool | None
    taken: str | None
    live_id: NotRequired[int]       # for a Live Photo: the id of its video half, which isn't listed itself


class NasPhotos(TypedDict):
    items: list[NasPhoto]
    next: int | None


class SensitiveStatus(TypedDict):
    on: bool
    nas_checked: int
    nas_total: int
    nas_flagged: int
    immich_checked: int
    immich_flagged: int


# ---------------------------------------------------------------- the search box's suggestions
class SuggestFolder(TypedDict):
    path: str
    n: int


Right = Literal["add", "organize", "delete", "share", "ask", "addons"]


class Me(TypedDict):
    """Who is signed in. `role` is one that an app from before there were switches knows; what counts is `rights`."""
    name: str
    login: str
    email: str
    role: Literal["owner", "editor", "viewer"]
    level: Literal["owner", "admin", "editor", "contributor", "viewer"]
    rights: list[Right]
    owner: bool
    admin: bool                 # runs OneNAS: the owner, or an Admin
    folders: list[str]
    home: str | None
    needs_profile: bool
    twofa: bool


class SignIn(TypedDict):
    id: str
    created: ISOTime
    last_seen: ISOTime
    ip: str | None
    agent: str | None
    current: bool


class Account(TypedDict):
    id: int
    name: str
    display: str
    role: Literal["editor", "viewer"]
    level: Literal["admin", "editor", "contributor", "viewer"]
    rights: list[Right]
    folders: list[str]
    ends_on: ISODate | None
    disabled: bool
    ended: bool
    twofa: bool
    created_at: ISOTime
    last_login: ISOTime | None
    signed_in: NotRequired[int]
    same_folder: NotRequired[list[str]]


class PersonRef(TypedDict):
    id: int
    name: str


class Suggestions(TypedDict):
    files: list["Item"]
    folders: list[SuggestFolder]
    categories: list[str]
    senders: list[str]
    people: list[PersonRef]


# ---------------------------------------------------------------- people (faces.py)
class PersonCard(TypedDict):
    id: int
    name: str | None
    hidden: bool
    photos: int
    cover: int | None                   # a face id (/api/faces/<id>/thumb)


class People(TypedDict):
    people: list[PersonCard]
    available: bool                     # the face models are in this OneNAS
    on: bool                            # Settings → Smart features: find faces
    left: int                           # photos not looked at yet
    faces: int


class PersonPhoto(TypedDict):
    id: int
    name: str
    path: str
    mtime: str | None
    kind: str | None
    sensitive: bool | None              # as for any file (sensitive.py); None: not checked yet
    face: int
    live_id: NotRequired[int]           # for a Live Photo: the id of its video half


class PersonInfo(TypedDict):
    id: int
    name: str | None
    hidden: bool


class PersonPage(TypedDict):
    person: PersonInfo
    photos: list[PersonPhoto]
    total: int


class FaceInPhoto(TypedDict):
    id: int
    box: list[float]
    person_id: int | None
    name: str | None


# ---------------------------------------------------------------- albums and sharing (albums.py)
class AlbumCard(TypedDict):
    id: int
    name: str
    smart: bool
    owner: str
    cover: int | None
    cover_sensitive: bool              # the cover is marked sensitive: blurred for an account that blurs those
    created_at: str
    others_add: bool
    files: int
    shared_with: list[str]
    mine: bool
    shared_by: str | None              # who shared it with me (None: it's mine)


class AlbumInfo(TypedDict):
    id: int
    name: str
    smart: dict[str, str] | None
    mine: bool
    others_add: bool
    cover: int | None
    shared_by: str | None


class AlbumPage(TypedDict):
    album: AlbumInfo
    items: list["Item"]
    total: int
    shared_with: list[PersonRef]


class FolderShare(TypedDict):
    id: int
    path: str
    created_at: str
    user_id: NotRequired[int]
    user_name: NotRequired[str]
    shared_by: NotRequired[str]


class SharedPage(TypedDict):
    folders: list[FolderShare]          # shared with me (each has shared_by)
    mine: list[FolderShare]             # what I've shared, one row per account
    albums: list[AlbumCard]
    users: list[PersonRef]


# ---------------------------------------------------------------- when the NAS will be full (analytics.forecast)
class ForecastPoint(TypedDict):
    day: str
    used: int


class Forecast(TypedDict):
    used: int | None
    total: int | None
    per_day: int | None                 # bytes a day, over the last 90 days
    days_left: int | None
    full_on: str | None
    days: int                           # how many daily readings it's based on
    points: list[ForecastPoint]


# ---------------------------------------------------------------- folders that are copies of each other
class FolderPair(TypedDict):
    a: str
    b: str
    files: int
    bytes: int
    a_files: int
    b_files: int
    a_inside_b: bool
    b_inside_a: bool


class FolderPairs(TypedDict):
    pairs: list[FolderPair]


# ---------------------------------------------------------------- interface options (prefs.py)
class Prefs(TypedDict):
    prefs: dict[str, Any]
    defaults: dict[str, Any]
    locked: dict[str, Any]
    name: NotRequired[str]


class TestResult(TypedDict):
    """What a "Test connection" button gets back."""
    ok: bool
    message: str
    models: NotRequired[list[str]]  # the AI test: the models on that computer
    failed: NotRequired[list[str]]  # the test of the places for alerts: those that didn't get it, while another did


# ---------------------------------------------------------------- analytics
class FoundBackup(TypedDict):
    kind: str
    name: str
    path: str
    bytes: int
    files: int
    last: float | None
    snapshots: NotRequired[int]
    status: Literal["good", "warning", "serious"] | None


class VolumeDisk(TypedDict):
    total: int
    free: int
    used: int


class GroupBytes(TypedDict):
    name: str
    bytes: int


class FolderBytes(TypedDict):
    path: str
    bytes: int
    files: int


class VolumeScan(TypedDict):
    at: str
    seconds: int
    whole_volume: bool
    truncated: bool
    disk: VolumeDisk | None
    groups: list[GroupBytes]
    folders: list[FolderBytes]
    backups: list[FoundBackup]
    recycle: int
    thumb_cache: int
    files: int


class FilesBytes(TypedDict):
    files: SqlNum
    bytes: SqlNum


class KindBytes(FilesBytes):
    kind: str | None


class ExtBytes(FilesBytes):
    ext: str


class PathBytes(FilesBytes):
    path: str


class YearBytes(FilesBytes):
    year: int | None


class CategoryBytes(FilesBytes):
    category: str


class CameraBytes(FilesBytes):
    camera: str
    raw: SqlNum


class LargeFile(TypedDict):
    id: int
    path: str
    name: str
    kind: str | None
    size: int | None


class Cleanup(TypedDict):
    duplicates: FilesBytes
    old: FilesBytes
    installers: FilesBytes
    big_videos: FilesBytes


class HistoryDay(TypedDict):
    day: ISODate
    used: SqlNum
    total: SqlNum


class IndexStats(TypedDict):
    totals: FilesBytes
    kinds: list[KindBytes]
    exts: list[ExtBytes]
    folders: list[PathBytes]
    subfolders: list[PathBytes]
    years: list[YearBytes]
    largest: list[LargeFile]
    categories: list[CategoryBytes]
    cameras: list[CameraBytes]
    cleanup: Cleanup
    history: list[HistoryDay]


class Analytics(TypedDict):
    index: IndexStats
    volume: VolumeScan | None
    running: bool
    backup_warn_days: int
    groups: list[str]
    forecast: "Forecast"


class BinFile(TypedDict):
    path: str
    bytes: int
    changed: float


class BinFolder(TypedDict):
    path: str
    bytes: int
    files: int
    largest: list[BinFile]
    oldest: list[BinFile]
    opens: bool


class RecycleBin(TypedDict):
    at: str
    root: str
    truncated: bool
    bytes: int
    files: int
    count: int
    folders: list[BinFolder]


class BinEntry(TypedDict):
    name: str
    path: str
    bytes: int
    changed: float
    opens: bool


class BinListing(TypedDict):
    """One folder inside a recycle folder."""
    folder: str
    path: str
    folders: list[BinEntry]
    files: list[BinEntry]
    more: int


class RecyclePage(TypedDict):
    """The NAS's own recycle folders (the Recycle bin page)."""
    bin: RecycleBin | None
    running: bool


# ---------------------------------------------------------------- music
class Playlist(TypedDict):
    id: int
    name: str
    n: int
    cover: int | None


class PlaylistDetail(TypedDict):
    id: int
    name: str
    tracks: list[Item]
    created_at: NotRequired[ISOTime]


class Album(TypedDict):
    artist: str
    album: str
    n: int
    year: str | None
    cover: int | None
    newest: NotRequired[int]


class Albums(TypedDict):
    albums: list[Album]
    tracks: int
    artists: int


class Artist(TypedDict):
    artist: str
    n: int
    albums: int
    cover: int | None


# ---------------------------------------------------------------- bit-rot check and versions
class IntegrityIssue(TypedDict):
    """A file whose contents changed while its size and date stayed the same, or that can't be read any more."""
    id: int
    item_id: int | None
    path: str
    size: int | None
    found_at: ISOTime
    unreadable: bool                # it's there and the disk doesn't give it back (the others changed by themselves)
    has_good_copy: bool             # an earlier version has the contents it should have


class Integrity(TypedDict):
    on: bool
    days: int
    files: int
    checked: int                    # checked in the last `days` days
    due: int
    last: str | None
    issues: list[IntegrityIssue]
    resolved: int


class FileVersion(TypedDict):
    id: int
    size: int
    mtime: ISOTime | None
    saved_at: ISOTime
    current: bool                   # the file is like this now


class VersionsSummary(TypedDict):
    versions: int
    files: int
    bytes: int
    on: bool
    keep: int
    max_mb: int


# ---------------------------------------------------------------- the browser's own route table
# (method, path as the route declares it) -> what it sends back
# ---------------------------------------------------------------- your files off-site
class FilesOffsiteCheck(TypedDict):
    ok: bool
    checked: int
    bad: list[str]


class FilesOffsiteRestored(TypedDict):
    folder: str
    night: str
    ok: bool
    at: ISOTime                     # when it ended
    to: NotRequired[str]            # none for one that failed on an older OneNAS
    error: NotRequired[str]


class FilesOffsitePuttingBack(TypedDict):
    folder: str
    night: str
    to: str
    at: ISOTime                     # since when


class FilesOffsiteStatus(TypedDict):
    # state and message: how the copy stands. None when a folder was put back before anything was copied
    state: NotRequired[Literal["running", "done", "failed", "held"]]     # held: off-site copies are on hold (changes.py)
    message: NotRequired[str]
    at: ISOTime
    folders: NotRequired[list[str]]
    versions_removed: NotRequired[int]
    check: NotRequired[FilesOffsiteCheck]
    restored: NotRequired[FilesOffsiteRestored]


class FilesOffsite(TypedDict):
    """Settings → Backups: your chosen folders copied off-site."""
    configured: bool
    destination_ready: bool         # the off-site place and passphrase are set up
    folders: list[str]
    missing: list[str]              # chosen folders that aren't on the NAS
    days: int
    status: FilesOffsiteStatus | None
    putting_back: list[FilesOffsitePuttingBack]
    put_back: list[FilesOffsiteRestored]     # how the folders put back lately went, the newest first: status.restored is the first of them
    other_disk: list[str]           # added volumes, and top folders of the main folder, whose copies are only added to: what's in them may be another
                                    # disk's now, as not all of what was copied of them was in them (what follow() takes)


# ---------------------------------------------------------------- clean-up
class CleanupFile(TypedDict):
    id: int
    path: str
    name: str
    kind: str | None
    ext: str | None
    size: int | None
    mtime: ISOTime | None


class CleanupGroup(TypedDict):
    key: str
    label: str
    why: str
    files: int
    bytes: int
    kept: int
    items: list[CleanupFile]


class CleanupPlan(TypedDict):
    """What could go to free space (the Clean-up page)."""
    groups: list[CleanupGroup]
    bytes: int
    trash: FilesBytes
    trash_days: int
    by_options: bool        # always: it goes by the owner's own options for Duplicates. The iPhone app holds back without this


# ---------------------------------------------------------------- what changed
class ChangeCounts(TypedDict):
    added: int
    changed: int
    deleted: int
    moved: int


class ChangeDay(ChangeCounts):
    day: ISODate


class ChangeFolder(ChangeCounts):
    folder: str


class ChangeEvent(TypedDict):
    at: ISOTime
    kind: Literal["added", "changed", "deleted", "moved"]
    path: str
    to_path: str | None
    size: int | None


class Hold(TypedDict):
    """Off-site copies and clean-ups are on hold, and why (changes.py)."""
    at: str
    text: str
    by: str                        # changes | owner | move | main (the main folder came up empty: scanner.main_empty)


class Changes(TypedDict):
    """What changed on the NAS: by day, by folder, and the latest changes."""
    days: list[ChangeDay]
    folders: list[ChangeFolder]
    events: list[ChangeEvent]
    total: int
    alert: str | None              # the mass-change warning, if one fired in this period
    hold: Hold | None


# ---------------------------------------------------------------- doing things by asking
class AskChange(TypedDict):
    id: int
    path: str
    to: str


class AskAction(TypedDict):
    kind: Literal["move", "tag", "category"]
    what: str
    target: str
    folder: str | None             # the folder it's kept to ("Only in ..." on the Ask page); None: the whole NAS
    day: ISODate                   # the day it was asked on: goes back with the yes, so that "last month" is still the same one
    count: int
    too_many: bool
    ids: list[int]
    items: list[AskChange]


class AskPlan(TypedDict):
    """What a request to change files would do, or action null for an ordinary question."""
    action: AskAction | None


class AskApplied(TypedDict):
    done: int
    errors: list[str]              # the first 20 files that couldn't be changed, and why
    failed: int                    # how many couldn't, all of them
    action_id: int | None
    batch: str | None
    message: str


class AskSkipped(TypedDict):
    id: int                        # the move's number in History
    reason: str


class AskUndone(TypedDict):
    """What came of taking a change made by asking back."""
    undone: int                    # files put back as they were
    skipped: list[AskSkipped]      # moved files that couldn't go back (their old place is taken, or they're gone); Undo can be tried again


# ---------------------------------------------------------------- add-ons
class AddonInfo(TypedDict):
    """An add-on you can add from Add-ons, and whether it's here."""
    id: str
    name: str
    summary: str
    description: str
    icon: str
    installed: bool
    running: bool
    problem: str


class Addons(TypedDict):
    addons: list[AddonInfo]
    error: str                       # why the list couldn't be fetched (offline), or ""
    pending: list[str]               # add-ons for data already here that couldn't be added yet


# ---------------------------------------------------------------- 0.20
class PictureState(TypedDict):
    """Searching photos by what's in them (pictures.py). Search by meaning says the same of itself (meaning.py)."""
    on: bool
    ready: bool
    downloading: bool
    percent: int | None
    error: str | None
    left: int | None
    bytes: int


class ChipTest(TypedDict):
    """The graphics chip measured against the processor on 8 photos' worth (pictures.chip_test, as the worker kept
    it), or, while the model the chip uses is still being downloaded, only that it's waited for."""
    use: bool
    cpu_ms: float | None
    chip_ms: float | None
    why: str                            # why it isn't used ("" when it is), or what it's waiting for
    waiting: NotRequired[bool]          # the chip's model is on its way (false: it couldn't be downloaded)
    at: NotRequired[float]              # when it was measured
    same: NotRequired[float | None]     # how close the chip's answers were to the processor's
    sig: NotRequired[str]               # the build it was measured for
    error: NotRequired[bool]            # it couldn't be tried at all: it's tried again at the next start


class ChipState(TypedDict):
    """Photo search on an Intel graphics chip (pictures.chip_state), for the owner."""
    there: bool
    on: bool
    building: bool                      # the worker is being rebuilt with it, or without
    failed: bool
    test: ChipTest | None               # nothing while it's off, or not measured yet


class PictureHit(TypedDict):
    id: int
    name: str
    path: str
    mtime: str | None
    kind: str | None
    ext: str | None
    sensitive: bool | None
    score: float
    live_id: NotRequired[int]       # for a Live Photo: the id of its video half


class PictureHits(TypedDict):
    on: bool
    items: list[PictureHit]


class UploadLink(TypedDict):
    id: int
    folder: str
    title: str
    note: str
    ask_name: bool
    max_bytes: int
    created_at: str
    created_by: str
    expires_at: str
    revoked_at: str | None          # when it was turned off, if that was before it ended by itself
    files: int
    bytes: int
    last_used: str | None
    live: bool
    url: str | None
    stopped: NotRequired[str]       # it hasn't ended, but nobody can use it, and why


class PhoneKey(TypedDict):
    id: int
    name: str
    folder: str
    created_at: str
    last_used: str | None
    files: int


class Phones(TypedDict):
    devices: list[PhoneKey]
    url: str
    folder: str


class AutomationMatch(TypedDict):
    field: Literal["any", "name", "path", "text"]
    match_type: Literal["contains", "regex", "ext"]
    pattern: str
    folder: str
    category: str


class AutomationActions(TypedDict):
    folder: NotRequired[str]
    review: NotRequired[bool]
    category: NotRequired[str]
    add_tags: NotRequired[list[str]]
    remind_before: NotRequired[int]
    remind_after: NotRequired[int]
    note: NotRequired[str]
    notify: NotRequired[bool]


class AutomationRun(TypedDict):
    at: str
    said: str
    id: int
    name: str


class Automation(TypedDict):
    id: int
    name: str
    enabled: bool
    match: AutomationMatch
    actions: AutomationActions
    since: str
    created_at: str
    times: int
    recent: list[AutomationRun]


class Reminder(TypedDict):
    id: int
    text: str
    on_date: ISODate | None
    before_days: int | None
    sent_at: str | None
    due: ISODate | None


class PdfInfo(TypedDict):
    id: int
    name: str
    path: str
    pdf: bool
    pages: list[list[float]]       # each page's [width, height] as it shows; the first 3,000 of a longer PDF
    total: int                     # the pages the file really has
    signed: bool
    form: int                      # fields to fill in
    state: str                     # the file as it was read; /api/pdf/save takes it back as seen: {id: state}


class FormBox(TypedDict):
    page: int
    rect: list[float]              # x, y, width, height as fractions of the page
    on: str                        # a box to tick: the answer it stands for


class FormField(TypedDict):
    name: str
    kind: str                      # text | check | radio | choice | sign
    label: str
    value: str
    options: list[list[str]]       # [value, what it says]
    multiline: bool
    max: int | None
    comb: bool
    required: bool
    readonly: bool
    edit: bool
    boxes: list[FormBox]


class PdfForm(TypedDict):
    id: int
    name: str
    path: str
    sums: bool                     # it adds things up by itself in Adobe
    state: str                     # the file as it was read; /api/pdf/fill takes it back as state
    more: bool                     # it has more fields than are listed (pdf_forms.MAX_FIELDS)
    pages: list[list[float]]
    fields: list[FormField]


class CheckRow(TypedDict):
    """One line of the System check (selfcheck.py)."""
    key: str
    name: str
    icon: str
    state: str | None              # ok | warn | fail | off; null: never run
    said: str
    fix: str
    link: str
    at: str | None
    seconds: float | None


class SelfCheck(TypedDict):
    version: str
    checks: list[CheckRow]


class RestoreStatus(TypedDict):
    state: str                     # running | swapped | done | failed
    message: str
    items: int
    at: NotRequired[str]
    stuck: NotRequired[bool]       # failed only now: the backup is in place, and what was here before it is kept


class MoveFolder(TypedDict):
    folder: str
    files: int
    found: int                     # percent of a sample that's on this NAS


class MoveState(TypedDict):
    online: bool
    backups: list[BackupFile]
    status: RestoreStatus | None
    waiting: bool
    folders: list[MoveFolder]
    found: int
    here: list[str]
    kept: bool                     # what was here before a restore is still there to go back to
    went_back: bool                # somebody has: what's kept is the backup that was restored
    uploaded: bool
    data_root: str


class LibCard(TypedDict):
    """A movie, show, book or audiobook in a list."""
    id: int
    grp: str
    kind: str
    title: str | None
    year: int | None
    author: str | None
    rating: float | None
    added: str | None
    n: int                         # files (episodes, or parts of an audiobook)
    seen: int
    duration: float | None
    cover: int                     # /api/library/cover/<cover>
    sensitive: bool                # the cover is marked sensitive: blurred for an account that blurs those


class LibGoing(TypedDict):
    """Something you're in the middle of."""
    id: int
    kind: str
    grp: str
    title: str
    series: str | None
    season: int | None
    episode: float | None
    author: str | None
    year: int | None
    position: float
    duration: float | None
    place: str
    updated_at: str
    sensitive: bool                # its picture is, as in LibCard


class LibCounts(TypedDict):
    movies: int
    shows: int
    books: int
    audiobooks: int


LibRecent = TypedDict("LibRecent", {"movies": NotRequired[list[LibCard]], "shows": NotRequired[list[LibCard]],
                                    "books": NotRequired[list[LibCard]], "audiobooks": NotRequired[list[LibCard]]})


class Library(TypedDict):
    counts: LibCounts
    found: int                          # movies and shows found outside the Library's folders, waiting in Review
    recent: LibRecent
    waiting: int
    tmdb: bool
    tmdb_said: NotRequired[str]         # for the owner: why themoviedb.org gave nothing at the last try
    going: list[LibGoing]


class LibList(TypedDict):
    items: list[LibCard]
    genres: list[str]


class LibFile(TypedDict):
    id: int
    title: str
    season: int | None
    episode: float | None
    duration: float | None
    overview: str | None
    rating: float | None
    name: str
    path: str
    ext: str | None
    size: int | None
    resolution: str | None
    position: float
    done: bool
    place: str
    updated_at: str | None
    sensitive: bool                # the file is marked sensitive


class LibOne(LibCard):
    genres: list[str]
    overview: str | None
    files: list[LibFile]
    next: int | None


class PlayVideo(TypedDict):
    codec: str | None
    width: int | None
    height: int | None
    deep: bool                     # 10-bit
    profile: str | None


class PlayAudio(TypedDict):
    id: int
    codec: str | None
    channels: int | None
    lang: str
    label: str
    first: bool


class PlaySub(TypedDict):
    id: str
    label: str
    lang: str


class PlayChapter(TypedDict):
    at: float
    label: str


class PlayInfo(TypedDict):
    id: int
    name: str
    ext: str | None
    kind: str
    duration: float | None
    video: PlayVideo | None
    audio: list[PlayAudio]
    subs: list[PlaySub]
    copyable: bool
    most: int                      # the tallest a converted video comes out
    chapters: list[PlayChapter]


class PlaySession(TypedDict):
    session: str
    url: str
    at: float
    how: str                       # copy | convert


class EpubPart(TypedDict):
    label: str
    chapter: int


class EpubBook(TypedDict):
    id: int
    title: str
    chapters: list[str]
    sizes: list[int]
    toc: list[EpubPart]


class ComicBook(TypedDict):
    id: int
    title: str
    pages: int


ROUTES: dict[tuple[str, str], Any] = {
    ("GET", "/api/pictures"): PictureState,
    ("GET", "/api/pictures/chip"): ChipState,
    ("GET", "/api/meaning"): PictureState,
    ("GET", "/api/pictures/search"): PictureHits,
    ("GET", "/api/upload-links"): list[UploadLink],
    ("GET", "/api/phone"): Phones,
    ("GET", "/api/automations"): list[Automation],
    ("GET", "/api/items/{item_id}/reminders"): list[Reminder],
    ("GET", "/api/pdf/{item_id}"): PdfInfo,
    ("GET", "/api/pdf/{item_id}/form"): PdfForm,
    ("GET", "/api/selfcheck"): SelfCheck,
    ("POST", "/api/selfcheck/{key}"): CheckRow,
    ("GET", "/api/move"): MoveState,
    ("GET", "/api/library"): Library,
    ("GET", "/api/library/{tab}/list"): LibList,
    ("GET", "/api/library/{tab}/one"): LibOne,
    ("GET", "/api/library/epub/{item_id}"): EpubBook,
    ("GET", "/api/library/comic/{item_id}"): ComicBook,
    ("GET", "/api/play/{item_id}"): PlayInfo,
    ("POST", "/api/play/{item_id}/start"): PlaySession,
    ("GET", "/api/tasks"): Tasks,
    ("GET", "/api/tasks/now"): TasksNow,
    ("GET", "/api/people"): People,
    ("GET", "/api/people/{pid}"): PersonPage,
    ("GET", "/api/items/{item_id}/faces"): list[FaceInPhoto],
    ("GET", "/api/albums"): list[AlbumCard],
    ("GET", "/api/albums/{aid}"): AlbumPage,
    ("GET", "/api/shared"): SharedPage,
    ("GET", "/api/storage/forecast"): Forecast,
    ("GET", "/api/duplicates/folders"): FolderPairs,
    ("GET", "/api/search"): SearchResult,
    ("GET", "/api/facets"): Facets,
    ("GET", "/api/browse"): BrowseResult,
    ("POST", "/api/fs/upload"): Uploaded,
    ("GET", "/api/trash"): TrashList,
    ("POST", "/api/trash/restore"): PutBack,
    ("POST", "/api/trash/delete"): DeletedForGood,
    ("GET", "/api/saved"): list[SavedSearch],
    ("GET", "/api/items/{item_id}"): Item,
    ("PATCH", "/api/items/{item_id}"): Item,
    ("GET", "/api/photos"): PhotoSearch,
    ("GET", "/api/photos/timeline"): PhotoPage,
    ("GET", "/api/map/points"): MapPoints,
    ("GET", "/api/suggestions/groups"): SuggestionGroups,
    ("GET", "/api/suggestions"): list[QueueRow],
    ("GET", "/api/suggestions/history"): History,
    ("POST", "/api/suggestions/bulk"): BulkResult,
    ("GET", "/api/review/views"): list[ReviewView],
    ("PUT", "/api/review/views"): list[ReviewView],
    ("GET", "/api/moves"): list[Move],
    ("GET", "/api/duplicates"): Duplicates,
    ("GET", "/api/rules"): list[Rule],
    ("GET", "/api/sidebar"): Sidebar,
    ("GET", "/api/stats"): Stats,
    ("GET", "/api/intake"): Intake,
    ("GET", "/api/backups"): Backups,
    ("GET", "/api/drives"): DriveHealth,
    ("GET", "/api/storage"): Storage,
    ("GET", "/api/storage/details"): Text,
    ("GET", "/api/apps"): Apps,
    ("GET", "/api/apps/{name}/logs"): AppLog,
    ("GET", "/api/import"): ImportState,
    ("GET", "/api/photos/nas"): NasPhotos,
    ("GET", "/api/sensitive"): SensitiveStatus,
    ("GET", "/api/suggest"): Suggestions,
    ("GET", "/api/prefs"): Prefs,
    ("PUT", "/api/prefs"): Prefs,
    ("DELETE", "/api/prefs"): Prefs,
    ("GET", "/api/accounts/{uid}/prefs"): Prefs,
    ("GET", "/api/me"): Me,
    ("PUT", "/api/me"): Me,
    ("GET", "/api/me/sessions"): list[SignIn],
    ("GET", "/api/accounts/{uid}/sessions"): list[SignIn],
    ("GET", "/api/accounts"): list[Account],
    ("POST", "/api/accounts"): Account,
    ("PUT", "/api/accounts/{uid}"): Account,
    ("PUT", "/api/accounts/{uid}/prefs"): Prefs,
    ("GET", "/api/drives/{key}"): DriveDetail,
    ("POST", "/api/setup/test"): TestResult,
    ("POST", "/api/notify/test"): TestResult,
    ("GET", "/api/analytics"): Analytics,
    ("GET", "/api/analytics/recycle"): RecyclePage,
    ("GET", "/api/recycle/list"): BinListing,
    ("GET", "/api/music/playlists"): list[Playlist],
    ("GET", "/api/music/playlists/{pid}"): PlaylistDetail,
    ("GET", "/api/music/albums"): Albums,
    ("GET", "/api/music/recent"): list[Album],
    ("GET", "/api/music/artists"): list[Artist],
    ("GET", "/api/music/tracks"): list[Item],
    ("GET", "/api/music/continue"): list[Item],
    ("GET", "/api/deadlines"): list[Due],
    ("GET", "/api/integrity"): Integrity,
    ("GET", "/api/items/{item_id}/versions"): list[FileVersion],
    ("GET", "/api/versions"): VersionsSummary,
    ("GET", "/api/addons"): Addons,
    ("GET", "/api/offsite/files"): FilesOffsite,
    ("GET", "/api/cleanup"): CleanupPlan,
    ("GET", "/api/changes"): Changes,
    ("POST", "/api/ask/plan"): AskPlan,
    ("POST", "/api/ask/apply"): AskApplied,
    ("POST", "/api/ask/actions/{aid}/undo"): AskUndone,
    ("POST", "/api/addons/{xid}"): Addons,
    ("DELETE", "/api/addons/{xid}"): Addons,
}
