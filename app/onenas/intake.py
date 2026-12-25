"""Intake: the inbox folder, email import and searchable PDFs. Run with `python -m onenas.intake`.

This is the only background process with write access to your files, and all it ever does is:
  - save email attachments into the inbox folder
  - turn scans in the inbox (and PDFs you pick) into searchable PDFs; the original is kept
    in _originals/ and can be put back from the file's preview
  - carry out your automations (automations.py)
  - file inbox items when you've turned on auto-filing (undo from History, like any move)
It never deletes anything.
"""
import itertools
import logging
import os
import posixpath
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone

from . import activity, automations, cloud, config, db, keeplog, mail, organize, scanner, tasks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("onenas.intake")

ORIGINALS = "_originals"
SCAN_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".heif", ".webp", ".bmp", ".avif", ".jxl"}
PARTIAL = (".part", ".tmp", ".crdownload", ".download", ".partial")
SETTLE_SECONDS = 20          # a file must be unchanged this long (still copying otherwise)
OCR_TIMEOUT = 20 * 60


class OcrError(Exception):
    pass


class LockedPdf(OcrError):
    """It only opens with a password (pdf_password.py asks for it)."""


def inbox_rel():
    return organize.safe_rel(config.INBOX_FOLDER) if config.INBOX_FOLDER else None


def _full(rel):
    return os.path.join(config.DATA_ROOT, rel)


def _rel(full):
    return os.path.relpath(full, config.DATA_ROOT)


def _stat(rel):
    try:
        return os.stat(_full(rel))
    except OSError:                 # it isn't there (any more)
        return None


def _size(rel):
    st = _stat(rel)
    return st.st_size if st else None


match_owner = organize.match_owner


# ---------------------------------------------------------------- searchable PDFs
def pdf_needs_ocr(full):
    """True when a PDF has (almost) no text layer, i.e. it's a scan."""
    try:
        info = subprocess.run(["pdfinfo", full], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if "Encrypted:" in info.stdout and "Encrypted:      yes" in info.stdout:
        return False
    pages = 1
    for line in info.stdout.splitlines():
        if line.startswith("Pages:"):
            pages = max(1, int(line.split()[1]))
    check = min(pages, 10)
    try:
        txt = subprocess.run(["pdftotext", "-l", str(check), full, "-"], capture_output=True, timeout=120).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    letters = sum(1 for b in txt if 65 <= b <= 122)
    return letters < 15 * check


def _ocrmypdf(src, dst, image=False):
    cmd = ["ocrmypdf", "-q", "--output-type", "pdf", "-l", config.OCR_LANG, "--optimize", "1"]
    cmd += ["--image-dpi", "300"] if image else ["--skip-text"]
    try:
        r = subprocess.run(cmd + [src, dst], capture_output=True, text=True, timeout=OCR_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise OcrError("took longer than 20 minutes")
    except FileNotFoundError:
        raise OcrError("OCRmyPDF isn't installed in this container")
    if r.returncode not in (0, 10):   # 10 = PDF/A conversion warning; the PDF is fine
        if r.returncode == 8:
            raise LockedPdf("the PDF is password protected")
        msg = {2: "not a valid PDF"}.get(r.returncode)
        tail = (r.stderr or "").strip().splitlines()[-1:] or [""]
        raise OcrError(msg or f"OCRmyPDF failed ({r.returncode}): {tail[0][:200]}")


def _image_to_png(src, tmpdir):
    """Any photo/scan (HEIC, PNG with transparency, …) to a plain RGB PNG OCRmyPDF accepts."""
    from PIL import Image, ImageOps
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
        try:
            import pillow_jxl  # noqa: F401  (JPEG XL)
        except Exception:
            pass
    except ImportError:
        pass
    with Image.open(src) as opened:
        dpi = opened.info.get("dpi") or (300, 300)
        im = ImageOps.exif_transpose(opened).convert("RGB")
        out = os.path.join(tmpdir, "page.png")
        im.save(out, dpi=tuple(int(max(72, d)) for d in dpi[:2]))
    return out


def _keep_original(rel):
    """Move the original to _originals/<same path>. Returns its new relative path."""
    dst = organize._unique(_full(posixpath.join(ORIGINALS, rel)))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    organize._carry(_full(rel), dst)
    return _rel(dst)


def _put_back(original, rel, why):
    """The searchable copy couldn't take the scan's place (the disk is full just now, or its folder went): the scan goes
    back there. Left in _originals it would be gone from its folder, with nothing to say where it is. Returns what to
    say of it."""
    try:
        back = organize._move(original, rel)        # never over a file that has its name by now: beside it, then
    except (OSError, organize.MoveError) as e:
        # In the activity log too: the index forgets a file that isn't in its folder, and what's said with it goes along
        activity.log("system", f"The scan {rel} is in {original} now: its searchable copy couldn't be saved, and it couldn't be put back", who="")
        return (f"the scan is in {original} now: its searchable copy couldn't be saved ({why}), "
                f"and it couldn't be put back where it was ({getattr(e, 'strerror', None) or e})")
    now = "the scan was left as it was" if back == rel else f"the scan is named {posixpath.basename(back)} now, as another file has taken its name"
    return f"the searchable copy couldn't be saved ({why}), so {now}"


def make_searchable(rel):
    """Turn the scan at `rel` into a searchable PDF. Returns (new_rel, original_rel), or
    (None, None) when the file already has text. Raises OcrError."""
    full = _full(rel)
    ext = os.path.splitext(rel)[1].lower()
    folder = os.path.dirname(full)
    # ignore_cleanup_errors: when the drive goes, clearing this away fails too, and that would be all that's said of the scan
    with tempfile.TemporaryDirectory(dir=folder, prefix=".onenas-", ignore_cleanup_errors=True) as tmp:
        out = os.path.join(tmp, "out.pdf")
        if ext == ".pdf":
            if not pdf_needs_ocr(full):
                return None, None
            _ocrmypdf(full, out)
            target = full
        elif ext in SCAN_IMAGE_EXT:
            _ocrmypdf(_image_to_png(full, tmp), out, image=True)
            target = os.path.splitext(full)[0] + ".pdf"
        else:
            return None, None
        match_owner(out, full)
        original = _keep_original(rel)
        try:
            # Copied to another drive, the original took minutes to go, and the next scan can have its name by now
            target = organize.place(out, target)
        except OSError as e:
            raise OcrError(_put_back(original, rel, e.strerror or str(e))) from e
    return _rel(target), original


def convert_item(conn, item):
    """Make one indexed NAS file searchable and update its index entry."""
    try:
        new_rel, original = make_searchable(item["path"])
    except Exception as e:              # whatever it is (see process_inbox)
        # seen_at, as below: the scan may have been away from its folder for a moment
        conn.execute("UPDATE items SET ocr_state='failed', ocr_error=%s, seen_at=now(), pdf_lock=CASE WHEN %s THEN coalesce(pdf_lock, 'ask') ELSE pdf_lock END WHERE id=%s",
                     (str(e)[:300], isinstance(e, LockedPdf), item["id"]))
        log.warning("couldn't make %s searchable: %s", item["path"], e)
        return False
    if not new_rel:
        conn.execute("UPDATE items SET ocr_state='skipped', ocr_error=NULL WHERE id=%s", (item["id"],))
        return False
    st = os.stat(_full(new_rel))
    conn.execute(
        "UPDATE items SET path=%s, name=%s, ext='.pdf', size=%s, mtime=%s, hash=NULL, status='new', "
        "ocr_state='done', ocr_error=NULL, ocr_source=NULL, seen_at=now(), updated_at=now() WHERE id=%s",     # seen_at: or a scan under way forgets it
        (new_rel, os.path.basename(new_rel), st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), item["id"]))
    conn.execute("INSERT INTO conversions (item_id, path, original, size) VALUES (%s, %s, %s, %s)",
                 (item["id"], new_rel, original, st.st_size))
    _remember(conn, new_rel, "converted")
    log.info("made searchable: %s", new_rel)
    return True


def _the_copy(c, st):
    """Is the file that's listed at a searchable copy's place still that copy? Its size says so, which is written down
    when a copy is made. For one from before that was written down there's only the time it was made at to go by, which
    is when it was written: a file that was written after that isn't it or was changed since, and one that's older by
    a day or more never was it."""
    if c["size"] is not None:
        return st.st_size == c["size"]
    return -24 * 3600 < st.st_mtime - c["at"].timestamp() <= 2      # some drives keep dates to two seconds


def restore(conn, conv_id):
    """Put the original back in place of its searchable copy, which goes to _to_delete/ (nothing is deleted)."""
    from . import locked, storage
    c = conn.execute("SELECT * FROM conversions WHERE id=%s", (conv_id,)).fetchone()
    if not c or c["restored_at"]:
        raise organize.MoveError("nothing to restore")
    if not os.path.isfile(_full(c["original"])):
        raise organize.MoveError("the original is no longer in _originals")
    # The copy may have been filed or renamed since it was made, and another file can have its first name by now: it's
    # where the index has it. One that isn't listed any more isn't looked for, and the original goes where it came from.
    it = conn.execute("SELECT path FROM items WHERE id=%s", (c["item_id"],)).fetchone()
    at = it["path"] if it else c["path"]
    stem, ext = os.path.splitext(posixpath.basename(c["original"]))
    first, now = (os.path.splitext(posixpath.basename(p))[0] for p in (c["path"], at))
    if now != first or re.fullmatch(re.escape(first) + r" \(\d+\)", stem):
        stem = now          # the copy was given another name, or the number is from _originals: there was one of its name there
    back = posixpath.join(posixpath.dirname(at), stem + ext)
    if locked.is_locked(conn, back, storage.offline(conn)):
        raise organize.MoveError("The drive it's on isn't connected right now")
    iid, there = c["item_id"], _stat(at) if it else None
    # What's listed there can be another file all the same: somebody took the copy away over the network, and the next
    # scan got its name before OneNAS had looked again. Or the copy was changed since. Neither has to go for the
    # original, which gets a place beside it, as a file of its own.
    if there and not _the_copy(c, there):
        final = organize._move(c["original"], back)
        iid = scanner.index_one(conn, final)
    else:
        if there:
            organize.set_aside(conn, at, known=False)       # its row stays: it's the original's from here on
        final = organize._move(c["original"], back)
    st = os.stat(_full(final))
    ext = os.path.splitext(final)[1].lower() or None
    conn.execute(
        "UPDATE items SET path=%s, name=%s, ext=%s, size=%s, mtime=%s, hash=NULL, status='new', ocr_state='skipped', "
        "seen_at=now(), updated_at=now() WHERE id=%s",
        (final, os.path.basename(final), ext, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc), iid))
    conn.execute("UPDATE conversions SET restored_at=now() WHERE id=%s", (conv_id,))
    _remember(conn, final, "put back")          # in the inbox it would be a new scan, and made searchable again
    return final


# ---------------------------------------------------------------- inbox
def _remember(conn, rel, result, was=None):
    """This file has been looked at, as it is now, or as it `was` when it was tried."""
    st = was or _stat(rel)
    if not st:
        return
    conn.execute("INSERT INTO intake_seen (path, size, mtime, result) VALUES (%s, %s, %s, %s) "
                 "ON CONFLICT (path) DO UPDATE SET size=EXCLUDED.size, mtime=EXCLUDED.mtime, "
                 "result=EXCLUDED.result, at=now()", (rel, st.st_size, st.st_mtime, result))


def settled_files(conn, inbox):
    """Inbox files that have finished copying and haven't been looked at yet."""
    now = time.time()
    seen = {r["path"]: (r["size"], r["mtime"]) for r in conn.execute(
        "SELECT path, size, mtime FROM intake_seen WHERE path = %s OR path LIKE %s", (inbox, inbox + "/%"))}
    out = []
    for full, st in scanner.walk(_full(inbox)):
        name = os.path.basename(full)
        if name.startswith((".", "~$")) or name.lower().endswith(PARTIAL):
            continue
        if now - st.st_mtime < SETTLE_SECONDS:
            continue
        rel = _rel(full)
        if seen.get(rel) == (st.st_size, st.st_mtime):
            continue
        out.append(rel)
    return out


def process_inbox(conn, limit=5):
    """OCR new scans in the inbox, then index the inbox right away. Returns files handled."""
    inbox = inbox_rel()
    if not inbox:
        return 0
    organize.make_dirs(_full(inbox))
    files = settled_files(conn, inbox)
    done = 0
    for rel in files[:limit]:
        ext = os.path.splitext(rel)[1].lower()
        result, was = "seen", None
        if config.OCR_INBOX and (ext == ".pdf" or ext in SCAN_IMAGE_EXT):
            tried = _stat(rel)
            try:
                new_rel, original = make_searchable(rel)
                if new_rel:
                    conn.execute("INSERT INTO conversions (path, original, size) VALUES (%s, %s, %s)",
                                 (new_rel, original, _size(new_rel)))
                    log.info("inbox: made searchable %s", new_rel)
                    rel, result = new_rel, "converted"
                else:
                    result = "has text"
            except Exception as e:
                # Whatever it is: a picture too large to be opened isn't an OSError. Left out of here it would end the round
                # with this file not remembered, and so the next one, and mail and the rest of the inbox would never have their turn
                log.warning("inbox: couldn't make %s searchable: %s", rel, e)
                result, was = f"ocr failed: {e}"[:200], tried       # not the next scan, which can have its name by now
        _remember(conn, rel, result, was)
        done += 1
    if done:
        scanner.scan(conn, sub=inbox)
        # link conversions to their index entries
        conn.execute("UPDATE conversions c SET item_id=i.id FROM items i WHERE c.item_id IS NULL "
                     "AND i.path=c.path")
        conn.execute("UPDATE items i SET ocr_state='done' FROM conversions c WHERE c.item_id=i.id "
                     "AND c.restored_at IS NULL AND i.ocr_state IS NULL")
    return done


def auto_file(conn):
    """File inbox items the AI is sure about, when auto-filing is on."""
    inbox = inbox_rel()
    if not (inbox and config.AUTO_FILE):
        return 0
    rows = conn.execute(
        "SELECT s.id, s.from_path, s.to_path, s.reason FROM suggestions s JOIN items i ON i.id=s.item_id WHERE s.status='pending' "
        "AND s.confidence >= %s AND i.path LIKE %s ORDER BY s.id",
        (config.AUTO_FILE_MIN, inbox + "/%")).fetchall()
    # An automation's isn't the AI's to be sure of: one that moves a file does so itself, so what's waiting from one is
    # there to be asked about ("Ask me first, in Review"), and with all its certainty it would be carried out unasked.
    rows = [r for r in rows if not (r["reason"] or "").startswith("Automation: ")]
    # One from before such places were left out waits for somebody's yes or no in Review. A rule's says in its reason
    # that it's theirs.
    rows = list(itertools.islice((r for r in rows if organize.allowed(
        conn, r["from_path"], r["to_path"], by_rule=(r["reason"] or "").startswith("Rule: "))), 50))
    n = 0
    for r in rows:
        try:
            organize.approve(conn, r["id"])
            n += 1
        except (organize.MoveError, OSError) as e:      # OSError: a full disk, a drive that's gone. The others go on
            log.info("auto-file skipped suggestion %s: %s", r["id"], e)
    return n


def process_queue(conn, limit=2):
    """PDFs you asked to make searchable from the web UI."""
    rows = conn.execute("SELECT id, path FROM items WHERE ocr_state='queued' "
                        "ORDER BY id LIMIT %s", (limit,)).fetchall()
    for it in rows:
        if not os.path.isfile(_full(it["path"])):
            conn.execute("UPDATE items SET ocr_state='failed', ocr_error='file not found' WHERE id=%s", (it["id"],))
            continue
        tasks.note(it["path"])
        convert_item(conn, it)
    return len(rows)


# ---------------------------------------------------------------- loop
def cloud_loop():
    """Copies connected cloud drives onto the NAS every few hours (and when asked)."""
    conn, wait = db.reconnect(), 45
    while True:
        try:
            # One that was under way when OneNAS, or its database, was restarted isn't any more. It begins again: it may have
            # been asked for with Copy now, and nothing else remembers that
            if db.get_state(conn, "cloud_running") == "1":
                db.set_state(conn, "cloud_requested", "1")
            db.set_state(conn, "cloud_running", "0")
            cloud.cut_short(conn)
            time.sleep(wait)
            wait = 60
            config.refresh(conn)
            if cloud.due(conn):
                db.set_state(conn, "cloud_requested", "0")
                with tasks.running("cloud"):
                    cloud.sync_all(conn)
                tasks.done("cloud", 1)
        except Exception as e:
            log.exception("cloud copy failed: %s", e)
            time.sleep(15)
            conn = db.reconnect(conn)


def main():
    for _ in range(30):
        try:
            db.init()
            break
        except Exception as e:
            log.info("waiting for database (%s)", e)
            time.sleep(2)
    conn = db.reconnect()
    tasks.start("intake")
    keeplog.start("intake")
    threading.Thread(target=cloud_loop, name="cloud", daemon=True).start()
    next_mail = time.time() + 30
    alive = 0.0
    while True:
        try:
            config.refresh(conn)
            if time.time() - alive >= 60:           # each one is a disk write, all day long
                alive = time.time()
                db.set_state(conn, "intake_alive", str(int(alive)))
            worked = tasks.run("inbox", process_inbox, conn)
            if config.MAIL_ENABLED and (time.time() >= next_mail or db.get_state(conn, "mail_requested") == "1"):
                db.set_state(conn, "mail_requested", "0")
                next_mail = time.time() + config.MAIL_INTERVAL_MIN * 60
                worked += tasks.run("mail", mail.run, conn)
            worked += tasks.run("ocr", process_queue, conn)
            worked += tasks.run("automations", automations.next_batch, conn)
            worked += auto_file(conn)
            if not worked:
                time.sleep(10)
        except Exception as e:
            log.exception("intake loop error: %s", e)
            time.sleep(30)
            conn = db.reconnect(conn)


if __name__ == "__main__":
    main()
