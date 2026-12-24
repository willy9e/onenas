"""Fixes to the status page's numbers and to what a phone's key sends: what the lists on Home and
Analytics name to an account that isn't the owner."""
import os
import re
import shutil

import pytest

from conftest import client, reset_db

NAS = "/tmp/nas2"
OTHER = "Another-Strong-Pass-88"


@pytest.fixture()
def cl(monkeypatch):
    from onenas import memo
    from onenas.routes import status
    reset_db()
    memo.forget()           # totals kept from another test's library (Analytics keeps its own for two minutes)
    monkeypatch.setattr(status, "_COUNTS", status._COUNTS)      # and Home's counts kept here are put back as they were
    for n in os.listdir(NAS) if os.path.isdir(NAS) else []:
        if n.startswith(("S5a", "Users")):
            shutil.rmtree(os.path.join(NAS, n), ignore_errors=True)
    os.makedirs(f"{NAS}/S5a", exist_ok=True)
    yield client(addons=())
    memo.forget()           # nor do this test's totals reach the next one


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "wb").write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status='done' RETURNING id", vals).fetchone()["id"]


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _one(sql, *a):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, a).fetchone()


def _phone(cl, folder="S5a/Phone"):
    """A browser that isn't signed in, and the header of a key that sends into `folder`."""
    from fastapi.testclient import TestClient
    from onenas import api
    d = cl.post("/api/phone", json={"name": "Tyler's iPhone", "folder": folder}).json()
    return TestClient(api.app), {"Authorization": "Bearer " + d["key"]}


def _in_pieces(params, headers, pieces):
    """POST /api/send with the body arriving a piece at a time, as over a slow line (the test client
    hands a body over whole)."""
    import asyncio
    import httpx2 as httpx          # what the test client itself is made of
    from onenas import api

    async def go():
        async def body():
            for piece in pieces:
                yield piece
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://testserver") as c:
            return await c.post("/api/send", params=params, content=body(), headers=headers)
    return asyncio.run(go())


def _people(cl):
    """Ann, who may file things, and Bob, who may only look: each with a home folder of their own."""
    assert cl.post("/api/accounts", json={"name": "Ann", "password": OTHER, "role": "editor"}).status_code == 200
    assert cl.post("/api/accounts", json={"name": "Bob", "password": OTHER, "role": "viewer"}).status_code == 200
    return _signin("Ann"), _signin("Bob")


# ---------------------------------------------------------------- what Home and Analytics name
def test_files_that_couldnt_be_read_are_named_only_to_who_may_see_them(cl):
    from onenas import db
    ann, bob = _people(cl)
    ids = [_file("Users/Bob/broken.pdf"), _file("S5a/Shared/broken.pdf"), _file("S5a/Shared/nude.jpg", sensitive=True)]
    with db.connect() as c:
        c.execute("UPDATE items SET status = 'error', error = 'could not be read' WHERE id = ANY(%s)", (ids,))
    named = lambda who: sorted(e["path"] for e in who.get("/api/stats").json()["errors"])
    assert named(ann) == ["S5a/Shared/broken.pdf", "S5a/Shared/nude.jpg"]          # not the one in Bob's own folder
    assert named(bob) == ["S5a/Shared/broken.pdf", "S5a/Shared/nude.jpg", "Users/Bob/broken.pdf"]
    assert named(cl) == ["S5a/Shared/broken.pdf", "S5a/Shared/nude.jpg", "Users/Bob/broken.pdf"]     # the owner sees everything
    # an account the owner keeps sensitive photos from isn't told their names here either
    bid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Bob")
    assert cl.put(f"/api/accounts/{bid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert named(bob) == ["S5a/Shared/broken.pdf", "Users/Bob/broken.pdf"]
    assert bob.get("/api/stats").json()["errors"][0].keys() == {"path", "error"}


def test_largest_files_and_biggest_folders_leave_out_other_peoples_folders(cl, monkeypatch):
    monkeypatch.setenv("ONENAS_MEMO", "1")          # answers are kept, as on a NAS: one account's must not reach another
    ann, bob = _people(cl)
    huge = _file("Users/Bob/Tapes/huge.bin", b"x" * 5000)
    ours = _file("S5a/Shared/big.bin", b"x" * 3000)
    mine = _file("Users/Ann/Notes/mine.bin", b"x" * 2000)
    nude = _file("S5a/Shared/nude.mp4", b"x" * 4000, sensitive=True)
    index = lambda who: who.get("/api/analytics").json()["index"]
    largest = lambda who: [f["id"] for f in index(who)["largest"]]
    folders = lambda who: {f["path"] for f in index(who)["subfolders"]}
    assert largest(cl) == [huge, nude, ours, mine] and folders(cl) == {"Users/Bob", "S5a/Shared", "Users/Ann"}
    assert largest(ann) == [nude, ours, mine] and folders(ann) == {"S5a/Shared", "Users/Ann"}
    assert largest(bob) == [huge, nude, ours] and folders(bob) == {"Users/Bob", "S5a/Shared"}
    assert largest(cl) == [huge, nude, ours, mine] and folders(cl) == {"Users/Bob", "S5a/Shared", "Users/Ann"}    # the owner's list is still whole
    assert index(ann)["totals"]["files"] == 4                   # the numbers are the whole NAS's, as before
    bid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Bob")
    assert cl.put(f"/api/accounts/{bid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert largest(bob) == [huge, ours] and largest(ann) == [nude, ours, mine]


# ---------------------------------------------------------------- what a phone's key sends
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01 and the rest of a picture"


def test_a_send_without_a_name_gets_its_ending(cl):
    a, h = _phone(cl)
    note = a.post("/api/send", content=b"milk, eggs", headers={**h, "Content-Type": "text/plain"}).json()["name"]
    assert note.startswith("Note ") and note.endswith(".txt"), note           # it ended in the seconds, ".05"
    assert _one("SELECT ext FROM items WHERE name = %s", note)["ext"] == ".txt"
    assert open(f"{NAS}/S5a/Phone/{note}", "rb").read() == b"milk, eggs"
    pic = a.post("/api/send", content=JPEG, headers={**h, "Content-Type": "image/jpeg"}).json()["name"]
    assert pic.startswith("From Tyler's iPhone ") and pic.endswith(".jpg"), pic
    typed = a.post("/api/send", files={"text": (None, "what the Shortcut sends for words alone")}, headers=h).json()["name"]
    assert typed.startswith("Note ") and typed.endswith(".txt"), typed
    odd = a.post("/api/send", content=b"?", headers={**h, "Content-Type": "application/x-nobody-knows"}).json()["name"]
    assert re.fullmatch(r"From Tyler's iPhone \d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d", odd), odd      # no ending is known for that type
    # a name the sender gave is kept as it is, and still gets an ending only when it has none
    sent = lambda name, kind: a.post("/api/send", params={"name": name}, content=JPEG, headers={**h, "Content-Type": kind}).json()["name"]
    assert sent("IMG_1", "image/jpeg") == "IMG_1.jpg" and sent("IMG_2.JPG", "image/jpeg") == "IMG_2.JPG"
    assert sent("Holiday 10.30.05", "image/jpeg") == "Holiday 10.30.05" and sent("report.final", "application/pdf") == "report.final"


def test_plain_binary_data_gets_the_ending_its_first_bytes_call_for(cl):
    a, h = _phone(cl)
    plain = "application/octet-stream"

    def sent(name, body, kind=plain):
        r = a.post("/api/send", params={"name": name} if name else None, content=body, headers={**h, "Content-Type": kind} if kind else h)
        assert r.status_code == 200, r.text
        assert open(f"{NAS}/S5a/Phone/{r.json()['name']}", "rb").read() == body
        return r.json()["name"]
    assert sent("IMG_2", JPEG) == "IMG_2.jpg"                               # it was IMG_2.bin: no preview, nothing read
    assert _one("SELECT ext FROM items WHERE path = 'S5a/Phone/IMG_2.jpg'")["ext"] == ".jpg"
    assert sent("README", b"plain words, which no ending is known for") == "README"         # it was README.bin
    assert sent("LICENSE", JPEG, "binary/octet-stream") == "LICENSE"        # the iPhone app's own way of saying "as it is"
    assert sent("scan.heic", JPEG) == "scan.heic"                           # an ending the sender gave is kept
    assert sent("IMG_3", JPEG, "image/png") == "IMG_3.png"                  # and a type that says what it is is believed
    assert sent("IMG_4", JPEG, None) == "IMG_4.jpg"                         # no type at all says as little as "binary data"
    pdf = sent("", b"%PDF-1.7 and so on", None)
    assert pdf.startswith("From Tyler's iPhone ") and pdf.endswith(".pdf"), pdf
    assert _one("SELECT ext FROM items WHERE name = %s", pdf)["ext"] == ".pdf"
    kinds = {b"\x89PNG\r\n\x1a\n....": ".png", b"GIF89a....": ".gif", b"GIF87a....": ".gif", b"RIFF\x10\x00\x00\x00WEBPVP8 ": ".webp",
             b"RIFF\x10\x00\x00\x00WAVEfmt ": "", b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00": ".heic", b"\x00\x00\x00\x18ftypmif1\x00\x00\x00\x00": ".heic",
             b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00": ".mov", b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00": ".m4a",
             b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00": ".mp4", b"\x00\x00\x00\x20ftypmp42\x00\x00\x00\x00": ".mp4",
             b"\x00\x00\x00\x20ftypzzzz\x00\x00\x00\x00": "", b"\xff\xd8": "", b"PK\x03\x04 a zip, which is many things": ""}
    for i, (body, ending) in enumerate(kinds.items()):
        assert sent(f"file {i}", body) == f"file {i}{ending}", body
    # as a form's file, which is how the Shortcut sends
    assert a.post("/api/send", files={"file": ("IMG_5", JPEG, plain)}, headers=h).json()["name"] == "IMG_5.jpg"
    # the first bytes may come a few at a time
    r = _in_pieces({"name": "IMG_6"}, {**h, "Content-Type": plain}, [JPEG[:1], JPEG[1:2], JPEG[2:9], JPEG[9:]])
    assert r.status_code == 200 and r.json()["name"] == "IMG_6.jpg" and open(f"{NAS}/S5a/Phone/IMG_6.jpg", "rb").read() == JPEG
    # a name that would be too long with the ending keeps what it has, and isn't refused once it's all here
    assert sent("x" * 198, JPEG) == "x" * 198
