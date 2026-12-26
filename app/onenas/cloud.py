"""Cloud drives (Google Drive, Dropbox, OneDrive) copied onto the NAS with rclone, one way.

`rclone copy` only adds and updates files on the NAS: it never deletes anything, on the NAS or in
the cloud. Google Drive is connected read-only. Each copy lands in its own folder (default
"Cloud/<name>") and is indexed like any other folder.

Connecting: on any computer with a browser, install rclone and run
    rclone authorize "drive"      (or "dropbox", or "onedrive")
then paste the token it prints into Settings → Cloud drives. rclone refreshes the token as it
goes; OneNAS saves the refreshed one.
"""
import configparser
import contextlib
import errno
import json
import logging
import os
import re
import secrets
import subprocess
import tempfile
import time
from datetime import datetime, timezone

import psycopg
import requests
from fastapi import HTTPException
from psycopg.types.json import Jsonb

from . import config, db, organize, storage

log = logging.getLogger("onenas.cloud")

TYPES = {"drive": "Google Drive", "dropbox": "Dropbox", "onedrive": "OneDrive"}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,30}$")
COPY_FOR = 6 * 3600     # the longest one drive is copied before it's the next one's turn (all of these in seconds)
LOOK_EVERY = 30         # how often it's looked at meanwhile whether the drive is still on the list
END_WITHIN = 30         # and how long rclone may take over the files it's in the middle of when it's to end


class CloudError(Exception):
    pass


class NoRclone(CloudError):
    """The program that talks to the clouds isn't in this OneNAS."""


class Unreachable(CloudError):
    """The cloud wasn't reached: it says nothing about the drive's sign-in."""


# How rclone (a Go program) says that it didn't get as far as the cloud
OFFLINE = re.compile(r"\bdial (tcp|udp)\b|no such host|server misbehaving|i/o timeout|TLS handshake timeout|network is unreachable|connection reset|deadline exceeded")


def remotes(conn):
    row = conn.execute("SELECT value FROM settings WHERE key='cloud_remotes'").fetchone()
    return list(row["value"]) if row and isinstance(row["value"], list) else []


def save_remotes(conn, items):
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES ('cloud_remotes', %s, now()) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()", (Jsonb(items),))


@contextlib.contextmanager
def _changing(conn):
    """The list of drives to make a change in: as it is now, and nobody else's to change until it's saved. A list
    read a while ago mustn't be saved: drives may have been added and removed since."""
    with conn.transaction():
        conn.execute("SELECT 1 FROM settings WHERE key='cloud_remotes' FOR UPDATE")
        items = remotes(conn)
        yield items
        save_remotes(conn, items)


def public(r, status=None):
    return {k: r.get(k) for k in ("name", "type", "folder", "dest")} | {"label": TYPES.get(r.get("type"), r.get("type")),
                                                                         "status": (status or {}).get(r["name"])}


def parse_token(text):
    """The JSON rclone authorize prints (people often paste the surrounding lines too)."""
    m = re.search(r"\{.*\}", text, re.S) if isinstance(text, str) else None
    if not m:
        raise CloudError("Paste the token rclone printed: it starts with { and ends with }")
    try:
        tok = json.loads(m.group(0))
    except ValueError:
        raise CloudError("That token isn't valid JSON. Copy everything between ---> and <--- from rclone.")
    if not tok.get("access_token"):
        raise CloudError("That doesn't look like an rclone token (no access_token in it)")
    if not json.dumps(tok, ensure_ascii=False).isascii():      # it goes in a header, which takes plain letters only
        raise CloudError("That token has a character in it that can't be in a token. Copy it again, all of it.")
    return tok


def onedrive_ids(tok):
    """OneDrive remotes need the drive's id and type; ask Microsoft Graph for them."""
    try:
        r = requests.get("https://graph.microsoft.com/v1.0/me/drive",
                         headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=20)
    except requests.RequestException as e:
        raise CloudError(f"Couldn't reach OneDrive ({type(e).__name__})")
    if r.status_code != 200:
        raise CloudError("OneDrive refused the token. Run rclone authorize \"onedrive\" again and paste the new one.")
    j = r.json()
    return j["id"], j.get("driveType", "personal")


def _typed(body, key):
    """What was typed for this, "" for nothing. None when it isn't text: both apps send text, and anything else is refused
    with the words that a wrong one gets."""
    v = body.get(key) or ""
    return v if isinstance(v, str) else None


def add(conn, body):
    name, typ, folder, dest = (_typed(body, k) for k in ("name", "type", "folder", "dest"))
    name = (name or "").strip()
    if not NAME.match(name):
        raise CloudError("Name: letters, numbers, spaces, - and _ (up to 31)")
    if typ not in TYPES:
        raise CloudError("Pick Google Drive, Dropbox or OneDrive")
    if folder is None:
        raise CloudError("The folder in the cloud must be a path like Photos/2024, or nothing for all of it")
    _not_taken(remotes(conn), name)
    dest = organize.safe_rel(f"Cloud/{name}" if dest == "" else dest)
    if not dest:
        raise CloudError("The NAS folder must be inside your OneNAS folder")
    # Nor a folder that OneNAS or the NAS keeps for itself (the Trash, the originals of scans), a locked one or a file's
    # name: as for a phone's folder (files._into). Each copy would say it went well, with its files nowhere in OneNAS,
    # since scans pass those by, and in the Trash's folder cleared away with it. Asked when a drive is added: one that's
    # on the list goes on as it did.
    from . import files
    try:
        files._into(conn, dest)
    except HTTPException as e:
        raise CloudError(f"The NAS folder can't be {dest}. {e.detail}")
    tok = parse_token(body.get("token"))
    r = {"name": name, "type": typ, "token": tok, "folder": folder.strip().strip("/"), "dest": dest,
         "id": secrets.token_hex(4)}     # tells it from another one of its name: the token changes, and the rest can be the same
    if typ == "onedrive":
        r["drive_id"], r["drive_type"] = onedrive_ids(tok)
    with _changing(conn) as items:
        _not_taken(items, name)
        items.append(r)
        _note(conn, name, None)          # one that was removed can have had this name
    return r


def _not_taken(items, name):
    if any(r["name"].lower() == name.lower() for r in items):
        raise CloudError(f'There is already a cloud drive called "{name}"')


def remove(conn, name):
    with _changing(conn) as items:
        items[:] = [r for r in items if r["name"] != name]


def _note(conn, name, st):
    """How a drive's last copy went (None: there hasn't been one)."""
    status = json.loads(db.get_state(conn, "cloud_status") or "{}")
    status.pop(name, None)
    if st:
        status[name] = st
    db.set_state(conn, "cloud_status", json.dumps(status))


def _rid(name):
    return "r_" + re.sub(r"[^A-Za-z0-9]", "_", name)


def write_conf(items, path):
    cp = configparser.ConfigParser(interpolation=None)         # a % in a token is just a %
    for r in items:
        sec = {"type": r["type"], "token": json.dumps(r["token"])}
        if r["type"] == "drive":
            sec["scope"] = "drive.readonly"
        if r["type"] == "onedrive":
            sec["drive_id"], sec["drive_type"] = r.get("drive_id", ""), r.get("drive_type", "personal")
        cp[_rid(r["name"])] = sec
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        cp.write(f)


def _keep_refreshed(conn, path, r):
    """rclone writes a refreshed token back into its config; keep it, and change nothing else on the list: a first
    copy can run for hours, and drives are added and removed meanwhile."""
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path)
    try:
        tok = json.loads(cp[_rid(r["name"])].get("token", ""))
    except (KeyError, ValueError):
        return
    if not tok or tok == r["token"]:
        return
    with _changing(conn) as items:
        for x in items:
            if x["name"] == r["name"] and x["token"] == r["token"]:      # not one it was connected again with since
                x["token"] = tok


def _rclone(args, conf, timeout):
    """Runs rclone, for `timeout` seconds at the most. One that can take hours is given several waits, one after the other
    (_while_its_there), and is ended when there are no more of them."""
    try:
        p = subprocess.Popen(["rclone", "--config", conf, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        raise NoRclone("rclone isn't in this OneNAS yet. Update OneNAS, then test again.")
    with p:
        try:
            for wait in [timeout] if isinstance(timeout, (int, float)) else timeout:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    out, err = p.communicate(timeout=wait)
                    return subprocess.CompletedProcess(p.args, p.returncode, out.decode(errors="replace"), err.decode(errors="replace"))
            raise subprocess.TimeoutExpired(p.args, timeout, stderr=_end(p))
        finally:
            if p.returncode is None:
                p.kill()


def _at_files(p):
    """The files in the NAS's folders that rclone has open at this moment. (Linux tells; elsewhere none are known.)"""
    top, at = os.path.realpath(config.DATA_ROOT) + os.sep, []
    with contextlib.suppress(OSError):
        for n in os.listdir(f"/proc/{p.pid}/fd"):
            with contextlib.suppress(OSError):          # it has been closed since
                at.append(os.readlink(f"/proc/{p.pid}/fd/{n}"))
    return sorted(f.removeprefix(top) for f in at if f.startswith(top))


def _end(p):
    """Ends rclone before it's through, and gives what it had said by then. Between two files, if there's such a moment
    soon: the one Debian has writes a file under its own name from the start, and half of it would stay there looking like
    all of it, for good when its drive is off the list. (Newer ones tidy up what they were at when they're told to end.)"""
    until = time.time() + END_WITHIN
    while (at := _at_files(p)) and time.time() < until:
        time.sleep(0.05)
    if at:
        log.warning("cloud: ended in the middle of %s. Only a part of that is on the NAS now", ", ".join(at))
    p.terminate()
    try:
        return p.communicate(timeout=10)[1]
    except subprocess.TimeoutExpired as e:
        p.kill()
        return e.stderr


def test(conn, name):
    r = next((x for x in remotes(conn) if x["name"] == name), None)
    if not r:
        raise CloudError("No such cloud drive")
    with tempfile.TemporaryDirectory() as td:
        conf = os.path.join(td, "rclone.conf")
        write_conf([r], conf)
        try:
            res = _rclone(["lsjson", "--max-depth", "1", f"{_rid(name)}:{r['folder']}"], conf, 60)
        except subprocess.TimeoutExpired:
            raise Unreachable("No answer within a minute. The NAS may not be reaching the internet, or the cloud service is slow: try again.")
        finally:
            _keep_refreshed(conn, conf, r)
    if res.returncode:
        said = (res.stderr.strip().splitlines() or ["rclone failed"])[-1]
        raise (Unreachable if OFFLINE.search(said) else CloudError)(said[-240:])
    try:
        n = len(json.loads(res.stdout or "[]"))
    except ValueError:
        n = 0
    return f"Connected: {n} item{'s' if n != 1 else ''} in {('/' + r['folder']) if r['folder'] else 'the top folder'}"


def _on_the_list(conn, r):
    """Whether a drive is still there, and is the one it was: not another one that has got its name since."""
    return any(x["name"] == r["name"] and x.get("id") == r.get("id") for x in remotes(conn))


def _while_its_there(conn, r):
    """How long to wait for a drive's copy: a while at a time, for as long as the drive is on the list, and six hours in
    all. One that's removed, or connected again with another account, is copied no further; what came stays."""
    until = time.time() + COPY_FOR
    while (left := until - time.time()) > 0:
        yield min(left, LOOK_EVERY)
        try:
            if not _on_the_list(conn, r):
                return
        except psycopg.Error:           # the database is being restarted, which says nothing about the drive
            pass


def _into(conn, dest):
    """Writes down which folder files are being copied into, and since when; None once it's done."""
    db.set_state(conn, "cloud_into", json.dumps({"dest": dest, "since": time.time() - 1}) if dest else "")


def cut_short(conn):
    """When OneNAS was restarted in the middle of a copy, which can take hours: what had come by then is given to whom its
    folder belongs to, as at the end of any other. The next copy takes it for something that was there before."""
    try:
        at = json.loads(db.get_state(conn, "cloud_into") or "null")
    except ValueError:
        at = None
    if at:
        organize.hand_over(os.path.join(config.DATA_ROOT, at["dest"]), since=at["since"])
        _into(conn, None)


def _failed(why):
    return {"at": datetime.now(timezone.utc).isoformat(), "ok": False, "copied": 0, "error": why}


def _arrived(said):
    """How many files came, new or changed, by the line rclone writes for each. (A large one it fetches in several pieces at
    once, and calls that "Multi-thread Copied".)"""
    return len(re.findall(r": (?:Multi-thread )?(?:Copied|Updated)", said))


def sync_all(conn):
    """Copy every connected drive onto the NAS. Records a status per drive."""
    names = [r["name"] for r in remotes(conn)]
    if not names:
        return 0
    db.set_state(conn, "cloud_running", "1")
    try:
        for name in names:
            # as the list has it by now: the ones before it can take hours, and it may be gone or connected again
            r = next((x for x in remotes(conn) if x["name"] == name), None)
            if not r:
                continue
            with tempfile.TemporaryDirectory() as td:
                conf = os.path.join(td, "rclone.conf")
                write_conf([r], conf)
                dest = os.path.join(config.DATA_ROOT, r["dest"])
                t0 = time.time()
                try:
                    if why := storage.not_there(conn, r["dest"]):
                        raise OSError(errno.ENODEV, why)
                    organize.make_dirs(dest)
                    was = organize.inside(dest)
                    _into(conn, r["dest"])
                    try:
                        res = _rclone(["copy", f"{_rid(r['name'])}:{r['folder']}", dest, "--transfers", "4", "--checkers", "8",
                                       "--stats-one-line", "--stats", "0", "-v", "--drive-acknowledge-abuse"], conf, _while_its_there(conn, r))
                    finally:
                        organize.hand_over(dest, was)       # what it brought is whose the folder is, however the copy ended
                        _into(conn, None)
                    out = res.stderr
                    st = {"at": datetime.now(timezone.utc).isoformat(), "ok": res.returncode == 0, "copied": _arrived(out),
                          "seconds": round(time.time() - t0),
                          "error": None if res.returncode == 0 else (out.strip().splitlines() or ["rclone failed"])[-1][-240:]}
                except subprocess.TimeoutExpired as e:
                    # The next drive's turn, and nothing went wrong: what came is there, and the next copy goes on with the
                    # rest ("more"). Unless nothing came at all: a file that takes longer than that never gets through
                    n = _arrived((e.stderr or b"").decode(errors="replace"))
                    st = {**_failed("took longer than 6 hours"), **({"ok": True, "copied": n, "error": None, "more": True} if n else {})}
                except NoRclone as e:
                    st = _failed(str(e))
                except OSError as e:                  # one drive's folder says nothing about the next one's
                    st = _failed(f"the folder {r['dest']} couldn't be made on the NAS ({e.strerror})")
                _keep_refreshed(conn, conf, r)
            if _on_the_list(conn, r):
                _note(conn, name, st)
                log.info("cloud %s: %s", name, st)
            else:
                log.info("cloud %s: removed during its copy, so it's copied no further", name)
    finally:
        db.set_state(conn, "cloud_running", "0")
        db.set_state(conn, "cloud_last", str(int(time.time())))
    db.set_state(conn, "scan_requested", "1")      # index what arrived
    return len(names)


def due(conn):
    if not remotes(conn):
        return False
    if db.get_state(conn, "cloud_requested") == "1":
        return True
    last = int(db.get_state(conn, "cloud_last") or 0)
    return time.time() - last > config.CLOUD_INTERVAL_HOURS * 3600
