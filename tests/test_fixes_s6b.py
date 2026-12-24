"""Fixes to moving to a new NAS, accounts and the backup script: two accounts never get one private folder,
and two backup files sent at once don't mix."""
import asyncio
import os
import shutil

import pytest

from conftest import client, reset_db

OTHER = "Another-Strong-Pass-88"
NAS = "/tmp/nas2"


@pytest.fixture()
def cl():
    reset_db()
    for d in ("S6b", "Users"):
        shutil.rmtree(f"{NAS}/{d}", ignore_errors=True)
    os.makedirs(f"{NAS}/S6b", exist_ok=True)
    return client(addons=())


def _file(rel, body=b"x", **cols):
    from onenas import db
    os.makedirs(os.path.dirname(f"{NAS}/{rel}"), exist_ok=True)
    with open(f"{NAS}/{rel}", "wb") as f:
        f.write(body)
    cols = {"path": rel, "name": os.path.basename(rel), "status": "done", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _accounts(cl):
    return {a["name"]: a for a in cl.get("/api/accounts").json()}


# ---------------------------------------------------------------- accounts
def test_two_accounts_never_get_one_private_folder(cl):
    from onenas import auth, db
    add = lambda name: cl.post("/api/accounts", json={"name": name, "password": OTHER})
    assert add("Ann").status_code == 200
    # a dot or a space at either end isn't part of the folder's name, so these would all be Users/Ann too
    for twin in ("Ann.", ".Ann", "Ann .", ". Ann", "ANN."):
        r = add(twin)
        assert r.status_code == 409 and "Users/Ann" in r.json()["detail"] and "Pick another name" in r.json()["detail"], (twin, r.text)
    assert add("J.R").status_code == 200 and add("J.R.").status_code == 409
    assert add("...").status_code == 200 and add("user").status_code == 409        # nothing but dots is Users/user
    assert add("Sam").status_code == 200 and add("Annie").status_code == 200        # a name that only begins alike is fine
    ids = {n: a["id"] for n, a in _accounts(cl).items()}
    assert set(ids) == {"Ann", "J.R", "...", "Sam", "Annie"}
    # a new name for an account is looked at the same way, and a refusal changes nothing
    r = cl.put(f"/api/accounts/{ids['Sam']}", json={"name": ".Ann", "role": "editor"})
    assert r.status_code == 409 and "Users/Ann" in r.json()["detail"]
    assert _accounts(cl)["Sam"]["role"] == "viewer" and os.path.isdir(f"{NAS}/Users/Sam")
    # the form sends the name along with every change: an account isn't in its own way
    assert cl.put(f"/api/accounts/{ids['Ann']}", json={"name": "Ann", "role": "editor", "folders": ""}).status_code == 200
    assert cl.put(f"/api/accounts/{ids['Sam']}", json={"name": "Sam."}).status_code == 200
    assert os.path.isdir(f"{NAS}/Users/Sam") and _accounts(cl)["Sam."]["id"] == ids["Sam"]

    # two that already share a folder, from before this was looked at: either can still be changed, and
    # giving one of them a name of its own leaves the folder, and what's in it, with the other
    with db.connect() as c:
        for name in ("Bo", "Bo."):
            c.execute("INSERT INTO users (name, pw_hash) VALUES (%s, %s)", (name, auth.hash_password(OTHER)))
    kept = _file("Users/Bo/diary.txt", b"bo's diary")
    ids = {n: a["id"] for n, a in _accounts(cl).items()}
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": "Bo.", "role": "editor", "folders": ""}).status_code == 200
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": ".Bo"}).status_code == 409
    assert cl.put(f"/api/accounts/{ids['Bo.']}", json={"name": "Zed"}).status_code == 200
    assert open(f"{NAS}/Users/Bo/diary.txt", "rb").read() == b"bo's diary" and os.listdir(f"{NAS}/Users/Zed") == []
    with db.connect() as c:
        assert c.execute("SELECT path FROM items WHERE id = %s", (kept,)).fetchone()["path"] == "Users/Bo/diary.txt"


# ---------------------------------------------------------------- moving to a new NAS
class _Sent:
    """Stands in for the request of PUT /api/move/upload: the file comes in pieces, and after the first
    one the sender can be kept waiting (the test client hands a whole body over at once)."""

    def __init__(self, *pieces, wait=None):
        self.pieces, self.wait = pieces, wait

    async def stream(self):
        for i, piece in enumerate(self.pieces):
            if i and self.wait:
                await self.wait.wait()
            yield piece


def _refused(e):
    return e.value.status_code, e.value.detail


def test_two_backup_files_at_once_dont_mix(cl, monkeypatch, tmp_path):
    from fastapi import HTTPException
    from onenas import backups, movein
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    kept = tmp_path / "restore" / "upload.dump"
    parts = lambda: [p.name for p in (tmp_path / "restore").iterdir() if p.name != "upload.dump"]

    async def side_by_side():
        go = asyncio.Event()
        first = asyncio.create_task(movein.upload(_Sent(b"PGDMP aaaa", b"-tail", wait=go)))
        await asyncio.sleep(0.1)                       # its first piece is written, and it waits for the rest
        for body in (b"PGDMP bbbb", b"hello"):         # the same file picked again, or another device; and one that would be refused anyway
            with pytest.raises(HTTPException) as e:
                await movein.upload(_Sent(body))
            assert _refused(e) == (409, "A backup file is already being sent to this NAS. Wait for it to finish."), body
        assert not kept.exists() and len(parts()) == 1
        go.set()
        return await first
    assert asyncio.run(side_by_side()) == {"ok": True, "bytes": 15}
    assert kept.read_bytes() == b"PGDMP aaaa-tail" and parts() == []
    # one after the other goes as before, whether the one before it was taken or not
    assert cl.put("/api/move/upload", content=b"hello").status_code == 400
    assert cl.put("/api/move/upload", content=b"PGDMP cccc").json() == {"ok": True, "bytes": 10}
    assert kept.read_bytes() == b"PGDMP cccc" and parts() == []


def test_a_sender_that_went_away_doesnt_hold_the_place(cl, monkeypatch, tmp_path):
    from fastapi import HTTPException
    from onenas import backups, movein
    monkeypatch.setattr(backups, "STATE_DIR", str(tmp_path))
    os.makedirs(tmp_path / "restore")
    for left in (".upload.part", ".upload-dead1.part"):       # from a send that never ended, before a restart
        (tmp_path / "restore" / left).write_bytes(b"PGDMP half of")
    kept = tmp_path / "restore" / "upload.dump"
    parts = lambda: [p.name for p in (tmp_path / "restore").iterdir() if p.name != "upload.dump"]

    async def one_goes_quiet():
        go = asyncio.Event()
        first = asyncio.create_task(movein.upload(_Sent(b"PGDMP aaaa", b"-tail", wait=go)))
        await asyncio.sleep(0.1)
        assert len(parts()) == 1                       # what the dead ones left is cleared away
        movein._arriving["at"] -= movein.QUIET + 1     # a phone that left the network: nothing for half a minute
        assert await movein.upload(_Sent(b"PGDMP bbbb")) == {"ok": True, "bytes": 10}
        go.set()                                       # and then it comes back with the rest
        with pytest.raises(HTTPException) as e:
            await first
        assert e.value.status_code == 409 and "send it again" in e.value.detail
    asyncio.run(one_goes_quiet())
    assert kept.read_bytes() == b"PGDMP bbbb" and parts() == []
    assert cl.put("/api/move/upload", content=b"PGDMP cccc").json() == {"ok": True, "bytes": 10}
