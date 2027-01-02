"""What an account may do: the switches, the levels that set them, and what an older Nasby makes of it.

An account has a level, which is where its switches started, and the switches themselves, which are what
counts. Versions up to 0.27 know two roles and whether an account is turned off: those two columns are
kept as what such a version should see (legacy), so that going back to one gives nobody more."""
import functools
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

RIGHTS = ("add", "organize", "delete", "share", "ask", "addons")
LEVELS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"ask"}),
    "contributor": frozenset({"add", "ask"}),
    "editor": frozenset(RIGHTS),
    "admin": frozenset(RIGHTS),
}


def ordered(rights: Iterable[str]) -> list[str]:
    """As they're kept: each once, in the order of RIGHTS."""
    on = set(rights)
    return [r for r in RIGHTS if r in on]


def legacy(level: str, rights: Iterable[str], folders: Iterable[str], ends_on: date | None, turned_off: bool) -> tuple[str, bool]:
    """The role and the "disabled" that an older Nasby goes by. One that would let the account do more than it may
    here has it turned off: a viewer there has Ask and add-on pages, unless it's limited to folders."""
    on = set(rights)
    role = "editor" if on == set(RIGHTS) else "viewer"
    more = role == "viewer" and not list(folders) and not {"ask", "addons"} <= on
    return role, bool(turned_off or ends_on or more)


def adopt(role: str, folders: Iterable[str]) -> tuple[str, list[str]]:
    """The level and switches of an account that an older Nasby made: what it could do there. One that was
    limited to folders could only look, whatever its role."""
    if list(folders):
        return "viewer", []
    return ("editor", list(RIGHTS)) if role == "editor" else ("viewer", ["ask", "addons"])


# ---------------------------------------------------------------- what every address needs
@dataclass(frozen=True)
class Need:
    """What it takes to call an address.

      everyone  any account
      right     every one of `rights`
      file      `rights`, and then what it takes for the files it's about, asked where those are known (accounts.need):
                in its own private folder an account needs no switch
      admin     the owner and Admins
      owner     the owner alone: what somebody could take over the owner's account with

    `limited`: also for accounts that are kept to some folders."""
    kind: str
    rights: frozenset[str] = frozenset()
    limited: bool = False


_ALL, _FULL = Need("everyone", limited=True), Need("everyone")
_FILE = Need("file", limited=True)
_ORG, _ORG_DEL = Need("right", frozenset({"organize"})), Need("right", frozenset({"organize", "delete"}))
_SHARE, _ASK = Need("right", frozenset({"share"}), True), Need("right", frozenset({"ask"}), True)
_ADMIN, _OWNER = Need("admin"), Need("owner")

# (methods, address, need). One that isn't here is refused to everybody but the owner, and tests/test_accounts_table.py
# fails until it is. The number in an address is \d+, a name in it [^/]+
TABLE: list[tuple[str, str, Need]] = [
    # looking, for everybody
    ("GET", r"/api/(config|me|auth/state|search|browse|passkeys|prefs|suggest|folders|people|albums|shared|shares|upload-links|trash|phone)", _ALL),
    ("GET", r"/api/(file|thumb)/\d+", _ALL),
    ("GET", r"/api/items/\d+(/versions(/\d+/file)?|/faces|/reminders)?", _ALL),
    ("GET", r"/api/people/\d+", _ALL),
    ("GET", r"/api/faces/\d+/thumb", _ALL),
    ("GET", r"/api/albums/\d+(/(thumb|file)/\d+)?", _ALL),
    ("GET", r"/api/pdf/\d+(/page/\d+|/form)?", _ALL),
    ("GET", r"/api/library(/(movies|shows|books|audiobooks)/(list|one)|/cover/\d+|/(epub|comic)/\d+(/.+)?)?", _ALL),
    ("GET", r"/api/play/(\d+(/subs/\w+|/strip(\.webp)?)?|s/.+)", _ALL),
    ("GET", r"/api/pictures/search", _ALL),
    ("GET", r"/api/places(/towns|/at)?", _ALL),
    ("GET", r"/api/capture/page/[^/]+", _ALL),           # the paper just photographed, by a number nobody can guess
    ("GET", r"/api/docedit/(status|config/\d+)", _ALL),
    # looking at what works on files from everywhere
    ("GET", r"/api/(stats|sidebar|facets|deadlines|map/points|analytics|analytics/network|analytics/network/now|intake|addons|changes|photos|photos/timeline(/months)?|photos/nas(/months)?|photos/filters|pictures|places/setup)", _FULL),
    ("GET", r"/api/(duplicates|duplicates/folders|similar|moves|suggestions|suggestions/groups|suggestions/history|rules|locked-pdfs|saved|review/views|storage/forecast)", _FULL),
    ("GET", r"/api/suggestions/\d+/rule", _FULL),
    ("GET", r"/api/immich/(asset|thumb|video)/[^/]+", _FULL),
    ("POST", r"/api/photos/marks", _FULL),                 # one's own favorites and archive: nobody else has them (marks.py)
    ("GET", r"/api/music/(albums|artists|continue|recent|tracks|playlists(/\d+)?|position/\d+)", _FULL),
    # an account's own things
    ("GET", r"/api/unpack/[^/]+", _ALL),                  # an unpacking it started: to anybody else it isn't there (archives.py)
    ("POST", r"/api/unpack/[^/]+/cancel", _ALL),
    ("GET", r"/api/push", _ALL),                          # one's own devices that get notifications (push.py)
    ("POST", r"/api/push(/test)?", _ALL),
    ("DELETE", r"/api/push/\d+", _ALL),
    ("GET", r"/api/me/(sessions|signin)", _ALL),
    ("POST", r"/api/me/signin/start", _ALL),            # connecting one's own account at the other service (oidc.py)
    ("DELETE", r"/api/me/signin", _ALL),
    ("PUT", r"/api/me", _ALL),
    ("POST", r"/api/me/sessions/[^/]+/end", _ALL),
    ("POST", r"/api/me/2fa/(start|confirm)", _ADMIN),
    ("POST", r"/api/me/2fa/(recovery|disable)", _ALL),       # it goes on being asked for when somebody is no Admin any more
    ("POST", r"/api/(logout|me/password|library/seen|albums|shared/folders|phone)", _ALL),
    ("POST", r"/api/passkeys/register/(start|finish)", _ALL),
    ("POST", r"/api/play/(\d+/start|s/[^/]+)", _ALL),
    ("GET", r"/api/shares/\d+/stats", _ALL),                 # of one's own links, as the list is
    ("POST", r"/api/(shares|upload-links)/\d+/end", _ALL),
    ("PUT", r"/api/(prefs|albums/\d+(/share)?|library/progress/\d+)", _ALL),
    ("PUT", r"/api/music/position/\d+", _FULL),
    ("DELETE", r"/api/(prefs|(albums|passkeys|phone|shared/folders)/\d+)", _ALL),
    # files, asked again where it's known which
    ("POST", r"/api/fs/(folder|upload|replace|rename|move|trash)", _FILE),
    ("POST", r"/api/photos/details(/undo)?", _FILE),      # when and where they were taken, and their stars (photo_details.py)
    ("POST", r"/api/photos/backup", _FILE),               # a phone's photos (photo_backup.py)
    ("PUT", r"/api/photos/backup/[^/]+/[^/]+/\d+", _FILE),
    ("DELETE", r"/api/photos/backup/[^/]+", _ALL),       # one it began to send: to anybody else it isn't there
    ("POST", r"/api/trash/restore", _FILE),
    ("POST", r"/api/capture/save", _FILE),
    ("POST", r"/api/capture/page", _ALL),
    ("PATCH", r"/api/items/\d+", _FILE),
    ("POST", r"/api/items/(bulk|\d+/(sensitive|reminders|pdf-password|unpack|versions/\d+/restore))", _FILE),
    ("POST", r"/api/items/\d+/archive(/file)?", _FILE),      # looking inside a compressed file: for whoever may open it
    ("DELETE", r"/api/reminders/\d+", _FILE),
    ("POST", r"/api/pdf/(save|split|fill)", _FILE),
    ("POST", r"/api/rename/(preview|apply)", _FILE),
    ("POST", r"/api/moves/(\d+|batch/[^/]+)/undo", _FILE),
    ("POST", r"/api/docedit/convert/\d+", _FILE),
    ("POST", r"/api/ask", _ASK),
    ("POST", r"/api/ask/(plan|apply|actions/\d+/undo)", Need("file", frozenset({"ask"}), True)),
    # sharing with whoever has the link
    ("GET", r"/api/shares/address", _SHARE),
    ("POST", r"/api/(shares|upload-links)", _SHARE),
    # putting things in order
    ("POST", r"/api/suggestions/(\d+/(approve|reject|undo)|bulk|undo)", _ORG),
    ("POST", r"/api/(saved|music/playlists(/\d+/add)?|locked-pdfs/skip|people/\d+/merge|faces/\d+|items/\d+/faces|immich/asset/[^/]+/sensitive)", _ORG),
    ("PUT", r"/api/(saved/\d+/watch|music/playlists/\d+|review/views|people/\d+)", _ORG),
    ("DELETE", r"/api/(saved|music/playlists|faces)/\d+", _ORG),
    ("POST", r"/api/(duplicates/resolve|duplicates/folders/resolve|similar/keep)", _ORG_DEL),
    # whoever runs Nasby
    ("GET", r"/api/(settings|activity|backups|database|diagnostics|drives(/[^/]+)?|import(/immich)?|integrity|connections|cleanup|storage(/details)?|tasks(/now)?|updates|versions)", _ADMIN),
    ("GET", r"/api/(accounts(/\d+/(prefs|sessions))?|analytics/recycle|apps(/[^/]+/logs)?|automations|meaning|pictures/chip|recycle/(file|list)|selfcheck|sensitive|weekly/preview)", _ADMIN),
    ("GET", r"/api/offsite(/files(/versions)?)?", _ADMIN),
    ("PUT", r"/api/(settings|accounts/\d+(/prefs)?|automations/\d+|rules/\d+|tasks/control)", _ADMIN),
    ("DELETE", r"/api/(accounts/\d+|addons/[^/]+|automations/\d+|cloud/[^/]+|rules/\d+)", _ADMIN),
    ("POST", r"/api/(accounts(/\d+/signout)?|addons/[^/]+|analytics/scan|apps/(refresh|[^/]+/(logs|restart))|automations(/test|/\d+/existing)?)", _ADMIN),
    ("POST", r"/api/(backups/(run|verify)|changes/hold|cleanup/trash|cloud(/sync|/[^/]+/test)?|config-backup/export|connections/rotate|conversions/\d+/restore)", _ADMIN),
    ("POST", r"/api/(database/compact|drives/(check|[^/]+/test)|import(/cancel|/immich/(count|start|cancel|forget))?|integrity/\d+/(accept|restore)|items/\d+/(searchable|vision)|mail/check)", _ADMIN),
    ("POST", r"/api/(meaning/setup|music/organize|notify/test|offsite/(send|files/run)|pictures/(chip|setup)|places/setup|reprocess|rules(/test|/\d+/apply)?|scan|searchable/all)", _ADMIN),
    ("POST", r"/api/(selfcheck/[^/]+|setup/(detect|test)|storage/(drives|refresh)|suggestions/\d+/rule|transcribe/test|trash/delete)", _ADMIN),
    ("POST", r"/api/(updates/(apply|check|restart|system)|weekly/send)", _ADMIN),
    # the owner alone
    ("GET", r"/api/(security|locked(/file|/list)?|move(/file)?|reset/setup)", _OWNER),
    ("POST", r"/api/(security/.+|settings/password|setup/(password|complete)|locked(/close|/open|/remove)?|move/(folder|ready|restore|ticket))", _OWNER),
    ("POST", r"/api/(config-backup/(preview|restore)|offsite/(test|files/(follow|restore))|reset/email(/confirm|/remove)?)", _OWNER),
    ("PUT", r"/api/move/upload", _OWNER),
    ("GET", r"/api/signin/service", _OWNER),
    ("PUT", r"/api/signin/service", _OWNER),
    ("DELETE", r"/api/signin/service", _OWNER),
    ("POST", r"/api/signin/service/test", _OWNER),
    ("POST", r"/api/shares/address/check", _ADMIN),
    # without signing in: they never get as far as this (api.py, OPEN_EXACT and OPEN_PREFIX)
    ("GET", r"/api/(health|ha/[^/]+|signin/(go|back|confirm))", _ALL),
    ("POST", r"/api/(login|send|signin/(code|app|confirm)|passkeys/login/(start|finish)|reset/(request|finish))", _ALL),
]
_TABLE = [(m, re.compile(p), need) for m, p, need in TABLE]
_ADDONS: dict[str, tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str]]] = {}
_any = lambda pats: re.compile("|".join(f"(?:{p})" for p in pats) or r"(?!)")


def addon_paths(xid: str, read: Iterable[str], edit: Iterable[str], paths: Iterable[str]) -> None:
    """An add-on's addresses (addons.py). What it lists for others to read or change needs its switch; the rest of its
    own (`paths`, as the routes have them) is for whoever runs Nasby."""
    own = (re.sub(r"\\\{[^}]*\\\}", "[^/]+", re.escape(p)) for p in paths if p.startswith("/api/"))
    _ADDONS[xid] = _any(read), _any(edit), _any(own)
    need_for.cache_clear()


def entries(method: str, path: str) -> list[Need]:
    """Every line that's about this address: one, for one that's there."""
    method = "GET" if method == "HEAD" else method
    if found := [need for m, rx, need in _TABLE if m == method and rx.fullmatch(path)]:
        return found
    for read, edit, own in _ADDONS.values():
        if (read if method == "GET" else edit).fullmatch(path):
            found.append(Need("right", frozenset({"addons"} if method == "GET" else {"addons", "organize"})))
        elif own.fullmatch(path):
            found.append(_ADMIN)
    return found


@functools.lru_cache(maxsize=4096)
def need_for(method: str, path: str) -> Need | None:
    return next(iter(entries(method, path)), None)
