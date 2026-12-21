"""The bit-rot check, and earlier versions of documents."""
import os
import shutil
from datetime import datetime, timezone

from conftest import client, reset_db

ROOT = "/tmp/nas2"


def _real_file(rel, body, kind_ext=None):
    """A file on disk and in the index as the scanner and reader would leave it."""
    from onenas import db, extract
    full = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    st = os.stat(full)
    mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
    with db.connect() as c:
        return c.execute("""INSERT INTO items (path, name, ext, size, mtime, hash, status) VALUES (%s, %s, %s, %s, %s, %s, 'done')
                            ON CONFLICT (path) DO UPDATE SET size = EXCLUDED.size, mtime = EXCLUDED.mtime, hash = EXCLUDED.hash, status = 'done'
                            RETURNING id""",
                         (rel, os.path.basename(rel), os.path.splitext(rel)[1], st.st_size, mtime, extract.file_hash(full, st.st_size))).fetchone()["id"]


def _rot(rel, body):
    """Change a file's contents but keep its size and date, the way corruption does."""
    full = os.path.join(ROOT, rel)
    st = os.stat(full)
    assert len(body) == st.st_size
    with open(full, "r+b") as f:
        f.write(body)
    os.utime(full, ns=(st.st_atime_ns, st.st_mtime_ns))


def test_versions_and_bitrot():
    reset_db()
    shutil.rmtree(os.path.join(ROOT, ".onenas-versions"), ignore_errors=True)
    cl = client()
    from onenas import config, db, integrity, versions
    lease = _real_file("Safe/lease.pdf", b"%PDF version one ....")
    photo = _real_file("Safe/beach.jpg", b"\xff\xd8 not a document")
    with db.connect() as c:
        assert versions.run_batch(c) == 1                  # documents only
        assert versions.run_batch(c) == 0
    v = cl.get(f"/api/items/{lease}/versions").json()
    assert len(v) == 1 and v[0]["current"]
    assert cl.get(f"/api/items/{photo}/versions").json() == []

    # the lease is edited: the new version is kept too, and the old one can be opened and put back
    with open(os.path.join(ROOT, "Safe/lease.pdf"), "wb") as f:
        f.write(b"%PDF version two, a longer one")
    lease = _real_file("Safe/lease.pdf", b"%PDF version two, a longer one")
    with db.connect() as c:
        versions.run_batch(c)
    v = cl.get(f"/api/items/{lease}/versions").json()
    assert [x["current"] for x in v] == [True, False]
    old = v[1]["id"]
    r = cl.get(f"/api/items/{lease}/versions/{old}/file")
    assert r.status_code == 200 and r.content == b"%PDF version one ...." and "version%20from" in r.headers["content-disposition"]
    assert cl.get(f"/api/items/{lease}").json()["versions"] == 2
    assert cl.post(f"/api/items/{lease}/versions/{old}/restore").json()["ok"]
    assert open(os.path.join(ROOT, "Safe/lease.pdf"), "rb").read() == b"%PDF version one ...."
    assert [x["current"] for x in cl.get(f"/api/items/{lease}/versions").json()] == [True, False]
    assert cl.get("/api/versions").json()["files"] == 1
    with db.connect() as c:
        c.execute("UPDATE items SET status = 'done' WHERE id = %s", (lease,))

    # keep only the newest versions; copies nothing points to are removed
    config.VERSIONS_KEEP = 1
    try:
        with db.connect() as c:
            versions.prune(c)
            assert versions.collect(c) == 1
    finally:
        config.VERSIONS_KEEP = 10
    assert len(cl.get(f"/api/items/{lease}/versions").json()) == 1

    # bit-rot: same size and date, different contents
    with db.connect() as c:
        c.execute("UPDATE items SET verified_at = now() - interval '40 days'")
        assert integrity.run_batch(c) == 2
        assert cl.get("/api/integrity").json()["issues"] == []
        assert integrity.run_batch(c) == 0                 # nothing due again for a month
    _rot("Safe/lease.pdf", b"%PDF version XXX ....")
    _rot("Safe/beach.jpg", b"\xff\xd8 not a documenT")
    with db.connect() as c:
        c.execute("UPDATE items SET verified_at = now() - interval '40 days'")
        integrity.run_batch(c)
        integrity.run_batch(c)                              # found once, not twice
    s = cl.get("/api/integrity").json()
    issues = {i["path"]: i for i in s["issues"]}
    assert set(issues) == {"Safe/lease.pdf", "Safe/beach.jpg"} and s["on"] and s["days"] == 30
    assert issues["Safe/lease.pdf"]["has_good_copy"] and not issues["Safe/beach.jpg"]["has_good_copy"]
    assert cl.get(f"/api/items/{lease}").json()["damaged"] is True
    # put the good copy back; the photo has none, so you say it's fine (or restore it yourself)
    assert cl.post(f"/api/integrity/{issues['Safe/lease.pdf']['id']}/restore").json()["ok"]
    assert open(os.path.join(ROOT, "Safe/lease.pdf"), "rb").read() == b"%PDF version one ...."
    assert cl.post(f"/api/integrity/{issues['Safe/beach.jpg']['id']}/restore").status_code == 409
    assert cl.post(f"/api/integrity/{issues['Safe/beach.jpg']['id']}/accept").json()["ok"]
    assert cl.get("/api/integrity").json()["issues"] == [] and cl.get("/api/integrity").json()["resolved"] == 2
    # an ordinary edit (the date changes) isn't bit-rot
    full = os.path.join(ROOT, "Safe/beach.jpg")
    with open(full, "wb") as f:
        f.write(b"edited for real")
    with db.connect() as c:
        c.execute("UPDATE items SET verified_at = now() - interval '40 days' WHERE id = %s", (photo,))
        assert integrity.check_one(c, c.execute("SELECT * FROM items WHERE id = %s", (photo,)).fetchone()) == "changed"
    # off
    config.INTEGRITY_DAYS = 0
    try:
        with db.connect() as c:
            assert integrity.run_batch(c) == 0
    finally:
        config.INTEGRITY_DAYS = 30
    # the alert
    from onenas import notify
    with db.connect() as c:
        # (the restored file is read again first, as the worker would)
        c.execute("UPDATE items SET verified_at = now() - interval '40 days', status = 'done' WHERE id = %s", (lease,))
    _rot("Safe/lease.pdf", b"%PDF version ONE ....")
    with db.connect() as c:
        integrity.run_batch(c)
        msgs = [m for m in notify.alerts(c) if m[0] == "A file changed by itself"]
        assert len(msgs) == 1 and "Safe/lease.pdf" in msgs[0][1]
        assert not [m for m in notify.alerts(c) if m[0] == "A file changed by itself"]   # once
