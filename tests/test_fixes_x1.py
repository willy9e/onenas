"""Fixes to the backup service, restoring a backup and Move to another NAS: a restore or its undo that fails or is
cut short while two databases change places leaves OneNAS as it was, or says that it's in place, and loses none of
the copies that are kept; and when two folders had a file of the same name, the tags stay that belong to the one
that's really there."""
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from conftest import ROOT, TEST_PASSWORD, client, reset_db
from test_backups import _env, _run
from test_fixes_t3 import nas  # noqa: F401  (nas is a fixture: a small OneNAS database, and backup/backup.sh working on it)

NAS = "/tmp/nas2"
SCRIPT = os.path.join(ROOT, "backup", "backup.sh")


@pytest.fixture()
def cl():
    reset_db()
    shutil.rmtree(f"{NAS}/X1", ignore_errors=True)
    os.makedirs(f"{NAS}/X1")
    yield client(addons=())
    shutil.rmtree(f"{NAS}/X1", ignore_errors=True)


# ---------------------------------------------------------------- two databases change places (backup/backup.sh)
@contextlib.contextmanager
def _meddled(nas, tmp_path, what, which="ALLOW_CONNECTIONS false"):
    """The script's psql is another one for a while: `what` (a piece of shell) happens to the statements that change
    the two databases' places (or to others: those with `which` in them), which are in $sql then. Whatever else the
    script asks goes to the real psql."""
    bin_ = tmp_path / "meddled"
    bin_.mkdir(exist_ok=True)
    (bin_ / "psql").write_text(f"""#!/bin/sh
real() {{ "{shutil.which("psql")}" "$@"; }}
case "$*" in *"tc "*|*"Ac "*) real "$@"; exit ;; esac       # asked with -c: nothing comes on stdin
sql=$(cat)
case "$sql" in *"{which}"*) {what} ;; esac
printf '%s\\n' "$sql" | real "$@"
""")
    (bin_ / "psql").chmod(0o755)
    nas.env["PATH"] = f"{bin_}:{os.environ['PATH']}"
    try:
        yield
    finally:
        nas.env["PATH"] = os.environ["PATH"]


@contextlib.contextmanager
def _somebody_stays(nas, tmp_path):
    """Somebody is in OneNAS's database and isn't out in time, as when the disk is too busy: what the script does to
    end the connections has no effect."""
    held = subprocess.Popen(["psql", "-d", nas.db, "-qAtc", "SELECT pg_sleep(300)"], env=nas.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while nas.sql(f"SELECT count(*) FROM pg_stat_activity WHERE datname = '{nas.db}' AND query LIKE 'SELECT pg_sleep%'", "postgres") == "0":
            assert held.poll() is None
            time.sleep(0.1)
        with _meddled(nas, tmp_path, "sql=$(printf '%s\\n' \"$sql\" | grep -v pg_terminate_backend)"):
            yield
    finally:
        held.kill()
        held.wait()


def _rows(nas, db):
    """What's in one of the databases, told by its files: "" when there's no such database."""
    if nas.sql(f"SELECT 1 FROM pg_database WHERE datname = '{db}'", "postgres") != "1":
        return ""
    return nas.sql("SELECT string_agg(path, '' ORDER BY id) FROM items", db)


def _both(nas):
    """What OneNAS has now, and what's kept to go back to."""
    return _rows(nas, nas.db), _rows(nas, f"{nas.db}_before_restore")


def _cut_short(nas, tmp_path, ask, n):
    """The first n of those statements are carried out, and then there's nothing left of the script. How many there are."""
    asked = tmp_path / "sql"
    with _meddled(nas, tmp_path, f"printf '%s\\n' \"$sql\" > {asked}; head -n {n} {asked} | real \"$@\"; kill -9 $PPID; exit 1"):
        (nas.st / "restore-request").write_text(ask)
        assert subprocess.run(["sh", SCRIPT], env=nas.env, capture_output=True, timeout=300).returncode != 0
    return len(asked.read_text().splitlines())


def test_going_back_can_be_tried_again_when_it_failed(nas, tmp_path):
    nas.add("d")
    assert nas.script(nas.dump)[0]["state"] == "swapped" and _both(nas) == ("abc", "abcd")
    with _somebody_stays(nas, tmp_path):
        said, _ = nas.script("undo")
    assert said["state"] == "failed" and "Couldn't go back" in said["message"] and "being accessed by other users" in said["message"], said
    assert "nothing was changed" in said["message"] and _both(nas) == ("abc", "abcd")          # and it's still there to go back to
    said, _ = nas.script("undo")
    assert (said["state"], said["message"]) == ("swapped", "Back to how it was before the restore"), said
    assert _both(nas) == ("abcd", "abc")


def test_a_restore_that_failed_leaves_the_one_kept_before_it(nas, tmp_path):
    """The page says that nothing was changed, and that's so for what the last restore left to go back to as well."""
    nas.add("d")
    assert nas.script(nas.dump)[0]["state"] == "swapped"
    nas.add("e")
    with _somebody_stays(nas, tmp_path):
        said, _ = nas.script(nas.dump)
    assert said["state"] == "failed" and "nothing was changed" in said["message"] and "being accessed by other users" in said["message"], said
    assert _both(nas) == ("abce", "abcd")
    assert nas.script("undo")[0]["state"] == "swapped" and _both(nas) == ("abcd", "abce")


def test_cut_short_anywhere_the_databases_are_as_they_were_or_have_changed_places(nas, tmp_path):
    """The power goes, or the service is stopped, after any of the statements that change their places."""
    nas.add("d")
    assert nas.script(nas.dump)[0]["state"] == "swapped"
    nas.add("e")
    for ask, step in ((nas.dump, 1), ("undo", 4)):          # the same statements for both, so every fourth will do for the other
        n, whole, was = 0, 1, _both(nas)
        assert all(was)
        while n < whole:
            n += step
            whole = _cut_short(nas, tmp_path, ask, n)
            assert json.loads((nas.st / "restore-status.json").read_text())["state"] == "running"
            said, _ = nas.script()                          # the service starts again
            now = _both(nas)
            if now == was:
                assert said["state"] == "failed" and "nothing was changed" in said["message"], (ask, n, said)
            else:
                assert now == (was[1] if ask == "undo" else "abc", was[0]), (ask, n, now)
                assert said["state"] == "swapped", (ask, n, said)
        assert now != was, "with all of them carried out the two have changed places"


def test_cut_short_by_a_power_cut_it_waits_for_the_database(nas, tmp_path):
    """After one, this service can be there before the database is: nothing is settled then, and it goes on asking."""
    nas.add("d")
    n = 1 + [i for i, line in enumerate(open(SCRIPT, encoding="utf-8").read().split(" <<SQL\n")[1].splitlines()) if "ALLOW_CONNECTIONS false" in line][0]
    _cut_short(nas, tmp_path, nas.dump, n)
    calls = tmp_path / "calls"
    calls.write_text("")
    bin_ = tmp_path / "starting"
    bin_.mkdir()
    (bin_ / "psql").write_text(f"""#!/bin/sh
echo . >> {calls}
[ "$(wc -l < {calls})" -gt 1 ] || {{ echo 'psql: error: FATAL:  the database system is starting up' >&2; exit 2; }}
exec "{shutil.which("psql")}" "$@"
""")
    (bin_ / "psql").chmod(0o755)
    status = lambda: json.loads((nas.st / "restore-status.json").read_text())
    p = subprocess.Popen(["sh", SCRIPT], env={**nas.env, "PATH": f"{bin_}:{os.environ['PATH']}", "ONCE": ""}, start_new_session=True)
    try:
        while not calls.read_text():
            time.sleep(0.05)
        time.sleep(0.5)
        assert status()["state"] == "running"
        end = time.time() + 60
        while status()["state"] == "running":
            assert p.poll() is None and time.time() < end
            time.sleep(0.2)
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    assert status()["state"] == "failed" and "nothing was changed" in status()["message"], status()
    assert _both(nas) == ("abcd", "")


def test_when_the_database_doesnt_answer_for_a_moment_what_is_said_is_so(nas, tmp_path):
    """Whether the two changed places is told by the new one's number. Where that couldn't be had they did, and the page
    said that nothing was changed: a second try then threw away what was kept from before the first."""
    nas.add("d")
    asked, bin_ = tmp_path / "asked", tmp_path / "busy"
    bin_.mkdir()
    (bin_ / "psql").write_text(f"""#!/bin/sh
case "$*" in *"SELECT oid FROM pg_database WHERE datname = '{nas.db}_"*) echo . >> {asked}
  [ "$(wc -l < {asked})" -ne $FAILS ] || {{ echo 'psql: error: FATAL:  the database system is in recovery mode' >&2; exit 2; }} ;; esac
exec "{shutil.which("psql")}" "$@"
""")
    (bin_ / "psql").chmod(0o755)
    usual = {**nas.env}
    for ask, fails in ((nas.dump, 1), ("undo", 1), ("undo", 2)):        # going back asks for it once more, to see whether there's anything to go back to
        if ask == "undo" and not _both(nas)[1]:
            assert nas.script(nas.dump)[0]["state"] == "swapped"
        asked.write_text("")
        was = _both(nas)
        nas.env.update(PATH=f"{bin_}:{os.environ['PATH']}", FAILS=str(fails))
        said, _ = nas.script(ask)
        nas.env = {**usual}
        assert len(asked.read_text()) >= 2 * fails and _both(nas) == was, (ask, fails, said)
        assert said["state"] == "failed" and "nothing was changed" in said["message"], (ask, fails, said)
        assert not (nas.st / "restore-swap").exists()


def test_a_name_that_cant_be_given_back_yet_is_given_back_later(nas, tmp_path):
    """OneNAS's database is without its name, as an older version left it, and somebody is in it: that was tried once,
    and never again."""
    pg = lambda q: nas.sql(q, "postgres")
    name, before, _ = nas.names
    pg(f'ALTER DATABASE "{name}" RENAME TO "{before}"')
    (nas.st / "restore-status.json").write_text('{"state":"running","message":"Changing places","items":3,"at":"2026-12-01T03:00:00Z"}')
    held = subprocess.Popen(["psql", "-d", before, "-qAtc", "SELECT pg_sleep(300)"], env=nas.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while pg(f"SELECT count(*) FROM pg_stat_activity WHERE datname = '{before}'") == "0":
            assert held.poll() is None
            time.sleep(0.1)
        nas.script()
        assert _both(nas) == ("", "abc")
    finally:                                # ended by Postgres: it would go on sleeping when only the one who asked is gone
        pg(f"SELECT pg_terminate_backend(pid, 60000) FROM pg_stat_activity WHERE datname = '{before}'")
        held.kill()
        held.wait()
    nas.script()
    assert _both(nas) == ("abc", "")


def test_with_no_database_at_all_it_says_so(nas):
    """There's none that could have the name back, so there's nothing to wait for. It went on "changing places" for ever."""
    nas.sql(f'DROP DATABASE "{nas.db}" WITH (FORCE)', "postgres")
    said, _ = nas.script(nas.dump)
    assert said["state"] == "failed" and "nothing was changed" in said["message"] and "does not exist" in said["message"], said
    assert not (nas.st / "restore-swap").exists() and _both(nas) == ("", "")


def test_a_backup_that_cant_be_told_to_wait_for_the_files_isnt_put_in_place(nas, tmp_path):
    """A restored OneNAS doesn't scan before it's said that the files are here too. That's written into it just before
    the two change places. When it couldn't be, they did so all the same, and OneNAS would have scanned at once and
    forgotten every file that isn't here yet, with its tags."""
    nas.add("d")
    with _meddled(nas, tmp_path, "echo 'psql: error: FATAL:  the database system is in recovery mode' >&2; exit 2", "'move_waiting'"):
        said, _ = nas.script(nas.dump)
    assert said["state"] == "failed" and "nothing was changed" in said["message"] and "in recovery mode" in said["message"], said
    assert _both(nas) == ("abcd", "")
    assert nas.sql(f"SELECT count(*) FROM pg_database WHERE datname = '{nas.names[2]}'", "postgres") == "0"


def test_what_an_older_version_left_in_the_middle_is_put_right(nas):
    """It changed the names one by one. Stopped in between, it left OneNAS's database closed, or without its name."""
    pg = lambda q: nas.sql(q, "postgres")
    name, before, new = nas.names
    left = lambda doing: (nas.st / "restore-status.json").write_text('{"state":"running","message":"%s","items":3,"at":"2026-12-01T03:00:00Z"}' % doing)
    nas.add("d")
    pg(f'CREATE DATABASE "{new}"')
    pg(f'ALTER DATABASE "{name}" WITH ALLOW_CONNECTIONS false')
    left("Changing places")
    said, _ = nas.script()
    assert said["state"] == "failed" and "interrupted" in said["message"] and _both(nas) == ("abcd", "")
    assert pg(f"SELECT count(*) FROM pg_database WHERE datname = '{new}'") == "0"              # half restored: nobody needs it any more
    pg(f'CREATE DATABASE "{new}"')
    pg(f'ALTER DATABASE "{name}" WITH ALLOW_CONNECTIONS false')
    pg(f'ALTER DATABASE "{name}" RENAME TO "{before}"')
    left("Changing places")
    nas.script()
    assert _both(nas) == ("abcd", "")
    # going back gave the one that was kept another name first
    assert nas.script(nas.dump)[0]["state"] == "swapped" and _both(nas) == ("abc", "abcd")
    pg(f'ALTER DATABASE "{before}" RENAME TO "{new}"')
    pg(f'ALTER DATABASE "{name}" WITH ALLOW_CONNECTIONS false')
    pg(f'ALTER DATABASE "{name}" RENAME TO "{before}"')
    left("Putting back what was here before")
    said, _ = nas.script()
    assert said["state"] == "failed" and "interrupted" in said["message"] and _both(nas) == ("abc", "abcd")
    # a note that can't be read doesn't keep the service from starting
    left("Changing places")
    (nas.st / "restore-swap").write_text("")
    said, _ = nas.script()
    assert said["state"] == "failed" and "nothing was changed" in said["message"] and _both(nas) == ("abc", "abcd")
    assert not (nas.st / "restore-swap").exists()


def test_what_an_older_version_couldnt_go_back_to_is_still_there(nas):
    """It had given what was kept the name of a restore that's under way, and left it there: the next one threw it away."""
    pg = lambda q: nas.sql(q, "postgres")
    name, before, new = nas.names
    nas.add("d")
    assert nas.script(nas.dump)[0]["state"] == "swapped"
    pg(f'ALTER DATABASE "{before}" RENAME TO "{new}"')
    said = '{"state":"failed","message":"Couldn\'t go back: ERROR:  database %s is being accessed by other users","items":0,"at":"2026-12-01T03:00:00Z"}' % name
    for _ in range(2):                      # it's still what is said when the service starts another time
        (nas.st / "restore-status.json").write_text(said)
        nas.script()
        assert _both(nas) == ("abc", "abcd") and (nas.st / "restore-status.json").read_text() == said
    assert nas.script("undo")[0]["state"] == "swapped" and _both(nas) == ("abcd", "abc")


def test_nor_is_it_thrown_away_when_the_disk_is_full(nas):
    """Its name is given back by way of a note. With no room for that on the disk an empty one was left, which stands for
    a restore that was cut short: what had been restored so far is thrown away then, and here that was what was kept."""
    name, before, new = nas.names
    nas.add("d")
    assert nas.script(nas.dump)[0]["state"] == "swapped"
    nas.sql(f'ALTER DATABASE "{before}" RENAME TO "{new}"', "postgres")
    (nas.st / "restore-status.json").write_text(
        '{"state":"failed","message":"Couldn\'t go back: ERROR:  could not write to file: No space left on device","items":0,"at":"2026-12-01T03:00:00Z"}')
    # Not a byte goes into a file any more, which is what a full disk comes to. In dash, the sh on the NAS: some others
    # put what the script says to the database in a file first, and then get no further.
    subprocess.run(["sh", "-c", """trap "" XFSZ; ulimit -f 0; exec "$0" "$1" """, shutil.which("dash") or "sh", SCRIPT], env=nas.env, capture_output=True, timeout=60)
    nas.script()
    assert _both(nas) == ("abc", "abcd")


@contextlib.contextmanager
def _gone(nas, tmp_path, *tools):
    """These of the database's tools don't reach it for a while: it has just run out of memory, and comes back by itself."""
    bin_ = tmp_path / "gone"
    bin_.mkdir()
    for tool in tools:
        (bin_ / tool).write_text(f"#!/bin/sh\necho '{tool}: error: server closed the connection unexpectedly' >&2\nexit 1\n")
        (bin_ / tool).chmod(0o755)
    usual = nas.env["PATH"]
    nas.env["PATH"] = f"{bin_}:{usual}"
    try:
        yield
    finally:
        nas.env["PATH"] = usual


def test_what_was_restored_until_the_database_went_away_is_cleared_when_its_back(nas, tmp_path):
    """Postgres ran out of memory in the middle of a restore: it couldn't be asked to remove the half of it either, and
    that stayed, up to the size of all that OneNAS knows."""
    nas.add("d")
    with _gone(nas, tmp_path, "pg_restore", "dropdb"):
        said, _ = nas.script(nas.dump)
    assert said["state"] == "failed" and "didn't restore, so nothing was changed: pg_restore: error: server closed" in said["message"], said
    half = lambda: nas.sql(f"SELECT count(*) FROM pg_database WHERE datname = '{nas.names[2]}'", "postgres")
    assert half() == "1"
    assert nas.script()[0] == said and half() == "0" and _both(nas) == ("abcd", "")           # its next turn, and what was said stands
    assert not (nas.st / "restore-swap").exists()


def test_what_had_been_kept_until_a_restore_is_cleared_when_the_database_is_back(nas, tmp_path):
    """And when it went away just after the two had changed places, what the restore before had kept stayed, beside what
    this one keeps."""
    nas.add("d")
    assert nas.script(nas.dump)[0]["state"] == "swapped"
    nas.add("e")
    with _gone(nas, tmp_path, "dropdb"):
        said, _ = nas.script(nas.dump)
    assert said["state"] == "swapped" and _both(nas) == ("abc", "abce"), said
    assert _rows(nas, f"{nas.db}_older") == "abcd"
    try:
        assert nas.script()[0] == said and _rows(nas, f"{nas.db}_older") == "" and _both(nas) == ("abc", "abce")
        assert not (nas.st / "restore-swap").exists()
    finally:
        nas.sql(f'DROP DATABASE IF EXISTS "{nas.db}_older" WITH (FORCE)', "postgres")


def test_a_restore_asked_for_long_ago_isnt_carried_out_when_the_service_comes_back(nas):
    """Asked for just as the backup service stopped, and it was started again days later: OneNAS has gone on meanwhile."""
    asked = nas.st / "restore-request"
    for ask in (nas.dump, "undo"):
        nas.add("d")
        was = _both(nas)
        (nas.st / "restore-status.json").write_text('{"state":"running","message":"Waiting for the backup service","at":"2026-12-01T03:00:00Z"}')
        asked.write_text(ask)
        os.utime(asked, (time.time() - 3600,) * 2)
        said, _ = nas.script()
        assert said["state"] == "failed" and "nothing was changed" in said["message"] and "wasn't running" in said["message"], said
        assert not asked.exists() and _both(nas) == was
        # one from just before a restart is
        said, _ = nas.script(ask)
        assert said["state"] == "swapped" and _both(nas)[1] == was[0], said


def test_restoring_by_hand_as_the_readme_says_gives_no_number_out_twice(nas, tmp_path):
    """Its own commands, typed on the NAS: they put the numbers back to the backup's day, so new files got those that
    others had, with their thumbnails."""
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        (by_hand,) = [block for block in re.findall(r"```bash\n(.*?)```", f.read(), re.S) if "onenas-2026-12-20_0300.dump" in block]
    there, bin_ = tmp_path / "onenas", tmp_path / "typed"
    there.mkdir()
    bin_.mkdir()
    (there / "backups").symlink_to(nas.out)
    (there / "state").symlink_to(nas.st)
    (bin_ / "sudo").write_text('#!/bin/sh\nexec "$@"\n')
    # docker compose exec -T db COMMAND runs it beside the database; the rest starts and stops what isn't here
    (bin_ / "docker").write_text('#!/bin/sh\n[ "$2" = exec ] || exit 0\nshift 4\nPOSTGRES_USER=$PGUSER POSTGRES_DB=$PGDATABASE exec "$@"\n')
    for name in ("sudo", "docker"):
        (bin_ / name).chmod(0o755)
    given = nas.add("d", "e")
    subprocess.run(["sh", "-ec", by_hand.replace("/volume1/docker/onenas", str(there)).replace("onenas-2026-12-20_0300.dump", nas.dump)],
                   env={**nas.env, "PATH": f"{bin_}:{os.environ['PATH']}"}, check=True, capture_output=True, timeout=120)
    said, _ = nas.script()                      # what the backup service does within seconds
    assert _rows(nas, nas.db) == "abc"
    assert nas.add("f")[0] > max(given)
    assert said["state"] == "swapped" and _both(nas) == ("abcf", "abcde")      # and what was there is kept, as from the page


# ---------------------------------------------------------------- the backups themselves (backup/backup.sh)
def test_with_puid_the_backups_belong_to_the_user_that_onenas_runs_as(tmp_path):
    """The service runs as root and the pages as PUID: they listed the backups, but couldn't open one to send it
    off-site or to hand it out for a new NAS."""
    given, out = tmp_path / "given", tmp_path / "out"
    env = _env(tmp_path, PUID="1026", PGID="100")
    (tmp_path / "bin" / "chown").write_text(f'#!/bin/sh\nfor f; do echo "$f"; done >> {given}\n')       # only root can give a file away
    (tmp_path / "bin" / "chown").chmod(0o755)
    (tmp_path / "st").mkdir()
    (tmp_path / "st" / "onenas-settings.json").write_text("{}")
    dump = _run(env)["file"]
    asked = given.read_text().splitlines()
    assert "1026:100" in asked and {f"{out}/{dump[:-5]}.{end}" for end in ("dump", "env", "settings.json")} <= set(asked), asked
    assert {oct(p.stat().st_mode & 0o777) for p in out.iterdir()} == {"0o600"}                      # still nobody else's
    # and the ones from before this, or from before PUID was set, as soon as the service starts
    given.unlink()
    (out / "onenas-2026-01-01_0300.dump").write_text("x")
    (out / "somebody's own.txt").write_text("x")
    _run(env)
    asked = given.read_text().splitlines()
    assert f"{out}/onenas-2026-01-01_0300.dump" in asked and "1026:100" in asked and not [a for a in asked if "own.txt" in a], asked
    # without PUID they stay root's, as the pages are
    given.unlink()
    (tmp_path / "st" / "backup-request").write_text("now")
    _run({**env, "PUID": "", "PGID": ""})
    assert not given.exists()
    # PUID and PGID are in .env, and the service has to be told
    with open(os.path.join(ROOT, "docker-compose.yml"), encoding="utf-8") as f:
        told = yaml.safe_load(f)["services"]["backup"]["environment"]
    assert (told["PUID"], told["PGID"]) == ("${PUID:-}", "${PGID:-}")


def test_with_puid_what_an_older_version_said_can_be_read_after_an_update(tmp_path):
    """It was root's alone, and only written anew by the next backup, or the next check, up to a month later: until then
    the page said that no backup had been checked, also when the last check had failed."""
    env, st = _env(tmp_path), tmp_path / "st"
    st.mkdir()
    said = [st / name for name in ("backup-status.json", "backup-verify.json", "restore-status.json")]
    for f in said:
        f.write_text('{"state":"failed","ok":false}')
        f.chmod(0o600)
    (st / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))            # none is due
    for _ in range(2):
        subprocess.run(["sh", SCRIPT], env=env, check=True, capture_output=True, timeout=30)
        assert {f.name: oct(f.stat().st_mode & 0o777) for f in said if f.exists()} == {f.name: "0o644" for f in said if f.exists()}
        (st / "backup-verify.json").unlink(missing_ok=True)                   # and one that isn't there keeps nothing from the others
        said[0].chmod(0o600)


def test_why_it_failed_can_be_read_whatever_postgres_said(tmp_path, monkeypatch):
    """There was a tab in it, or its end began in the middle of a letter. The pages couldn't read the file then, and
    said nothing of a backup, a check (which sends an alert) or a restore that had failed."""
    from onenas import backups, movein
    st, out, says = tmp_path / "st", tmp_path / "out", tmp_path / "says"
    monkeypatch.setattr(backups, "STATE_DIR", str(st))
    env = _env(tmp_path, PGDATABASE="onenas_x1")
    for tool in ("pg_dump", "createdb", "dropdb", "psql"):
        (tmp_path / "bin" / tool).write_text(f"#!/bin/sh\ncat {says} >&2\nexit 1\n")
        (tmp_path / "bin" / tool).chmod(0o755)
    for d in (st, out):
        d.mkdir()
    (out / "onenas-2026-01-01_0300.dump").write_text("x")
    tab = 'error: connection to server at "db" (172.20.0.2), port 5432 failed: Connection refused\n\tIs the server running on that host?\n'
    half = 'ERROR:  could not create unique index "items_path_key"\nDETAIL:  Key (path)=(Fotos/%s/a.jpg) is duplicated.\n' % ("ö" * 95)
    assert half.encode()[-200] & 0xC0 == 0x80                   # the last 200 of it are told, and there they begin with half an ö
    for text, told in ((tab, "Connection refused  Is the server running on that host?"), (half, "öö/a.jpg) is duplicated.")):
        says.write_text(text, encoding="utf-8")
        for ask in ("backup-request", "verify-request", "restore-request"):
            (st / ask).write_text("onenas-2026-01-01_0300.dump")
        subprocess.run(["sh", SCRIPT], env=env, check=True, capture_output=True, timeout=30)
        now = backups.info()
        for said, key, how in ((now["status"], "state", "failed"), (now["verify"], "ok", False), (movein.status(), "state", "failed")):
            assert said and said[key] == how and told in said["message"], (key, said)


def test_a_backup_cut_short_leaves_nothing_in_the_backup_folder(tmp_path):
    """The power goes while the database is written out: what there was of it, up to a whole backup's size, stayed for good."""
    out = tmp_path / "out"
    env = _env(tmp_path)
    whole = (tmp_path / "bin" / "pg_dump").read_text()
    (tmp_path / "bin" / "pg_dump").write_text('#!/bin/sh\nwhile [ $# -gt 1 ]; do [ "$1" = -f ] && echo half > "$2"; shift; done\nexec sleep 60\n')
    p = subprocess.Popen(["sh", SCRIPT], env=env, start_new_session=True)
    end = time.time() + 20
    while not list(out.glob(".onenas-*.part")) or not list(out.glob(".onenas-*.part"))[0].stat().st_size:
        assert p.poll() is None and time.time() < end
        time.sleep(0.05)
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    mine = {"notes.dump.part", ".onenas-mine.dump.part", "photos"}            # a person's own, in the same folder
    for name in mine:
        (out / name).write_text("x")
    (tmp_path / "st" / "backup-last-day").write_text(time.strftime("%Y-%m-%d"))
    subprocess.run(["sh", SCRIPT], env=env, check=True, timeout=30)           # the service starts again, and none is due
    assert {p.name for p in out.iterdir()} == mine
    (tmp_path / "bin" / "pg_dump").write_text(whole)
    (tmp_path / "st" / "backup-last-day").unlink()
    dump = _run(env)["file"]
    assert {p.name for p in out.iterdir()} == mine | {dump, dump.replace(".dump", ".env")}


# ---------------------------------------------------------------- Move to another NAS (movein.py)
THEN = datetime(2024, 5, 1, 12, 0, tzinfo=timezone.utc)
LATER = THEN + timedelta(days=30)


def _on_disk(rel, size, at=LATER):
    os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
    with open(f"{NAS}/{rel}", "wb") as f:
        f.write(b"x" * size)
    os.utime(f"{NAS}/{rel}", (at.timestamp(), at.timestamp()))


def _known(rel, size, at, tag):
    """A file as the backup knew it."""
    from onenas import db
    with db.connect() as c:
        db.set_state(c, "move_waiting", "1")
        return c.execute("INSERT INTO items (path, name, ext, size, mtime, tags, status) VALUES (%s, %s, 'jpg', %s, %s, %s, 'done') RETURNING id",
                         (rel, os.path.basename(rel), size, at, [tag])).fetchone()["id"]


def _index():
    from onenas import db
    with db.connect() as c:
        return {r["path"]: (r["id"], r["tags"]) for r in c.execute("SELECT id, path, tags FROM items").fetchall()}


def test_of_two_files_with_one_name_the_one_thats_here_keeps_its_tags(cl):
    """Photos is now Pictures, and the old NAS had a file of the same name in both."""
    from onenas import db, scanner
    names = {   # Photos had, Pictures had, on this NAS there's, whose it is
        "photos size": ((3, THEN), (5, LATER), (3, LATER), "Photos"),
        "pictures size": ((3, THEN), (5, LATER), (5, THEN), "Pictures"),
        "photos time": ((4, THEN), (4, LATER), (4, THEN + timedelta(seconds=1)), "Photos"),           # some disks only know every other second
        "pictures time": ((4, THEN), (4, LATER), (4, LATER), "Pictures"),
        # what's there doesn't tell: the one that was there already stays, as it always did
        "changed since": ((3, THEN), (5, LATER), (9, LATER), "Pictures"),
        "not here yet": ((3, THEN), (5, LATER), None, "Pictures"),
        "the same in both": ((3, THEN), (3, THEN), (3, THEN), "Pictures"),
        "photos only": ((3, THEN), None, (3, THEN), "Photos"),
        "pictures only": (None, (5, LATER), (5, LATER), "Pictures")}
    ids = {}
    for name, (photos, pictures, here, _) in names.items():
        for folder, had in (("Photos", photos), ("Pictures", pictures)):
            if had:
                ids[folder, name] = _known(f"X1/{folder}/{name}.jpg", *had, folder)
        if here:
            _on_disk(f"X1/Pictures/{name}.jpg", *here)
    with db.connect() as c:
        album = c.execute("INSERT INTO albums (name, owner) VALUES ('Best', 'owner') RETURNING id").fetchone()["id"]
        c.execute("INSERT INTO album_items (album_id, item_id) VALUES (%s, %s)", (album, ids["Photos", "photos size"]))
    r = cl.post("/api/move/folder", json={"from": "X1/Photos", "to": "X1/Pictures"})
    assert r.status_code == 200, r.text
    want = {f"X1/Pictures/{name}.jpg": (ids[whose, name], [whose]) for name, (*_, whose) in names.items()}
    assert _index() == want
    with db.connect() as c:
        assert [i["item_id"] for i in c.execute("SELECT item_id FROM album_items").fetchall()] == [ids["Photos", "photos size"]]
        scanner.scan(c, "X1")                           # and the scan that follows leaves them their tags
    want.pop("X1/Pictures/not here yet.jpg")
    assert _index() == want


def test_of_two_folders_that_are_now_one_each_file_keeps_its_tags(cl):
    from onenas import db
    _on_disk("X1/All/a.jpg", 3)
    _on_disk("X1/All/b.jpg", 5)
    for order in (("One", "Two"), ("Two", "One")):
        with db.connect() as c:
            c.execute("DELETE FROM items")
        ids = {(folder, name): _known(f"X1/{folder}/{name}.jpg", size, THEN, folder) for folder, size in (("One", 3), ("Two", 5)) for name in ("a", "b")}
        r = cl.post("/api/move/folder", json={"pairs": [{"from": f"X1/{folder}", "to": "X1/All"} for folder in order]})
        assert r.status_code == 200, r.text
        assert _index() == {"X1/All/a.jpg": (ids["One", "a"], ["One"]), "X1/All/b.jpg": (ids["Two", "b"], ["Two"])}


@pytest.fixture()
def passed_by(cl, monkeypatch):
    """Folders on this NAS that scans never go into, each with the file a.jpg in it."""
    from onenas import config, db
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", ["X1 left out"])
    with db.connect() as c:
        db.set_state(c, "locked_folders", json.dumps(["X1 locked"]))
        db.set_state(c, "drives_removed", json.dumps(["X1 volume"]))
    top = ["X1 left out", "X1 locked", "X1 volume", "X1 Library.photoslibrary", "X1 link"]
    rels = [*top, "_to_delete/X1", "_originals/X1", "X1 left out/inside", "X1 link/inside", "X1/docker", "X1/node_modules/deep", "X1/@eaDir"]
    for rel in rels:
        if rel == "X1 link":
            os.makedirs(f"{NAS}/X1/real")
            os.symlink("X1/real", f"{NAS}/{rel}")
        _on_disk(f"{rel}/a.jpg", 3, THEN)
    yield rels
    os.unlink(f"{NAS}/X1 link")
    for rel in ("X1 left out", "X1 locked", "X1 volume", "X1 Library.photoslibrary", "_to_delete/X1", "_originals/X1"):
        shutil.rmtree(f"{NAS}/{rel}")


def test_a_folder_that_scans_pass_by_isnt_where_the_files_are_now(cl, passed_by):
    """The Trash and the like were in the list to choose from, and the next scan forgot the files that were said to be there."""
    from onenas import db, scanner
    ids = {"X1/Photos/a.jpg": (_known("X1/Photos/a.jpg", 3, THEN, "mine"), ["mine"])}
    with db.connect() as c:
        known = {os.path.relpath(full, NAS) for full, _ in scanner.walk(NAS, {"X1 left out", "X1 locked", "X1 volume"})}
        assert not [rel for rel in passed_by if f"{rel}/a.jpg" in known]
    here = cl.get("/api/move").json()["here"]
    assert "X1" in here and not {rel.split("/")[0] for rel in passed_by if not rel.startswith("X1/")} & set(here), here
    for rel in passed_by:
        for body in ({"from": "X1/Photos", "to": rel}, {"pairs": [{"from": "X1/Photos", "to": rel}]}):
            r = cl.post("/api/move/folder", json=body)
            assert r.status_code == 400 and f"doesn't look in {rel}," in r.json()["detail"], (rel, r.text)
        assert _index() == ids
    _on_disk("X1/Pictures/a.jpg", 3, THEN)
    assert cl.post("/api/move/folder", json={"from": "X1/Photos", "to": "X1/Pictures"}).status_code == 200


def test_files_behind_a_link_dont_count_as_here(cl, passed_by):
    """A scan doesn't follow links, so it would forget the files behind one, and "They're here" said they were."""
    _known("X1 link/a.jpg", 3, THEN, "mine")
    d = cl.get("/api/move").json()
    assert d["folders"] == [{"folder": "X1 link", "files": 1, "found": 0}] and d["found"] == 0, d
    assert cl.post("/api/move/ready", json={}).status_code == 409


def _page(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def test_the_way_back_is_there_for_as_long_as_the_copy_is(cl, tmp_path, monkeypatch):
    """A restore worked and the next one didn't: what the first had kept was still there, and the link to it was gone."""
    import psycopg

    from onenas import backups, config
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    said = lambda state, message: (tmp_path / "restore-status.json").write_text(json.dumps({"state": state, "message": message, "items": 0, "at": "2026-12-01T03:00:00Z"}))
    said("failed", "The backup file isn't there.")
    assert cl.get("/api/move").json()["kept"] is False
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as pg:
        kept = f'"{pg.info.dbname}_before_restore"'
        pg.execute(f"DROP DATABASE IF EXISTS {kept}")
        pg.execute(f"CREATE DATABASE {kept}")
        try:
            for state, message in (("failed", "The backup file isn't there."), ("done", "Restored")):
                said(state, message)
                d = cl.get("/api/move").json()
                assert d["kept"] is True and d["status"]["state"] == state, d
        finally:
            pg.execute(f"DROP DATABASE {kept}")
    assert cl.get("/api/move").json()["kept"] is False
    # and the page goes by that, not by how the last one ended
    js = _page("movein.ts")
    assert "${d.kept && !busy ? " in js[:js.index('data-act="mvUndo"')].splitlines()[-1]


def test_the_page_goes_on_asking_how_a_restore_ends():
    """OneNAS doesn't answer while two databases change places. What the page showed then had another name than the one
    it looks for, so it stopped asking: why the restore had failed wasn't said, nor was the way back there."""
    js = _page("movein.ts")
    drawn = re.findall(r"return `<div ([^>]*)>", js[js.index("export function moveHTML("):js.index("async function redraw(")])
    assert len(drawn) == 2 and all('id="mvbox"' in d for d in drawn), drawn
    assert '(mv === null && $maybe("#mvbox"))) timer = setTimeout(redraw' in js


def test_no_answer_isnt_taken_for_no_files():
    """When the NAS didn't answer just as "They're here" was pressed, the page asked "Only about undefined% of the files
    are here. Go on?", and yes sent `anyway`: every file that isn't here is forgotten then, with its tags."""
    js = _page("movein.ts")
    ready = js[js.index("mvReady:"):js.index("} satisfies Actions")]
    # asked for in a way that stops everything after it when there's no answer (loadMove() makes nothing of it, and goes on)
    look = ready.index('mv = await api<MoveState>("/api/move"); const low = mv.waiting && mv.found < 95;')
    assert look < ready.index("if (low && !confirm(") < ready.index('"/api/move/ready"') and "anyway: low" in ready
    assert "loadMove" not in ready and "mv?." not in ready and ".catch(" not in ready


def test_one_backup_file_is_picked_at_a_time():
    """A second one was turned down by the NAS, which the page showed for only a moment, under the first one's progress."""
    js = _page("movein.ts")
    pick, send = js[js.index("mvPick:"):js.index("mvPut:")], js[js.index("function send("):]
    assert pick.index("if (sending) { toast(") < pick.index("return; }") < pick.index("f.click()")
    assert "sending = true; x.onloadend = () => { sending = false; };" in send        # over also when it didn't go through


def test_folders_that_arent_here_come_first_after_a_restore(cl):
    """The pages show the first forty. A small folder with another name here was past those, so nobody could say so."""
    from onenas import db
    for n in range(120):
        for f in "ab":
            _known(f"X1/{n:03}/{f}.jpg", 3, THEN, "mine")
    _known("X1/gone/one.jpg", 3, THEN, "mine")
    with db.connect() as c:                 # as folders at the top, which is what's listed
        c.execute("UPDATE items SET path = replace(path, 'X1/', 'X1 ')")
    try:
        for n in range(120):
            for f in "ab":
                _on_disk(f"X1 {n:03}/{f}.jpg", 3, THEN)
        d = cl.get("/api/move").json()
        assert len(d["folders"]) == 121 and d["folders"][0] == {"folder": "X1 gone", "files": 1, "found": 0}, d["folders"][:3]
        assert {f["found"] for f in d["folders"][1:]} == {100} and d["found"] == 100      # 240 of 241: it says "They're here", so this is all there is to see
        # the other way round it isn't far down either: the largest of those that aren't here is first
        for n in range(3):
            shutil.rmtree(f"{NAS}/X1 {n:03}")
        assert sorted(f["folder"] for f in cl.get("/api/move").json()["folders"][:4]) == ["X1 000", "X1 001", "X1 002", "X1 gone"]
        assert cl.get("/api/move").json()["folders"][3]["folder"] == "X1 gone"
    finally:
        for n in range(120):
            shutil.rmtree(f"{NAS}/X1 {n:03}", ignore_errors=True)
    # more of them than that aren't cut off either
    assert "d.folders.filter((f, n) => n < 40 || f.found < 50)" in _page("movein.ts")


def test_a_second_restore_asked_for_at_once_lets_the_first_be_finished(cl, tmp_path, monkeypatch):
    """A backup that's just in place is brought up to this version within seconds. Go back, pressed on another device
    before that, was told "done" while it ran, or the first one was never brought up to date when the second failed."""
    from onenas import backups, db, movein
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    (tmp_path / "backup-alive").write_text(str(int(time.time())))
    swapped = lambda: (tmp_path / "restore-status.json").write_text(json.dumps({"state": "swapped", "message": "Restored", "items": 2}))
    state = lambda: json.loads((tmp_path / "restore-status.json").read_text())["state"]
    back = lambda: cl.post("/api/move/restore", json={"file": "undo", "password": TEST_PASSWORD})
    brought_up, began, go = [], threading.Event(), threading.Event()
    monkeypatch.setattr(db, "init", lambda: brought_up.append(1))
    swapped()
    assert back().json() == {"ok": True} and brought_up == [1]
    assert state() == "running" and (tmp_path / "restore-request").read_text() == "undo"
    movein._finish()                                            # what looks every few seconds has nothing to do now
    assert state() == "running" and brought_up == [1]
    # a backup that can't be brought up to this version mustn't be in the way of going back
    monkeypatch.setattr(db, "init", lambda: 1 / 0)
    swapped()
    assert back().json() == {"ok": True} and state() == "running"

    # asked for while the first is just being finished: that takes a while here, and only then says "done"
    def slowly():
        if not began.is_set():
            began.set()
            assert go.wait(20)
    monkeypatch.setattr(db, "init", slowly)
    swapped()
    answers: list[int] = []
    finishing, asking = threading.Thread(target=movein._finish), threading.Thread(target=lambda: answers.append(back().status_code))
    finishing.start()
    assert began.wait(20)
    asking.start()
    asking.join(1)                                              # time enough to be answered, if it didn't wait for the first
    go.set()
    finishing.join(20)
    asking.join(20)
    assert answers == [200] and state() == "running"
