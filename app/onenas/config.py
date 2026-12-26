"""All settings come from environment variables (see .env.example)."""
import copy
import os
import re
from typing import Any

from . import doctypes


def env(key, default=None):
    v = os.environ.get(key)
    return v if v not in (None, "") else default


def _list(key, default):
    return [p.strip() for p in env(key, default).split(",") if p.strip()]


DATABASE_URL = env("DATABASE_URL", "postgresql://onenas:onenas@db:5432/onenas")

# Where the NAS share is mounted inside the containers
DATA_ROOT = env("DATA_ROOT", "/data")

# File/folder names to skip during scans (shell-style patterns)
EXCLUDE_FOLDERS: list[str] = []
EXCLUDE = _list(
    "EXCLUDE_PATTERNS",
    "@eaDir,#recycle,.Trash*,.DS_Store,._*,.git,node_modules,__pycache__,.cache,docker",
)

TIKA_URL = env("TIKA_URL", "http://tika:9998")
# Files extracted at the same time (Tika + disk). 4 suits most NAS CPUs.
EXTRACT_WORKERS = max(1, int(env("EXTRACT_WORKERS", "4")))
READER_RESTS = env("READER_RESTS", "true").lower() != "false"     # stop the document reader while there's nothing to read (reader.py)
MAX_EXTRACT_MB = int(env("MAX_EXTRACT_MB", "200"))
OCR_IMAGES = env("OCR_IMAGES", "false").lower() == "true"
MAX_TEXT_CHARS = int(env("MAX_TEXT_CHARS", "200000"))

# Leave programs' own files (a Mac's Library in a backup, app data) out of the index: appfiles.py
APP_FILES = env("APP_FILES", "skip").lower() != "index"
APP_FILES_KEEP: list[str] = []

# Ollama on this NAS or another computer (reach it over your LAN or a VPN like Tailscale)
OLLAMA_URL = env("OLLAMA_URL", "").rstrip("/")             # empty = no AI (everything else still works)
OLLAMA_MODEL = env("OLLAMA_MODEL", "gemma4:26b")
OLLAMA_THINK = env("OLLAMA_THINK", "false").lower() == "true"
FILING_MODEL = env("FILING_MODEL", "")          # empty = OLLAMA_MODEL. A smaller one reads and files faster; Ask keeps the big one
AI_PARALLEL = max(1, min(4, int(env("AI_PARALLEL", "1"))))      # files the AI is given at once (its computer has to allow as many)
# How long Ollama keeps models loaded between files
OLLAMA_KEEP_ALIVE = env("OLLAMA_KEEP_ALIVE", "30m")
EMBED_MODEL = env("EMBED_MODEL", "nomic-embed-text")
EMBED_DIM = int(env("EMBED_DIM", "768"))
AI_CONTEXT_CHARS = int(env("AI_CONTEXT_CHARS", "6000"))

CATEGORIES = _list(
    "CATEGORIES",
    "Work,Home,Taxes & Finance,Insurance,Medical,Vehicles,Legal & Contracts,Receipts,"
    "Manuals,School,Projects & Code,Software & Installers,Personal,Media,Archives,Other",
)

# Suggestions below this confidence are not shown in the review queue
SUGGEST_MIN_CONFIDENCE = float(env("SUGGEST_MIN_CONFIDENCE", "0.7"))

SCAN_INTERVAL_MIN = int(env("SCAN_INTERVAL_MIN", "60"))


IMMICH_URL = (env("IMMICH_URL") or "").rstrip("/")
IMMICH_API_KEY = env("IMMICH_API_KEY")
IMMICH_PUBLIC_URL = (env("IMMICH_PUBLIC_URL") or IMMICH_URL).rstrip("/")

# Extensions handled by Immich / not worth sending to the LLM
# Camera RAW formats, by brand (see raw.py). Always treated as photos, never sent to the AI.
RAW_EXT = {
    ".arw", ".srf", ".sr2",            # Sony
    ".cr3", ".cr2", ".crw",            # Canon
    ".nef", ".nrw",                    # Nikon
    ".raf",                            # Fujifilm
    ".orf", ".ori",                    # OM System / Olympus
    ".rw2", ".raw",                    # Panasonic (and some Leica)
    ".pef", ".ptx",                    # Pentax
    ".rwl", ".dng",                    # Leica; DNG (Adobe, phones, drones, Ricoh, Leica)
    ".srw",                            # Samsung
    ".3fr", ".fff",                    # Hasselblad
    ".iiq", ".mos", ".mef",            # Phase One, Leaf, Mamiya
    ".x3f",                            # Sigma
    ".dcr", ".kdc", ".dcs",            # Kodak
    ".mrw", ".erf", ".gpr",            # Minolta, Epson, GoPro
}
# Pictures Pillow reads (with pillow-heif for HEIC and pillow-jxl-plugin for JPEG XL): thumbnails,
# the photo checks and similar photos all use this list
PIL_IMAGE_EXT = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".apng", ".heic", ".heif", ".hif", ".heics", ".avif", ".avifs", ".jxl",
                 ".gif", ".webp", ".tif", ".tiff", ".bmp", ".dib", ".ico", ".tga", ".qoi", ".jp2", ".j2k"}
IMAGE_EXT = PIL_IMAGE_EXT | RAW_EXT
MEDIA_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".wmv", ".webm", ".mts", ".m2ts", ".3gp", ".aiff",
             ".mp3", ".m4a", ".flac", ".wav", ".aac", ".ogg", ".opus", ".wma"}
# App libraries: folders an app owns and keeps in step with its own database (a Lightroom catalog's
# previews, an Apple Photos library, a git repo). Moving one file inside breaks the app, so OneNAS
# doesn't index inside them, and never suggests moving the catalog files that sit beside them.
LIBRARY_DIR_SUFFIXES = (".lrdata", ".lrcat-data", ".lrlibrary", ".photoslibrary", ".photolibrary", ".aplibrary",
                        ".migratedphotolibrary", ".fcpbundle", ".imovielibrary", ".tvlibrary", ".musiclibrary",
                        ".logicx", ".band", ".dvdmedia", ".app", ".bundle", ".framework", ".sparsebundle",
                        ".backupbundle", ".backupdb", ".cocatalog", ".cosessiondb", ".darktable", ".photoslibrary-wal")
LIBRARY_DIR_NAMES = {".git", ".svn", ".hg", "node_modules", ".venv", "venv", "__pycache__", "@eaDir", "#recycle",
                     "#snapshot", ".@__thumb", ".AppleDouble", ".Spotlight-V100", ".fseventsd", ".Trashes",
                     ".TemporaryItems", "Backups.backupdb", "Lightroom Catalog Previews.lrdata", "Capture One Catalog"}
LIBRARY_FILE_EXT = {".lrcat", ".lrcat-wal", ".lrcat-shm", ".lrcat-journal", ".lrcat.lock", ".cocatalogdb",
                    ".photoslibrary", ".dtbase2", ".aplib"}
_LIB_RE = None


def library_dir(name):
    """Whether a folder name is an app library that OneNAS leaves alone."""
    low = name.lower()
    return name in LIBRARY_DIR_NAMES or low.endswith(LIBRARY_DIR_SUFFIXES)


def in_library(rel):
    """Whether a path (relative to DATA_ROOT) is an app library's catalog file, or sits inside a library."""
    parts = rel.replace("\\", "/").split("/")
    if any(library_dir(p) for p in parts[:-1]):
        return True
    low = parts[-1].lower()
    return any(low.endswith(e) for e in LIBRARY_FILE_EXT)


def library_sql_regex():
    """The same folders as a Postgres regex on a relative path, to clear what was indexed before."""
    import re
    names = "|".join(re.escape(n) for n in sorted(LIBRARY_DIR_NAMES))
    sufs = "|".join(re.escape(s) for s in LIBRARY_DIR_SUFFIXES)
    return f"(^|/)(({names})|[^/]*({sufs}))/"


BINARY_SKIP_EXT = {".iso", ".img", ".dmg", ".vmdk", ".qcow2", ".vdi", ".bin", ".dat",
                   ".db", ".sqlite", ".sqlite3", ".pyc", ".o", ".so", ".dll", ".exe"}

# A sentence about you and your files; it helps the AI file things the way you think
ABOUT = env("ABOUT", "")

# Vision OCR: "scans" reads scanned PDFs and document photos (outside photo folders)
# with the vision model when normal OCR finds little text; "off" disables it.
VISION_MODE = env("VISION_MODE", "scans")
VISION_MODEL = env("VISION_MODEL", "")          # empty = use OLLAMA_MODEL (Gemma 4 can read images)
PHOTO_FOLDERS = _list("PHOTO_FOLDERS", "Photos,Immich,DCIM,Pictures,Camera Roll,iCloud Photos")
DOC_TYPES = doctypes.DOC_TYPES


# Updates from GitHub (Settings > Updates). The source is set here in .env only, never from the
# web page: whoever can change it could make the updater install their own code.
UPDATE_REPO = env("UPDATE_REPO", "willy9e/onenas")
UPDATE_BRANCH = env("UPDATE_BRANCH", "main")
GITHUB_TOKEN = env("GITHUB_TOKEN", "")
UPDATE_CHECK = env("UPDATE_CHECK", "daily").lower()   # daily, weekly, monthly or off (true/false from before 0.3.1)
GITHUB_API = env("GITHUB_API", "https://api.github.com").rstrip("/")

# ---- inbox, email import, searchable PDFs (all handled by the intake container)
INBOX_FOLDER = env("INBOX_FOLDER", "Inbox")      # relative to the NAS folder; "" turns the inbox off
AUTO_FILE = env("AUTO_FILE", "false").lower() == "true"
AUTO_FILE_MIN = float(env("AUTO_FILE_MIN", "0.9"))
OCR_INBOX = env("OCR_INBOX", "true").lower() == "true"    # make scans in the inbox searchable PDFs
OCR_LANG = env("OCR_LANG", "eng")
# Sending email (password reset codes and notices). Blank user/password fall back to the
# email-import account above, so one Gmail app password can do both.
TRASH_DAYS = int(env("TRASH_DAYS", "30") or 30)   # empty the Trash of things older than this; 0 = never
WEEKLY_EMAIL = env("WEEKLY_EMAIL", "false").lower() == "true"
WEEKLY_EMAIL_TO = env("WEEKLY_EMAIL_TO", "")       # blank: the recovery address
SMTP_HOST = env("SMTP_HOST", "")
SMTP_PORT = int(env("SMTP_PORT", "587") or 587)
SMTP_USER = env("SMTP_USER", "")
SMTP_PASSWORD = env("SMTP_PASSWORD", "")
SMTP_FROM = env("SMTP_FROM", "")
MAIL_ENABLED = env("MAIL_ENABLED", "false").lower() == "true"
MAIL_HOST = env("MAIL_HOST", "")
MAIL_PORT = int(env("MAIL_PORT", "993"))
MAIL_USER = env("MAIL_USER", "")
MAIL_PASSWORD = env("MAIL_PASSWORD", "")
MAIL_FOLDER = env("MAIL_FOLDER", "INBOX")
MAIL_ONLY_UNREAD = env("MAIL_ONLY_UNREAD", "true").lower() == "true"
MAIL_FROM = _list("MAIL_FROM", "")                # only import from senders containing one of these
MAIL_AFTER = env("MAIL_AFTER", "read")            # read | move | none
MAIL_MOVE_TO = env("MAIL_MOVE_TO", "OneNAS")
MAIL_INTERVAL_MIN = int(env("MAIL_INTERVAL_MIN", "10"))

# ---- photos & videos as separate tabs ("separate") or one ("together")
MEDIA_TABS = env("MEDIA_TABS", "separate")
# Music: a Music page, and filing suggestions for audio files from their tags
MUSIC_MENU = env("MUSIC_MENU", "true").lower() == "true"
MUSIC_ORGANIZE = env("MUSIC_ORGANIZE", "true").lower() == "true"
MUSIC_FOLDER = env("MUSIC_FOLDER", "Music")
# Look for movies and shows outside the Library's folders, and suggest in Review where they go (films.py)
MOVIES_ORGANIZE = env("MOVIES_ORGANIZE", "true").lower() == "true"

# Off-site backup (Settings → Backups): where each nightly backup is also copied, encrypted
OFFSITE_KIND = env("OFFSITE_KIND", "")            # "" (off) | s3 | sftp
OFFSITE_ENDPOINT = env("OFFSITE_ENDPOINT", "")    # s3: e.g. s3.us-west-004.backblazeb2.com
OFFSITE_REGION = env("OFFSITE_REGION", "")
OFFSITE_BUCKET = env("OFFSITE_BUCKET", "")
OFFSITE_PATH = env("OFFSITE_PATH", "onenas")      # folder inside the bucket, or on the SFTP server
OFFSITE_KEY_ID = env("OFFSITE_KEY_ID", "")
OFFSITE_HOST = env("OFFSITE_HOST", "")
OFFSITE_PORT = int(env("OFFSITE_PORT", "22") or 22)
OFFSITE_USER = env("OFFSITE_USER", "")
OFFSITE_SECRET = env("OFFSITE_SECRET", "")        # s3 secret key, or the SFTP password
OFFSITE_PASSPHRASE = env("OFFSITE_PASSPHRASE", "")
OFFSITE_KEEP = int(env("OFFSITE_KEEP", "14") or 14)
# Your files off-site too (same place and passphrase as above): which folders, and how many days of
# earlier versions and deleted files to keep there
FILES_OFFSITE = _list("FILES_OFFSITE", "")
FILES_OFFSITE_DAYS = int(env("FILES_OFFSITE_DAYS", "30") or 30)

# Tidy names: suggest "2026-03 Duke Energy bill.pdf" for scans and downloads with names like scan0001.pdf
TIDY_NAMES = env("TIDY_NAMES", "true").lower() != "false"
# Read the words in photos (receipts, whiteboards, signs) so search finds them
PHOTO_TEXT = env("PHOTO_TEXT", "true").lower() != "false"
# Check photos and videos for nudity with the vision model (sensitive.py), so accounts can blur or hide them
SENSITIVE_CHECK = env("SENSITIVE_CHECK", "true").lower() != "false"
# Find the faces in photos and group them by person (faces.py; runs on the NAS, no Immich needed)
FACES = env("FACES", "true").lower() != "false"
# More places for the same alerts, besides NOTIFY_PROVIDER (notify.py): an ntfy topic URL
# (https://ntfy.sh/<topic> or your own server) with its access token if it has one, a Pushover
# application token and user key, and an email address (sent with the email account in Settings → Accounts → Password reset by email)
NOTIFY_EMAIL = env("NOTIFY_EMAIL", "")
NTFY_URL = env("NTFY_URL", "")
NTFY_TOKEN = env("NTFY_TOKEN", "")
PUSHOVER_TOKEN = env("PUSHOVER_TOKEN", "")
PUSHOVER_USER = env("PUSHOVER_USER", "")
# Each account's private folder lives here (Users/<name>); other accounts can't see it
HOMES_FOLDER = (env("HOMES_FOLDER", "Users") or "Users").strip().strip("/")
# Warn when this many files change or vanish within an hour (ransomware, a bad sync); 0 turns it off
MASS_CHANGE = int(env("MASS_CHANGE", "200") or 200)
# ...and stop the off-site copy and clean-ups until you say the changes were yours (changes.py)
HOLD_ON_CHANGE = env("HOLD_ON_CHANGE", "true").lower() != "false"
# Search files by what they mean (meaning.py). Works once its model is downloaded (Settings → Smart features)
MEANING_SEARCH = env("MEANING_SEARCH", "true").lower() == "true"
# Tag photos with what's in them (photo_tags.py), once photo search has its model
PHOTO_TAGS = env("PHOTO_TAGS", "true").lower() == "true"
# Search photos by what's in them (pictures.py). Turned on from Photos, which downloads its model.
PICTURE_SEARCH = env("PICTURE_SEARCH", "false").lower() == "true"
# The Library: movies, TV, books and audiobooks (library.py). Blank folders: found by their names.
LIBRARY_MENU = env("LIBRARY_MENU", "true").lower() == "true"
MOVIE_FOLDERS: list[str] = []
TV_FOLDERS: list[str] = []
BOOK_FOLDERS: list[str] = []
AUDIOBOOK_FOLDERS: list[str] = []
VIDEO_HW = env("VIDEO_HW", "true").lower() != "false"      # convert video on the graphics chip, if there is one
TMDB_KEY = env("TMDB_KEY", "")         # optional, free: posters and descriptions from themoviedb.org
RECORDINGS_FOLDER = env("RECORDINGS_FOLDER", "Audio/Recordings")

# ---- analytics
VOLUME_SCAN = env("VOLUME_SCAN", "true").lower() == "true"       # measure the whole volume once a day
BACKUP_WARN_DAYS = int(env("BACKUP_WARN_DAYS", "3"))             # a backup older than this is "overdue"

# ---- connections
ONENAS_URL = env("ONENAS_URL", env("HUB_URL", "")).rstrip("/")            # the address you open OneNAS at (for links in alerts)
# Notifications: off | ntfy | pushover | telegram | webhook
NOTIFY_PROVIDER = env("NOTIFY_PROVIDER", "off")
NOTIFY_URL = env("NOTIFY_URL", "")                  # ntfy topic URL (https://ntfy.sh/your-topic) or a webhook URL
NOTIFY_TOKEN = env("NOTIFY_TOKEN", "")              # ntfy access token / Pushover app token / Telegram bot token
NOTIFY_USER = env("NOTIFY_USER", "")                # Pushover user key / Telegram chat id
NOTIFY_EVENTS = _list("NOTIFY_EVENTS", "due,backup,disk,review,update,signin")
INTEGRITY_DAYS = int(env("INTEGRITY_DAYS", "30") or 30)       # re-check each file's contents this often; 0 = never
VERSIONS = env("VERSIONS", "true").lower() not in ("0", "false", "no", "off")   # keep earlier versions of documents
VERSIONS_KEEP = int(env("VERSIONS_KEEP", "10") or 10)          # versions kept per file
VERSIONS_MAX_MB = int(env("VERSIONS_MAX_MB", "25") or 25)      # bigger documents aren't versioned
NOTIFY_DIGEST_HOUR = int(env("NOTIFY_DIGEST_HOUR", "8"))
NOTIFY_DUE_DAYS = int(env("NOTIFY_DUE_DAYS", "7"))
# Speech to text: any OpenAI-compatible server (speaches, whisper.cpp server, LocalAI, OpenAI)
TRANSCRIBE_URL = env("TRANSCRIBE_URL", "").rstrip("/")   # base URL ending in /v1
TRANSCRIBE_MODEL = env("TRANSCRIBE_MODEL", "whisper-1")
TRANSCRIBE_KEY = env("TRANSCRIBE_KEY", "")
TRANSCRIBE_SCOPE = env("TRANSCRIBE_SCOPE", "audio")      # off | audio | audio+video
TRANSCRIBE_MAX_MIN = int(env("TRANSCRIBE_MAX_MIN", "120"))
# AI descriptions of Immich photos (uses the vision model)
PHOTO_CAPTIONS = env("PHOTO_CAPTIONS", "false").lower() == "true"
# Cloud drives (Google Drive, Dropbox, OneDrive) copied onto the NAS with rclone
CLOUD_INTERVAL_HOURS = int(env("CLOUD_INTERVAL_HOURS", "6"))


def vision_model():
    return VISION_MODEL or OLLAMA_MODEL


def filing_model():
    return FILING_MODEL or OLLAMA_MODEL


# ---------------------------------------------------------------------------
# Settings saved from the web UI (setup wizard / Settings page) override .env.
# Values live in the `settings` table; both containers refresh them every few seconds.
def _as_list(v):
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [p.strip() for p in str(v or "").split(",") if p.strip()]


def _bool(v):
    return v in (True, 1, "1", "true", "on", "yes")


UPDATE_EVERY = {"daily": 86400, "weekly": 7 * 86400, "monthly": 30 * 86400}


def _update_freq(v):
    """How often to look for updates. Settings from before 0.3.1 were yes/no (yes = every 6 hours)."""
    v = str(v).strip().lower() if v is not None else ""
    if v in UPDATE_EVERY or v == "off":
        return v
    return "off" if v in ("false", "0", "no", "never") else "daily"


HOME_NAMES = (".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".fritz.box")


def _whole(v):
    """An address typed without http://, as people do ("192.168.1.20:11434", "nas-ai"), gets it: nothing can be asked at
    one that has none. A name out on the internet (api.openai.com/v1, say) gets https://, so that a key for it isn't open
    to read on its way there."""
    v = str(v or "").strip()
    if not v or "://" in v or v.lower().startswith(("http:", "https:", "/")):         # a slip like http:/nas isn't guessed at
        return v
    host = v.split("/")[0].lower()
    far = re.search(r"(\.[a-z][a-z0-9-]+|:443)$", host) and not host.endswith(HOME_NAMES)      # not a number, a name at home, or a port of its own
    return ("https://" if far else "http://") + v


def _url(v):
    """The address of another computer, to put a path behind."""
    return _whole(v).rstrip("/")


UPDATE_CHECK = _update_freq(UPDATE_CHECK)
OLLAMA_URL, IMMICH_URL, IMMICH_PUBLIC_URL, ONENAS_URL, TRANSCRIBE_URL = map(_url, (OLLAMA_URL, IMMICH_URL, IMMICH_PUBLIC_URL, ONENAS_URL, TRANSCRIBE_URL))
NOTIFY_URL, NTFY_URL = _whole(NOTIFY_URL), _whole(NTFY_URL)          # a slash at the end of one of these may belong to it

def _bad():
    raise ValueError("not allowed")


def _email(v):
    v = str(v or "").strip()[:200]
    if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        return _bad()
    return v


def _ntfy(v):
    """An ntfy topic address: https://ntfy.sh/<topic> or one on your own server (http only on a LAN name)."""
    v = _whole(v)
    if not v:
        return ""
    from urllib.parse import urlsplit
    u = urlsplit(v)
    if u.scheme not in ("https", "http") or not u.netloc or not u.path.strip("/") or len(v) > 300:
        return _bad()
    return v


def _host(v):
    v = str(v or "").strip()
    v = re.sub(r"^https?://", "", v).rstrip("/")
    if v and not re.fullmatch(r"[A-Za-z0-9.-]{1,253}(:\d{1,5})?", v):
        raise ValueError("not a host name")
    return v


def _folders(v):
    """Folders (relative to the main folder) to leave out of the index."""
    out = []
    for p in _as_list(v):
        p = os.path.normpath(p.replace("\\", "/").strip().strip("/")).replace(os.sep, "/")
        if p and p != "." and not p.startswith("..") and p not in out:
            out.append(p)
    return out[:200]


def _plain(v, n):
    v = str(v or "").strip()
    if v and not re.fullmatch(r"[A-Za-z0-9._-]{1,%d}" % n, v):
        raise ValueError("letters, numbers, dots, dashes")
    return v


SETTINGS = {
    # key: (module attribute, converter, secret?)
    "about": ("ABOUT", lambda v: str(v or "")[:600], False),
    "ollama_url": ("OLLAMA_URL", _url, False),
    # the first two with nothing in them: the usual one, as the AI page has it. Without a name nothing can be asked
    "ollama_model": ("OLLAMA_MODEL", lambda v: str(v or "").strip() or "gemma4:26b", False),
    "embed_model": ("EMBED_MODEL", lambda v: str(v or "").strip() or "nomic-embed-text", False),
    "vision_model": ("VISION_MODEL", lambda v: str(v or "").strip(), False),
    "filing_model": ("FILING_MODEL", lambda v: str(v or "").strip(), False),
    "ai_parallel": ("AI_PARALLEL", lambda v: max(1, min(4, int(v or 1))), False),
    "vision_mode": ("VISION_MODE", lambda v: v if v in ("off", "scans") else "scans", False),
    "photo_folders": ("PHOTO_FOLDERS", _as_list, False),
    "immich_url": ("IMMICH_URL", _url, False),
    "immich_public_url": ("IMMICH_PUBLIC_URL", _url, False),
    "immich_api_key": ("IMMICH_API_KEY", str, True),
    "categories": ("CATEGORIES", _as_list, False),
    "suggest_min_confidence": ("SUGGEST_MIN_CONFIDENCE", lambda v: min(1.0, max(0.0, float(v))), False),
    "exclude_patterns": ("EXCLUDE", _as_list, False),
    "exclude_folders": ("EXCLUDE_FOLDERS", _folders, False),
    "app_files": ("APP_FILES", _bool, False),
    "app_files_keep": ("APP_FILES_KEEP", _folders, False),
    "scan_interval_min": ("SCAN_INTERVAL_MIN", lambda v: max(5, int(v)), False),
    "extract_workers": ("EXTRACT_WORKERS", lambda v: max(1, min(16, int(v))), False),
    "reader_rests": ("READER_RESTS", _bool, False),
    "github_token": ("GITHUB_TOKEN", str, True),
    "update_check": ("UPDATE_CHECK", _update_freq, False),
    "inbox_folder": ("INBOX_FOLDER", lambda v: str(v or "").replace("\\", "/").strip().strip("/"), False),
    "auto_file": ("AUTO_FILE", _bool, False),
    "auto_file_min": ("AUTO_FILE_MIN", lambda v: min(1.0, max(0.5, float(v))), False),
    "ocr_inbox": ("OCR_INBOX", _bool, False),
    "ocr_lang": ("OCR_LANG", lambda v: "+".join(p for p in str(v or "eng").replace(",", "+").split("+") if p.strip().isalpha()) or "eng", False),
    "trash_days": ("TRASH_DAYS", lambda v: min(3650, max(0, int(v if v not in (None, "") else 30))), False),
    "weekly_email": ("WEEKLY_EMAIL", _bool, False),
    "weekly_email_to": ("WEEKLY_EMAIL_TO", lambda v: str(v or "").strip()[:200], False),
    "smtp_host": ("SMTP_HOST", lambda v: _host(v), False),
    "smtp_port": ("SMTP_PORT", lambda v: min(65535, max(1, int(v or 587))), False),
    "smtp_user": ("SMTP_USER", lambda v: str(v or "").strip()[:200], False),
    "smtp_password": ("SMTP_PASSWORD", str, True),
    "smtp_from": ("SMTP_FROM", lambda v: str(v or "").strip()[:200], False),
    "mail_enabled": ("MAIL_ENABLED", _bool, False),
    "mail_host": ("MAIL_HOST", lambda v: str(v or "").strip(), False),
    "mail_port": ("MAIL_PORT", lambda v: int(v or 993), False),
    "mail_user": ("MAIL_USER", lambda v: str(v or "").strip(), False),
    "mail_password": ("MAIL_PASSWORD", str, True),
    "mail_folder": ("MAIL_FOLDER", lambda v: str(v or "INBOX").strip() or "INBOX", False),
    "mail_only_unread": ("MAIL_ONLY_UNREAD", _bool, False),
    "mail_from": ("MAIL_FROM", _as_list, False),
    "mail_after": ("MAIL_AFTER", lambda v: v if v in ("read", "move", "none") else "read", False),
    "mail_move_to": ("MAIL_MOVE_TO", lambda v: str(v or "OneNAS").strip() or "OneNAS", False),
    "music_menu": ("MUSIC_MENU", _bool, False),
    "music_organize": ("MUSIC_ORGANIZE", _bool, False),
    "movies_organize": ("MOVIES_ORGANIZE", _bool, False),
    "offsite_kind": ("OFFSITE_KIND", lambda v: v if v in ("", "s3", "sftp") else _bad(), False),
    "offsite_endpoint": ("OFFSITE_ENDPOINT", lambda v: _host(v), False),
    "offsite_region": ("OFFSITE_REGION", lambda v: str(v or "").strip()[:40], False),
    "offsite_bucket": ("OFFSITE_BUCKET", lambda v: _plain(v, 63), False),
    "offsite_path": ("OFFSITE_PATH", lambda v: str(v or "").strip().strip("/")[:200], False),
    "offsite_key_id": ("OFFSITE_KEY_ID", lambda v: str(v or "").strip()[:200], False),
    "offsite_host": ("OFFSITE_HOST", lambda v: _host(v), False),
    "offsite_port": ("OFFSITE_PORT", lambda v: min(65535, max(1, int(v or 22))), False),
    "offsite_user": ("OFFSITE_USER", lambda v: _plain(v, 64), False),
    "offsite_secret": ("OFFSITE_SECRET", str, True),
    "offsite_passphrase": ("OFFSITE_PASSPHRASE", str, True),
    "offsite_keep": ("OFFSITE_KEEP", lambda v: min(365, max(1, int(v or 14))), False),
    "files_offsite": ("FILES_OFFSITE", lambda v: [p for p in (x.strip().strip("/") for x in _as_list(v)) if p and ".." not in p.split("/")][:50], False),
    "files_offsite_days": ("FILES_OFFSITE_DAYS", lambda v: min(3650, max(1, int(v or 30))), False),
    "tidy_names": ("TIDY_NAMES", _bool, False),
    "photo_text": ("PHOTO_TEXT", _bool, False),
    "sensitive_check": ("SENSITIVE_CHECK", _bool, False),
    "faces": ("FACES", _bool, False),
    "notify_email": ("NOTIFY_EMAIL", lambda v: _email(v), False),
    "ntfy_url": ("NTFY_URL", lambda v: _ntfy(v), False),
    "ntfy_token": ("NTFY_TOKEN", lambda v: str(v or "").strip()[:200], True),
    "pushover_token": ("PUSHOVER_TOKEN", lambda v: _plain(v, 64), True),
    "pushover_user": ("PUSHOVER_USER", lambda v: _plain(v, 64), True),
    "homes_folder": ("HOMES_FOLDER", lambda v: (str(v or "Users").strip().strip("/") or "Users")[:1000] if ".." not in str(v).split("/") else _bad(), False),
    "hold_on_change": ("HOLD_ON_CHANGE", _bool, False),
    "picture_search": ("PICTURE_SEARCH", _bool, False),
    "meaning_search": ("MEANING_SEARCH", _bool, False),
    "photo_tags": ("PHOTO_TAGS", _bool, False),
    "library_menu": ("LIBRARY_MENU", _bool, False),
    "movie_folders": ("MOVIE_FOLDERS", _folders, False),
    "tv_folders": ("TV_FOLDERS", _folders, False),
    "book_folders": ("BOOK_FOLDERS", _folders, False),
    "audiobook_folders": ("AUDIOBOOK_FOLDERS", _folders, False),
    "video_hw": ("VIDEO_HW", _bool, False),
    "tmdb_key": ("TMDB_KEY", lambda v: _plain(v, 400), True),
    "mass_change": ("MASS_CHANGE", lambda v: min(100000, max(0, int(v if v not in (None, "") else 200))), False),
    "music_folder": ("MUSIC_FOLDER", lambda v: (str(v or "").strip().strip("/") or "Music")[:200], False),
    "recordings_folder": ("RECORDINGS_FOLDER", lambda v: (str(v or "").strip().strip("/") or "Audio/Recordings")[:200], False),
    "media_tabs": ("MEDIA_TABS", lambda v: v if v in ("separate", "together") else "separate", False),
    "volume_scan": ("VOLUME_SCAN", _bool, False),
    "backup_warn_days": ("BACKUP_WARN_DAYS", lambda v: max(1, min(90, int(v))), False),
    "onenas_url": ("ONENAS_URL", _url, False),
    "notify_provider": ("NOTIFY_PROVIDER", lambda v: v if v in ("off", "ntfy", "pushover", "telegram", "webhook") else "off", False),
    "notify_url": ("NOTIFY_URL", _whole, False),
    "notify_token": ("NOTIFY_TOKEN", str, True),
    "notify_user": ("NOTIFY_USER", lambda v: str(v or "").strip(), False),
    "notify_events": ("NOTIFY_EVENTS", _as_list, False),
    "notify_digest_hour": ("NOTIFY_DIGEST_HOUR", lambda v: max(0, min(23, int(v))), False),
    "notify_due_days": ("NOTIFY_DUE_DAYS", lambda v: max(1, min(90, int(v))), False),
    "transcribe_url": ("TRANSCRIBE_URL", _url, False),
    "transcribe_model": ("TRANSCRIBE_MODEL", lambda v: str(v or "whisper-1").strip() or "whisper-1", False),
    "transcribe_key": ("TRANSCRIBE_KEY", str, True),
    "transcribe_scope": ("TRANSCRIBE_SCOPE", lambda v: v if v in ("off", "audio", "audio+video") else "audio", False),
    "transcribe_max_min": ("TRANSCRIBE_MAX_MIN", lambda v: max(1, min(600, int(v))), False),
    "photo_captions": ("PHOTO_CAPTIONS", _bool, False),
    "cloud_interval_hours": ("CLOUD_INTERVAL_HOURS", lambda v: max(1, min(168, int(v))), False),
    "mail_interval_min": ("MAIL_INTERVAL_MIN", lambda v: max(2, int(v)), False),
    "integrity_days": ("INTEGRITY_DAYS", lambda v: max(0, min(365, int(v if v not in (None, "") else 30))), False),
    "versions": ("VERSIONS", _bool, False),
    "versions_keep": ("VERSIONS_KEEP", lambda v: max(1, min(100, int(v or 10))), False),
    "versions_max_mb": ("VERSIONS_MAX_MB", lambda v: max(1, min(500, int(v or 25))), False),
}
AUTH: dict[str, Any] = {"hash": None, "secret": None, "totp": None, "recovery": []}
SETUP_DONE = False
_refreshed = 0.0
IN_AUTH = {"password_hash": "hash", "secret_key": "secret", "totp_secret": "totp", "totp_recovery": "recovery"}
# What everything is when OneNAS starts, from .env or the usual, and what was last read from the table for each key:
# a setting whose row is gone goes back to its start (_gone)
_START: dict[str, Any] = copy.deepcopy({**{attr: globals()[attr] for attr, _, _ in SETTINGS.values()}, **AUTH, "SETUP_DONE": SETUP_DONE})
_read: dict[str, Any] = {}


def current(key):
    attr, _, _ = SETTINGS[key]
    return globals()[attr]


def _name(key):
    """Where a key of the settings table is kept here: (AUTH or this module's names, its name in there)."""
    if key in IN_AUTH:
        return AUTH, IN_AUTH[key]
    return globals(), "SETUP_DONE" if key == "setup_done" else SETTINGS[key][0]


def apply(rows):
    """rows: iterable of (key, value) from the settings table."""
    global SETUP_DONE
    for key, value in rows:
        if key in SETTINGS:
            attr, conv, _ = SETTINGS[key]
            try:
                globals()[attr] = conv(value)
            except (TypeError, ValueError):
                continue
        elif key == "password_hash":
            AUTH["hash"] = value or None
        elif key == "secret_key":
            AUTH["secret"] = value
        elif key == "totp_secret":
            AUTH["totp"] = value or None
        elif key == "totp_recovery":
            AUTH["recovery"] = list(value or [])
        elif key == "setup_done":
            SETUP_DONE = bool(value)
        else:
            continue
        where, name = _name(key)
        _read[key] = where[name]


def _gone(keys):
    """Settings that were read from the table and aren't in it any more are put back to what they are at a start, the
    password and the setup state too. A backup from before they were made has been restored, say: a place for alerts
    or an inbox that was set up on this NAS went on being used, and shown in Settings, until OneNAS was next started.
    One that has been changed here since it was read (by a test, or a tool) is left as it is."""
    for key in keys:
        (where, name), was = _name(key), _read.pop(key)
        if name in _START and where[name] == was:
            where[name] = copy.deepcopy(_START[name])


def refresh(conn, max_age=10):
    import time
    global _refreshed
    if time.time() - _refreshed < max_age:
        return
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    _gone(set(_read) - {r["key"] for r in rows})
    apply((r["key"], r["value"]) for r in rows)
    _refreshed = time.time()


def invalidate():
    global _refreshed
    _refreshed = 0.0
