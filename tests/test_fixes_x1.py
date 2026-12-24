"""Fixes to the backup service, restoring a backup and Move to another NAS: a restore or its undo that fails or is
cut short while two databases change places leaves OneNAS as it was, or says that it's in place, and loses none of
the copies that are kept."""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import time

from conftest import ROOT
from test_fixes_t3 import nas  # noqa: F401  (nas is a fixture: a small OneNAS database, and backup/backup.sh working on it)

SCRIPT = os.path.join(ROOT, "backup", "backup.sh")


# ---------------------------------------------------------------- two databases change places (backup/backup.sh)
@contextlib.contextmanager
def _meddled(nas, tmp_path, what):
    """The script's psql is another one for a while: `what` (a piece of shell) happens to the statements that change
    the two databases' places, which are in $sql then. Whatever else the script asks goes to the real psql."""
    bin_ = tmp_path / "meddled"
    bin_.mkdir(exist_ok=True)
    (bin_ / "psql").write_text(f"""#!/bin/sh
real() {{ "{shutil.which("psql")}" "$@"; }}
case "$*" in *"tc "*|*"Ac "*) real "$@"; exit ;; esac       # asked with -c: nothing comes on stdin
sql=$(cat)
case "$sql" in *"ALLOW_CONNECTIONS false"*) {what} ;; esac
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
