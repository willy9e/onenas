"""Fixes to earlier versions, Similar photos, Duplicates and the clean-up: what they send to the
Trash or write over a file, and what they show to an account that hides sensitive pictures."""
import os
import shutil
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl():
    reset_db()
    from onenas import config
    for base in (config.DATA_ROOT, os.path.join(config.DATA_ROOT, "_to_delete")):
        for n in os.listdir(base) if os.path.isdir(base) else []:
            if n.startswith(("S4a", "Users")):
                shutil.rmtree(os.path.join(base, n), ignore_errors=True)
    shutil.rmtree(os.path.join(config.DATA_ROOT, ".onenas-versions"), ignore_errors=True)
    return client(addons=())


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _real_file(rel, body):
    """A file on disk and in the index as the scanner and reader would leave it."""
    from onenas import db, extract
    full = _full(rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    st = os.stat(full)
    mtime = datetime.fromtimestamp(st.st_mtime, timezone.utc)
    with db.connect() as c:
        return c.execute("""INSERT INTO items (path, name, ext, size, mtime, hash, status) VALUES (%s, %s, %s, %s, %s, %s, 'done')
                            ON CONFLICT (path) DO UPDATE SET size = EXCLUDED.size, mtime = EXCLUDED.mtime, hash = EXCLUDED.hash, status = 'done'
                            RETURNING id""",
                         (rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), st.st_size, mtime, extract.file_hash(full, st.st_size))).fetchone()["id"]


# ---------------------------------------------------------------- earlier versions
def test_an_earlier_version_never_opens_as_a_page(cl):
    from onenas import db, versions
    page = b"<script>alert(1)</script>"
    doc = _real_file("S4a/notes.txt", page)
    lease = _real_file("S4a/lease.pdf", b"%PDF one")
    with db.connect() as c:
        assert versions.run_batch(c) == 2
    # Rename may give it an ending a browser runs; its versions come along
    assert cl.post("/api/fs/rename", json={"item_id": doc, "name": "notes.html"}).status_code == 200
    vid = cl.get(f"/api/items/{doc}/versions").json()[0]["id"]
    r = cl.get(f"/api/items/{doc}/versions/{vid}/file")
    assert r.status_code == 200 and r.content == page
    assert r.headers["content-type"].startswith("text/plain")               # what it was when it was kept, not what it's called now
    assert r.headers["content-disposition"].startswith("attachment") and "notes%20%28version%20from" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    # a PDF's earlier version still opens in the tab
    vid = cl.get(f"/api/items/{lease}/versions").json()[0]["id"]
    r = cl.get(f"/api/items/{lease}/versions/{vid}/file")
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("inline")
    # and whatever a file is called now, a version is sent as the kind of file it was kept as
    assert cl.post("/api/fs/rename", json={"item_id": lease, "name": "lease.svg"}).status_code == 200
    r = cl.get(f"/api/items/{lease}/versions/{vid}/file")
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("attachment")
