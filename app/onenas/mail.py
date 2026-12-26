"""Email import: saves attachments (bills, statements, receipts) from an IMAP mailbox into the inbox.

Works with any IMAP account. Gmail, iCloud and Outlook need an app password, not your normal one.
Messages are read with BODY.PEEK so nothing changes on the server unless you chose "mark as read"
or "move to a folder" for imported emails. OneNAS never deletes email.
"""
import base64
import email
import errno
import hashlib
import imaplib
import json
import logging
import os
import re
import ssl
import tempfile
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.utils import parseaddr, parsedate_to_datetime

import psycopg
from psycopg.types.json import Jsonb

from . import activity, config, db, intake, storage

log = logging.getLogger("onenas.mail")

ATTACH_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".doc", ".docx",
              ".xls", ".xlsx", ".csv", ".odt", ".ods", ".rtf", ".txt", ".eml", ".zip"}
MIN_IMAGE_BYTES = 30_000        # smaller images are logos and signatures
MAX_PER_RUN = 200
GIVE_UP = 3                     # an email that can't be read is tried at this many checks, and then left alone
# A piece of a folder's name that is written IMAP's way already: &- for an &, or whole letters between & and -
CODED = re.compile(r"&(?:[A-Za-z0-9+,]{8})*(?:[A-Za-z0-9+,]{2}[AEIMQUYcgkosw048]|[A-Za-z0-9+,]{5}[AQgw])?-")


class MailError(Exception):
    pass


def enabled():
    return bool(config.MAIL_ENABLED and config.MAIL_HOST and config.MAIL_USER and config.MAIL_PASSWORD)


def connect(host=None, port=None, user=None, password=None):
    host, port = host or config.MAIL_HOST, int(port or config.MAIL_PORT)
    user = user or config.MAIL_USER
    password = (password or config.MAIL_PASSWORD).replace("\u00a0", " ")     # the spaces in an app password, as some pages have them
    c: imaplib.IMAP4
    try:
        if port == 993:
            c = imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=30)
        else:
            c = imaplib.IMAP4(host, port, timeout=30)
            c.starttls(ssl_context=ssl.create_default_context())
    except (OSError, UnicodeError, imaplib.IMAP4.error) as e:          # UnicodeError: an address like imap..example.com
        raise MailError(f"Couldn't reach {host}:{port} ({type(e).__name__})")
    try:
        if (user + password).isascii():
            c.login(user, password)
        elif "AUTH=PLAIN" in c.capabilities:                           # the way that takes other letters too, in UTF-8
            c.authenticate("PLAIN", lambda _: f"\0{user}\0{password}".encode())
        else:
            raise MailError("This mail server doesn't take a user name or password with a letter like ö in it. "
                            "Use an app password, or change yours to plain letters, digits and signs.")
    except imaplib.IMAP4.error:
        raise MailError("The mail server refused the login. Gmail, iCloud and Outlook need an app password.")
    return c


def _q(folder):
    """A folder's name as IMAP writes it: "Belege/Büro" is "Belege/B&APw-ro" there. One that was typed like that stays."""
    if re.search(r"&|[^ -~]", CODED.sub("", folder)):
        folder = re.sub(r"[^ -~]+", lambda m: "&" + base64.b64encode(m[0].encode("utf-16-be")).decode().rstrip("=").replace("/", ",") + "-",
                        folder.replace("&", "&-"))
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


def test(host, port, user, password, folder):
    c = connect(host, port, user, password)
    try:
        typ, data = c.select(_q(folder or "INBOX"), readonly=True)
        if typ != "OK":
            raise MailError(f'Logged in, but there is no folder called "{folder}"')
        return int(data[0] or 0)
    finally:
        try:
            c.logout()
        except Exception:
            pass


def clean_name(s, limit=80):
    s = re.sub(r"[\x00-\x1f/\\:*?\"<>|]+", " ", s or "").strip(" .")
    return re.sub(r"\s+", " ", s)[:limit].strip(" .")


def _line(msg, name):
    """One of an email's own lines, for the name of a file and for the record: without zero bytes, which some junk has and
    the database doesn't take, and nothing at all where Python's reader trips over it. When the record was refused for
    such a line, the attachments were saved already, and every check saved them once more."""
    with suppress(Exception):
        return (msg.get(name) or "").replace("\0", "")
    return ""


def sender_label(from_header):
    name, addr = parseaddr(from_header or "")
    if name:
        return clean_name(name, 40)
    dom = addr.split("@")[-1] if "@" in addr else addr
    return clean_name(dom.split(".")[-2] if dom.count(".") >= 1 else dom, 40).title() or "Email"


def _domain_of(v):
    v = (v or "").strip().strip("<>").lower()
    return v.rsplit("@", 1)[-1] if "@" in v else v


def _aligned(d, frm_domain):
    """d is frm_domain or a parent of it (mail.duke-energy.com is aligned with duke-energy.com)."""
    d = (d or "").strip(".").lower()
    return bool(d) and (frm_domain == d or frm_domain.endswith("." + d) or d.endswith("." + frm_domain))


def sender_verified(msg):
    """Whether your mail server checked that the From address is real (DMARC, or DKIM/SPF for the
    same domain). Only the top Authentication-Results header counts: it's the one your provider
    added. Anything lower could have been written by the sender."""
    _, addr = parseaddr(msg.get("From") or "")
    frm_domain = _domain_of(addr)
    if not frm_domain:
        return False
    res = (msg.get_all("Authentication-Results") or [None])[0]
    if not res:
        return False
    res = str(res).lower()
    if re.search(r"\bdmarc=pass\b", res):
        return True
    if re.search(r"\bdmarc=fail\b", res):
        return False
    for m in re.finditer(r"\bdkim=pass\b[^;]*?header\.(?:d|i)=@?([a-z0-9.-]+)", res):
        if _aligned(m.group(1), frm_domain):
            return True
    for m in re.finditer(r"\bspf=pass\b[^;]*?smtp\.mailfrom=([^\s;]+)", res):
        if _aligned(_domain_of(m.group(1)), frm_domain):
            return True
    return False


def wanted(msg):
    """With a sender list set, import only mail whose From address matches it AND that your mail
    server verified, so a look-alike name or a forged From line can't get attachments in."""
    if not config.MAIL_FROM:
        return True
    _, addr = parseaddr(msg.get("From") or "")
    addr = addr.lower()
    if "@" not in addr:
        return False
    local, dom = addr.rsplit("@", 1)
    match = False
    for f in config.MAIL_FROM:
        f = f.strip().lower()
        if not f:
            continue
        if "@" in f and not f.endswith("@"):          # a full address
            match = addr == f.lstrip("<").rstrip(">")
        elif f.endswith("@"):                           # the part before @, e.g. statements@
            match = local == f[:-1]
        elif "." in f:                                  # a domain
            match = dom == f.lstrip("@.") or dom.endswith("." + f.lstrip("@."))
        else:                                           # a word, e.g. duke: part of the address
            match = f.replace(" ", "") in addr
        if match:
            break
    if not match:
        return False
    if not sender_verified(msg):
        log.info("skipped mail from %s: your mail server didn't verify the sender", addr)
        return False
    return True


def attachments(msg):
    """(filename, bytes) for each attachment worth keeping."""
    for part in msg.iter_attachments():
        fname = part.get_filename()
        ctype = part.get_content_type()
        if not fname:
            ext = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}.get(ctype)
            if not ext:
                continue
            fname = "attachment" + ext
        ext = os.path.splitext(fname)[1].lower()
        if ext not in ATTACH_EXT:
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:
            continue
        if ctype.startswith("image/") and (len(data) < MIN_IMAGE_BYTES or part.get("Content-ID") and
                                           part.get_content_disposition() == "inline"):
            continue
        if data:                            # a name that's too long is cut before its ending
            stem, end = os.path.splitext(fname)
            yield (clean_name(stem, 120) or "attachment") + end, data


def save(msg, files):
    """Write attachments into the inbox: all of an email's, or none of them. Returns relative paths."""
    from .phone import _longest
    inbox = intake.inbox_rel()
    folder = intake._full(inbox)
    intake.organize.make_dirs(folder)
    try:
        day = parsedate_to_datetime(msg.get("Date")).date().isoformat()
    except (TypeError, ValueError, OverflowError):          # OverflowError: a year of twenty digits
        day = date.today().isoformat()
    who = sender_label(_line(msg, "From"))
    ready, most = [], _longest(folder)
    try:
        # The first gets its name when the last one is written. An email that's too big for what's left on the disk is
        # tried again with every check, and would leave its smaller attachments there each time
        for fname, data in files:
            stem, end = os.path.splitext(f"{day} {who} - {fname}")
            fd, tmp = tempfile.mkstemp(dir=folder, prefix=".onenas-mail-")
            ready.append((tmp, intake.organize.cut(stem, most - len(end)).rstrip(" .") + end))
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            intake.match_owner(tmp, folder)
        return [intake._rel(intake.organize.place(tmp, os.path.join(folder, name))) for tmp, name in ready]
    except BaseException:
        for tmp, _ in ready:
            with suppress(OSError):
                os.unlink(tmp)
        raise


def _take(conn, raw):
    """Save what one email brings. Where it is; nothing when it brings nothing, or did before."""
    msg = email.message_from_bytes(raw, policy=policy.default)
    mid = _line(msg, "Message-ID").strip()
    if not 0 < len(mid) <= 600:             # it has none, or a longer one than the table's index takes
        mid = "sha:" + hashlib.sha1(raw).hexdigest()
    if conn.execute("SELECT 1 FROM mail_imports WHERE message_id=%s", (mid,)).fetchone():
        return []
    if not wanted(msg):
        return []
    files = list(attachments(msg))
    if not files:
        return []
    if why := storage.not_there(conn, intake.inbox_rel() or ""):
        raise OSError(errno.ENODEV, why)
    paths = save(msg, files)
    conn.execute("INSERT INTO mail_imports (message_id, sender, subject, files) VALUES (%s, %s, %s, %s) "
                 "ON CONFLICT DO NOTHING",
                 (mid, _line(msg, "From")[:300], _line(msg, "Subject")[:300], Jsonb(paths)))
    log.info("imported %d attachment(s) from %s", len(paths), _line(msg, "From"))
    return paths


def _known(raw):
    """What can be told of an email that couldn't be imported: what it's about and who it's from, for whoever looks for it,
    and whether something is attached to it at all that would be imported."""
    about, who, brings = "", "", True
    with suppress(Exception):
        msg = email.message_from_bytes(raw, policy=policy.default)
        about, frm = _line(msg, "Subject")[:100], _line(msg, "From")
        who = sender_label(frm) if any(parseaddr(frm)) else ""
        brings = any(True for _ in attachments(msg))
    return f"“{about or '(no subject)'}”" + (f" from {who}" if who else ""), brings


def _stuck(conn):
    """The emails that can't be read, each by what's in it (the mailbox's number for it can change): how many checks have
    tried it, and which one it is."""
    return json.loads(db.get_state(conn, "mail_stuck") or "{}")


def problem(conn, owner=False):
    """What the Status page says of the mailbox: what went wrong at the last check, and the emails that can't be read and
    aren't tried any more. Which ones those are is said to the owner alone: the mailbox is theirs, and the page is for
    every account."""
    said = db.get_state(conn, "mail_error")
    left = [which for tries, which in _stuck(conn).values() if tries >= GIVE_UP]
    if not left:
        return said
    which = ": " + ", ".join(left[:3]) + (f" and {len(left) - 3} more" if len(left) > 3 else "") + ". If you need what's attached, save it yourself"
    return ((said.rstrip(".") + ". " if said else "") +
            f"OneNAS can't read {len(left)} email{'s' if len(left) != 1 else ''} and no longer tries to{which if owner else ''}.")


def fetch(conn, client):
    """Import attachments from new messages. Returns number of files saved."""
    typ, _ = client.select(_q(config.MAIL_FOLDER))
    if typ != "OK":
        raise MailError(f'There is no mail folder called "{config.MAIL_FOLDER}"')
    since = (date.today() - timedelta(days=30)).strftime("%d-%b-%Y")
    crit = ["UNSEEN"] if config.MAIL_ONLY_UNREAD else ["SINCE", since]
    typ, data = client.uid("SEARCH", None, *crit)
    listed = typ == "OK"
    uids = (data[0] or b"").split()[-MAX_PER_RUN:] if listed else []
    saved, failed = 0, ""
    was, stuck = _stuck(conn), {}                   # the emails that can't be read: as of the last check, and as of this one
    moved_folder_ready = False
    for uid in uids:
        typ, parts = client.uid("FETCH", uid, "(BODY.PEEK[])")
        raw = next((p[1] for p in parts or [] if isinstance(p, tuple)), None)
        if typ != "OK" or not raw:
            continue
        key = hashlib.sha1(raw).hexdigest()
        tries = was.get(key, [0])[0]
        if tries >= GIVE_UP:
            stuck[key] = was[key]
            continue
        try:
            paths = _take(conn, raw)
        except (OSError, psycopg.Error) as e:
            # No room for it, or the inbox or the database is away: it may come in with the next check, and is tried until it
            # does. The emails after this one go on: they'd never have their turn. What it's about is only for the log, which
            # is the owner's; what's said on the Status page is for every account
            log.warning("couldn't import the email %s: %s", _known(raw)[0], e, exc_info=not isinstance(e, OSError))
            failed = f"An email couldn't be imported: {getattr(e, 'strerror', None) or e}"
            continue
        except Exception as e:
            # What Python's own reader trips over now, it trips over at the next check too: a file's name that isn't written
            # as it should be, or the sender's line, where only some senders' emails are wanted. Such an email was tried
            # every ten minutes, for thirty days or for as long as it was unread. After a few checks it's left alone, and the
            # owner is told which one it is (problem)
            which, brings = _known(raw)
            if not brings:                          # there's nothing to miss
                continue
            stuck[key] = [tries + 1, which]
            db.set_state(conn, "mail_stuck", json.dumps({**was, **stuck}))         # now: the rest of this check may be cut off
            log.warning("couldn't import the email %s: %s", which, e, exc_info=True)
            if tries + 1 < GIVE_UP:
                failed = f"An email couldn't be imported: {e}"
            else:
                activity.log("system", f"The email {which} couldn't be read ({e}). What's attached to it wasn't imported, and it isn't "
                                       "tried any more.", conn=conn, who="")
            continue
        if not paths:
            continue
        saved += len(paths)
        if config.MAIL_AFTER == "move":
            if not moved_folder_ready:
                client.create(_q(config.MAIL_MOVE_TO))     # fails harmlessly if it exists
                moved_folder_ready = True
            typ, _ = client.uid("MOVE", uid, _q(config.MAIL_MOVE_TO))
            if typ != "OK":   # server without MOVE: just mark it read (never delete)
                client.uid("STORE", uid, "+FLAGS", "(\\Seen)")
        elif config.MAIL_AFTER == "read":
            client.uid("STORE", uid, "+FLAGS", "(\\Seen)")
    if listed and stuck != was:                     # one that's no longer there, or has been read there, is forgotten
        db.set_state(conn, "mail_stuck", json.dumps(stuck))
    if failed:
        raise MailError(failed)
    return saved


def run(conn, client=None):
    """One check of the mailbox. Records the outcome for the Status page."""
    if not enabled() or not intake.inbox_rel():
        return 0
    now = datetime.now(timezone.utc).isoformat()
    try:
        c = client or connect()
        try:
            n = fetch(conn, c)
        finally:
            try:
                c.logout()
            except Exception:
                pass
    except (MailError, imaplib.IMAP4.error, OSError) as e:
        db.set_state(conn, "mail_error", str(e)[:300])
        db.set_state(conn, "mail_last", now)
        log.warning("mail check failed: %s", e)
        return 0
    db.set_state(conn, "mail_error", "")
    db.set_state(conn, "mail_last", now)
    return n
