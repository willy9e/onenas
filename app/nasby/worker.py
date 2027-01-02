"""Background loop: scan -> extract -> AI tag/suggest. Run with `python -m nasby.worker`."""
import json
import logging
import threading
import time
from datetime import datetime, timezone

from . import (
    addons,
    analytics,
    background,
    changes,
    compact,
    config,
    db,
    expiry,
    extract,
    faces,
    immich_import,
    filetypes,
    formats,
    films,
    health,
    integrity,
    keeplog,
    library,
    media_text,
    movein,
    notify,
    photo_details,
    photo_tags,
    photo_text,
    pictures,
    places,
    reading,
    scanner,
    sensitive,
    shipping,
    similar,
    spell,
    tasks,
    tidy,
    traffic,
    updates,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("nasby.worker")


def last_measured(raw: str | None, now: float) -> float:
    """When the volume's last finished measure was made (seconds since 1970, from the state's "at"). 0 when there
    is none, or the state can't be read, or it says a time still to come: the first walk after a start then isn't put off."""
    try:
        when = datetime.fromisoformat(json.loads(raw or "null")["at"]).timestamp()
    except (TypeError, KeyError, ValueError):
        return 0.0
    return when if when <= now else 0.0


def analytics_loop():
    """Measures the whole volume once a day (and when asked from the Analytics page), in its own
    thread so a long walk never holds up reading and filing new files."""
    time.sleep(90)
    conn = db.reconnect()
    last = None                                        # read from the state once, so a restart doesn't measure what was measured
    while True:
        try:
            db.set_state(conn, "analytics_running", "0")   # one that was under way when the database was restarted isn't any more
            config.refresh(conn)
            if last is None:
                same = db.get_state(conn, "analytics_places") == analytics.places(conn)
                last = last_measured(db.get_state(conn, "analytics_volume"), time.time()) if same else 0.0
            asked = db.get_state(conn, "analytics_requested") == "1"
            if asked or (config.VOLUME_SCAN and time.time() - last > 24 * 3600 and not tasks.why_not("measure")):
                db.set_state(conn, "analytics_requested", "0")
                with tasks.running("measure"):
                    analytics.scan_volume(conn)
                tasks.done("measure", 1)
                last = time.time()
        except Exception as e:
            log.exception("volume scan failed: %s", e)
            conn = db.reconnect(conn)
        time.sleep(30)


def connections_loop():
    """Notifications, transcripts and photo descriptions, in their own thread so a long
    transcript never holds up reading and filing new files."""
    time.sleep(60)
    conn = db.reconnect()
    next_notify = 0.0
    next_drives = 0.0
    quiet = 0
    while True:
        worked = 0
        try:
            config.refresh(conn)
            addons.load_installed(conn)              # add-ons added (or brought up to date) in the web page
            if time.time() >= next_notify:
                next_notify = time.time() + 300
                notify.run(conn)
            worked += min(1, tasks.run_rested("small", spell.index_words, conn))
            worked += min(1, tasks.run_rested("small", expiry.backfill, conn))
            worked += min(1, tasks.run_rested("small", tidy.backfill, conn))
            worked += min(1, tasks.run_rested("small", shipping.older, conn))
            worked += min(1, tasks.run_rested("small", sensitive.pass_on, conn))       # needs no AI, so not with the check below
            if time.time() >= next_drives:
                next_drives = time.time() + 3600
                health.record(conn)                  # each drive's readings, day by day
                traffic.roll_up(conn)                # old hours of network traffic become days
            worked += min(1, tasks.run_for("small", places.name_batch, conn, seconds=5))
            worked += tasks.run_rested("photo_text", photo_text.next_batch, conn)
            worked += min(1, tasks.run_rested("similar", similar.compute_batch, conn))
            worked += min(1, tasks.run_rested("small", lambda: sum(n or 0 for n in addons.call_all("worker", conn))))
            worked += min(1, tasks.run_for("small", photo_tags.papers, conn, seconds=5))
            if _scanned.is_set():
                # Files with nothing in them for the AI get the rules here, not between the AI's batches
                # (reading.process_plain): those are minutes apart, and stop while its computer sleeps.
                try:
                    worked += min(1, tasks.run_for("ai", reading.process_plain, conn, _folders, seconds=20))
                except reading.AIDown:
                    pass                             # it was to give one its numbers for search by meaning. That waits; the jobs below don't
            try:
                notify.weekly(conn)
            except Exception as e:
                log.info("weekly email not sent: %s", e)
            background.wait_while_busy(conn)     # the heavy ones below wait while someone's using the page
            # Each gets a stretch of time, not one small batch: with one batch a turn, 8 photos were made
            # searchable per turn, and a turn lasted as long as the slowest job in it.
            worked += min(1, tasks.run_for("thumbs", background.thumbs_ahead, conn))
            worked += min(1, tasks.run_rested("thumbs", background.strips_ahead, conn))
            worked += min(1, tasks.run_rested("library", library.next_batch, conn))
            worked += min(1, tasks.run_rested("small", films.next_batch, conn))
            worked += min(1, tasks.run_for("faces", faces.next_batch, conn))
            worked += min(1, tasks.run_for("small", immich_import.lay_known, conn, seconds=5))
            worked += min(1, tasks.run_for("small", immich_import.lay_names, conn, seconds=5))
            worked += min(1, tasks.run_for("pictures", pictures.next_batch, conn))
            worked += min(1, tasks.run_for("small", photo_tags.next_batch, conn, seconds=5))
            worked += min(1, tasks.run_for("meaning", reading.embed_older, conn, seconds=5))
            quiet = 0 if worked else quiet + 1
            if not worked:
                tasks.idle_wait(conn, 30, quiet)
        except Exception as e:
            log.exception("connections loop: %s", e)
            conn = db.reconnect(conn)
            time.sleep(60)


def long_loop():
    """Jobs where one item takes minutes or waits for another computer: a recording put into words, and
    the AI describing or checking a photo. In a thread of their own, so the quick jobs don't queue behind them."""
    time.sleep(90)
    conn = db.reconnect()
    quiet = 0
    while True:
        worked = 0
        try:
            background.wait_while_busy(conn)
            worked += tasks.run_rested("transcribe", media_text.transcribe_next, conn)
            if db.get_state(conn, "ai_ok") != "0":
                worked += tasks.run_rested("captions", media_text.captions_next, conn)
                worked += tasks.run_rested("sensitive", sensitive.next_batch, conn)
            quiet = 0 if worked else quiet + 1
            if not worked:
                tasks.idle_wait(conn, 30, quiet)
        except Exception as e:
            log.exception("long jobs loop: %s", e)
            conn = db.reconnect(conn)
            time.sleep(60)


_folders: list = []                      # where files can be filed, from the last scan (the AI's thread reads it)
_ai_more = threading.Event()             # files were just read: there may be some for the AI
_scanned = threading.Event()             # the first scan is done, so the folders to file into are known


def ai_loop():
    """Reading with the AI, in a thread of its own. A file takes a model ten seconds or more, on another
    computer; while that was a step of the main loop, new files were only read from disk one batch per
    AI batch, about a minute apart."""
    _scanned.wait(1800)
    conn = db.reconnect()
    ai_retry_at = 0.0
    ai_ok = None                          # written down only when it changes: every write wakes the disk
    quiet = 0
    while True:
        worked = 0
        try:
            config.refresh(conn)
            if ai_ok is None and db.get_state(conn, "ai_ok") == "0":
                # Just started, and it was away when the last worker stopped: if it answers now, say so at
                # once, not when the first files have been read (minutes, with a big model)
                a0 = reading.ai()
                if a0 is not None and hasattr(a0, "alive") and a0.alive():
                    db.set_state(conn, "ai_ok", "1")
                    ai_ok = "1"
                else:
                    ai_ok = "0"
            if ai_ok == "0" and db.get_state(conn, "ai_check") == "1":       # "Check now" on the AI page
                db.set_state(conn, "ai_check", "0")
                ai_retry_at = 0.0
            if time.time() >= ai_retry_at:
                now_ok = ai_ok
                try:
                    a = reading.ai()
                    # While it's away (a computer that's asleep): a look every minute that costs nothing,
                    # so reading picks up within a minute of it waking instead of at the next slow try.
                    if ai_ok == "0" and a is not None and hasattr(a, "alive") and not a.alive():
                        raise reading.AIDown("still not answering")
                    worked += tasks.run("ai", reading.process_batch, conn, _folders, 5)
                    now_ok = "1"
                    if ai_ok == "0":
                        log.info("the AI is answering again")
                except reading.AIDown as e:
                    if ai_ok != "0":
                        log.warning("the AI isn't answering (%s); looking again every minute", e)
                    now_ok = "0"
                    ai_retry_at = time.time() + 60
                if now_ok != ai_ok:
                    ai_ok = now_ok
                    db.set_state(conn, "ai_ok", ai_ok)
            quiet = 0 if worked else quiet + 1
            if not worked:
                tasks.beat()
                end = time.time() + (20 if quiet < 5 else 120)
                was = db.get_state(conn, "wake") if quiet >= 5 else None
                while time.time() < end and not _ai_more.wait(min(10.0, max(0.1, end - time.time()))):
                    if (quiet >= 5 and db.get_state(conn, "wake") != was) or time.time() >= ai_retry_at > 0 and ai_ok == "0":
                        break
                _ai_more.clear()
        except Exception as e:
            log.exception("AI loop: %s", e)
            conn = db.reconnect(conn)
            ai_ok = None                  # what's written down can be another database's now: a backup that was put in its place
            time.sleep(30)


def main():
    background.lower_priority()          # pages come first; this work can wait a moment
    for attempt in range(30):
        try:
            db.init()
            break
        except Exception as e:
            log.info("waiting for database (%s)", e)
            time.sleep(2)
    conn = db.reconnect()
    try:
        scanner.look_first(conn)
        scanner.forget_libraries(conn)
        scanner.reread_new_images(conn)
        formats.unescape_book_names(conn)
        photo_details.lay_again(conn)
        extract.retry_unread(conn)
        extract.after_a_stop(conn)
    except Exception as e:
        log.warning("couldn't clear app libraries from the index: %s", e)
    keeplog.start("worker")
    tasks.start("worker")                 # what's being worked on, for the Tasks page
    threading.Thread(target=analytics_loop, name="analytics", daemon=True).start()
    threading.Thread(target=connections_loop, name="connections", daemon=True).start()
    threading.Thread(target=long_loop, name="long", daemon=True).start()
    threading.Thread(target=ai_loop, name="ai", daemon=True).start()
    threading.Thread(target=integrity.loop, name="integrity", daemon=True).start()
    last_scan = 0.0
    next_update_check = time.time() + 60
    next_retry = time.time() + 600
    quiet, typed = 0, False

    while True:
        try:
            config.refresh(conn)  # settings saved in the web UI
            if not typed:         # once a start, now that your own list of categories is known
                typed = True
                filetypes.tag_older(conn)
            requested = db.get_state(conn, "scan_requested") == "1"
            if db.get_state(conn, "compact_requested") == "1":
                with tasks.running("compact"):
                    compact.run(conn)
            # Just moved to this NAS: no scan until you've said the files are here (it would drop the rest)
            if (requested or time.time() - last_scan > config.SCAN_INTERVAL_MIN * 60) and not movein.waiting(conn):
                db.set_state(conn, "scan_requested", "0")
                db.set_state(conn, "scan_running", "1")
                with tasks.running("scan"):
                    config.refresh(conn, max_age=0)         # a folder can have got its new name a moment ago, and some settings name one
                    scanner.scan(conn)
                tasks.done("scan", 1)
                try:
                    changes.watch(conn)              # lots changed at once: ransomware, a bad sync
                except Exception as e:
                    log.warning("change watch: %s", e)
                _folders[:] = scanner.filing_folders(conn)
                _scanned.set()
                last_scan = time.time()
                db.set_state(conn, "scan_running", "0")
                db.set_state(conn, "last_scan", datetime.now(timezone.utc).isoformat())

            # daily, weekly or monthly (Settings > Updates), counted from the last check
            if time.time() >= next_update_check:
                next_update_check = time.time() + 600
                try:
                    if updates.due(conn):
                        updates.check(conn)
                except Exception as e:
                    log.info("update check failed: %s", e)

            if time.time() >= next_retry:                # failed files get another try, spaced out
                next_retry = time.time() + 3600
                if n := extract.retry_failed(conn):
                    log.info("trying %s failed files again", n)

            worked = tasks.run("read", extract.process_batch, conn)
            if worked:
                _ai_more.set()

            quiet = 0 if worked else quiet + 1
            if not worked:
                tasks.idle_wait(conn, 20, quiet)
        except Exception as e:
            log.exception("worker loop error: %s", e)
            time.sleep(30)
            conn = db.reconnect(conn)


if __name__ == "__main__":
    main()
