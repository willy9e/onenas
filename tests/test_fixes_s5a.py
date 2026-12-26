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
    assert [index(who)["totals"]["files"] for who in (ann, bob, cl)] == [3, 3, 4]       # the numbers are of those files too
    bid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Bob")
    assert cl.put(f"/api/accounts/{bid}/prefs", json={"locked": {"photos.sensitive": "hide"}}).status_code == 200
    assert largest(bob) == [huge, ours] and largest(ann) == [nude, ours, mine]


def test_measured_folders_and_backups_leave_out_other_peoples_folders(cl, monkeypatch):
    """The daily measuring of the volume names folders too: the biggest ones, and every backup it comes across."""
    from onenas import analytics, config, db
    ann, bob = _people(cl)
    monkeypatch.setattr(analytics, "VOLUME_HOST", "/volume1")
    volume = lambda who: who.get("/api/analytics").json()["volume"]
    folders = lambda who: {f["path"] for f in volume(who)["folders"]}
    backups = lambda who: {b["path"] for b in volume(who)["backups"]}

    def measure(top, nas):
        monkeypatch.setattr(analytics, "VOLUME", top)
        monkeypatch.setattr(config, "DATA_ROOT", nas)
        for rel in ("Users/Bob/Macs/Bob's MacBook.sparsebundle/bands/0", "Users/Ann/Old backup/a.bin", "Shared/Camera backup/a.bin"):
            _file(rel)
        with db.connect() as c:
            analytics.scan_volume(c)
    # OneNAS's folder is one of several on the volume
    measure(f"{NAS}/S5a/volume", f"{NAS}/S5a/volume/nas")
    macbook, anns, shared = "/volume1/nas/Users/Bob/Macs/Bob's MacBook.sparsebundle", "/volume1/nas/Users/Ann/Old backup", "/volume1/nas/Shared/Camera backup"
    assert backups(cl) == {macbook, anns, shared}
    assert backups(ann) == {anns, shared}                       # it named Bob's Mac, and where in his folder its backup is
    assert backups(bob) == {macbook, shared}
    assert folders(cl) == folders(ann) == {"nas/Users", "nas/Shared"}       # everybody's together, which names nobody
    assert backups(cl) == {macbook, anns, shared} and volume(ann)["files"] == volume(cl)["files"] == 3     # the owner's list is still whole
    assert volume(ann)["backups"][0].keys() == volume(cl)["backups"][0].keys()
    # the volume isn't there to be measured, so OneNAS's own folder is, and accounts' folders come second from the top
    measure("/tmp/does-not-exist", f"{NAS}/S5a/alone")
    assert folders(cl) == {"Users/Bob", "Users/Ann", "Shared/Camera backup"}
    assert folders(ann) == {"Users/Ann", "Shared/Camera backup"} and folders(bob) == {"Users/Bob", "Shared/Camera backup"}
    assert backups(ann) == {"/volume1/Users/Ann/Old backup", "/volume1/Shared/Camera backup"}
    # what Bob shares with Ann she may be told of
    aid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Ann")
    assert bob.post("/api/shared/folders", json={"path": "Users/Bob/Macs", "users": [aid]}).json()["shared_with"] == [aid]
    assert "/volume1/Users/Bob/Macs/Bob's MacBook.sparsebundle" in backups(ann) and "Users/Bob" not in folders(ann)


def test_home_counts_follow_the_files(cl, monkeypatch):
    from onenas import db
    from onenas.routes import status
    monkeypatch.delenv("ONENAS_TESTS", raising=False)       # the counts are kept, as they are on a NAS
    totals = lambda: cl.get("/api/stats").json()["totals"]
    _file("S5a/one.txt")
    totals()                                                # kept from here (or from a test before this one)
    _file("S5a/two.txt", b"four")
    assert _one("SELECT count(*) AS n FROM items")["n"] == 2
    t = totals()
    assert t["n"] == 2 and int(t["bytes"]) == 5             # it stayed one short for 20 seconds
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE path = 'S5a/one.txt'")
    assert totals()["n"] == 1 and {k["kind"]: k["n"] for k in cl.get("/api/stats").json()["kinds"]} == {"document": 1}
    # while nothing changes they aren't counted again on every ask (each open page asks once a minute)...
    kept = status._COUNTS
    assert totals()["n"] == 1 and status._COUNTS is kept
    # ...but for 20 seconds at most: a count taken while a change was being written (99 here) doesn't stay
    monkeypatch.setattr(status, "_COUNTS", (kept[0], kept[1] - 21, (*kept[2][:3], {"n": 99, "bytes": 0})))
    assert totals()["n"] == 1
    monkeypatch.setattr(status, "_COUNTS", (kept[0], kept[1] - 19, (*kept[2][:3], {"n": 99, "bytes": 0})))
    assert totals()["n"] == 99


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
    assert sent("Holiday 10.30.05", "image/jpeg") == "Holiday 10.30.05.jpg" and sent("report.final", "application/pdf") == "report.final"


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


def test_a_second_try_of_the_same_send_keeps_one_copy(cl):
    from onenas import activity
    activity._recent.clear()
    a, h = _phone(cl)
    there = lambda: sorted(os.listdir(f"{NAS}/S5a/Phone"))
    count = lambda: (_one("SELECT count(*) AS n FROM items WHERE path LIKE %s", "S5a/Phone/%")["n"], cl.get("/api/phone").json()["devices"][0]["files"],
                     _one("SELECT count(*) AS n FROM activity WHERE detail LIKE %s", "Received %")["n"])

    def send(body, name="IMG_9.jpg", kind="image/jpeg"):
        r = a.post("/api/send", params={"name": name}, content=body, headers={**h, "Content-Type": kind})
        assert r.status_code == 200, r.text
        return r.json()
    first = send(JPEG)
    activity._recent.clear()                        # more than a minute passes (within one, the log leaves out a second line by itself)
    again = send(JPEG)                              # the answer to the first got lost on the way, so the phone sent it again
    assert first == again == {"ok": True, "message": "Saved to S5a/Phone", "name": "IMG_9.jpg"}
    assert there() == ["IMG_9.jpg"]                 # it was stored once more, as "IMG_9 (2).jpg"; nor is anything half-made left
    assert count() == (1, 1, 1)                     # one file listed, one counted for the phone, one line in the activity log
    # another picture of the same length under the same name is another picture, and its own second try is known too
    other = JPEG[:-1] + b"!"
    assert send(other)["name"] == "IMG_9 (2).jpg" and send(other)["name"] == "IMG_9 (2).jpg" and send(JPEG)["name"] == "IMG_9.jpg"
    assert there() == ["IMG_9 (2).jpg", "IMG_9.jpg"] and count() == (2, 2, 2)
    assert open(f"{NAS}/S5a/Phone/IMG_9.jpg", "rb").read() == JPEG and open(f"{NAS}/S5a/Phone/IMG_9 (2).jpg", "rb").read() == other
    assert send(JPEG + b"longer")["name"] == "IMG_9 (3).jpg"
    # the name it ends up with is what counts: one that got its ending from its first bytes
    assert send(JPEG, "IMG_8", "application/octet-stream")["name"] == send(JPEG, "IMG_8", "application/octet-stream")["name"] == "IMG_8.jpg"
    # as a form's file, the way the Shortcut sends
    form = lambda: a.post("/api/send", files={"file": ("Oak St.HEIC", b"heic bytes", "image/heic")}, headers=h).json()["name"]
    assert form() == form() == "Oak St.HEIC" and "Oak St (2).HEIC" not in there()
    # a first try that was cut off after the file was in place but before it was listed: the second try lists it
    open(f"{NAS}/S5a/Phone/IMG_7.jpg", "wb").write(JPEG)
    assert send(JPEG, "IMG_7.jpg")["name"] == "IMG_7.jpg" and _one("SELECT count(*) AS n FROM items WHERE path = 'S5a/Phone/IMG_7.jpg'")["n"] == 1
    assert [n for n in there() if n.startswith("IMG_7")] == ["IMG_7.jpg"]
    # a file that got there another way, with the same name and length and other bytes, is read and found to be another
    open(f"{NAS}/S5a/Phone/IMG_6.jpg", "wb").write(other)
    assert send(JPEG, "IMG_6.jpg")["name"] == "IMG_6 (2).jpg"
    assert open(f"{NAS}/S5a/Phone/IMG_6.jpg", "rb").read() == other and open(f"{NAS}/S5a/Phone/IMG_6 (2).jpg", "rb").read() == JPEG
    # the name answered is one the folder has, spelled that way, also on a volume that takes IMG_3.JPG for IMG_3.jpg
    assert send(JPEG, "IMG_3.jpg")["name"] == "IMG_3.jpg" and send(JPEG, "IMG_3.JPG")["name"] in there()
    assert _one("SELECT count(*) AS n FROM items WHERE path LIKE %s", "S5a/Phone/IMG_3%")["n"] == len([n for n in there() if n.startswith("IMG_3")])
    # and a link under that name isn't the file itself, whatever it points at: it's stored, as before
    open(f"{NAS}/S5a/elsewhere.jpg", "wb").write(JPEG)
    os.symlink(f"{NAS}/S5a/elsewhere.jpg", f"{NAS}/S5a/Phone/IMG_4.jpg")
    assert send(JPEG, "IMG_4.jpg")["name"] == "IMG_4 (2).jpg" and not os.path.islink(f"{NAS}/S5a/Phone/IMG_4 (2).jpg")


def test_a_second_try_of_a_big_file_is_known_only_by_every_byte(cl, monkeypatch):
    """A film is too big to read again while the phone waits. It's known by a hash of every byte, taken as it
    arrived, which is only remembered for a file this process stored and nobody has touched since."""
    from onenas import phone
    monkeypatch.setattr(phone, "READ_AGAIN", 64, raising=False)             # bytes: what's bigger counts as too big to read again
    a, h = _phone(cl)
    there = lambda: sorted(os.listdir(f"{NAS}/S5a/Phone"))
    send = lambda body, name="film.mov": a.post("/api/send", params={"name": name}, content=body, headers={**h, "Content-Type": "video/quicktime"}).json()["name"]
    film = b"first four megabytes" + b"m" * 500 + b"the middle" + b"m" * 500 + b"last four megabytes"
    assert send(film) == "film.mov" and send(film) == "film.mov" and there() == ["film.mov"]
    # the same length, the same beginning, middle and end, and one byte changed in between: not the same film
    cut = film[:100] + b"X" + film[101:]
    assert len(cut) == len(film) and send(cut) == "film (2).mov" and send(cut) == "film (2).mov" and send(film) == "film.mov"
    assert there() == ["film (2).mov", "film.mov"] and open(f"{NAS}/S5a/Phone/film (2).mov", "rb").read() == cut
    # changed on the NAS since (same length): what's there is no longer what was sent, so it's stored
    with open(f"{NAS}/S5a/Phone/film.mov", "r+b") as f:
        f.seek(200); f.write(b"edited")
    os.utime(f"{NAS}/S5a/Phone/film.mov", (1700000000, 1700000000))
    assert send(film) == "film (3).mov" and open(f"{NAS}/S5a/Phone/film (3).mov", "rb").read() == film
    # OneNAS was restarted in between: what a phone sent is written down for a day. When that's over too nothing is
    # remembered, and in doubt it's stored, as before
    phone._stored.clear()
    assert send(film) == "film (3).mov" and _one("DELETE FROM device_sent RETURNING 1") and send(film) == "film (4).mov"
    # a small file is simply read again, so it's known after that too
    assert send(b"short", "clip.mov") == "clip.mov"
    phone._stored.clear()
    assert _one("DELETE FROM device_sent RETURNING 1") and send(b"short", "clip.mov") == "clip.mov" and [n for n in there() if n.startswith("clip")] == ["clip.mov"]


def test_sends_that_arrive_together_dont_take_each_others_name(cl, monkeypatch):
    """Looking for a name and taking it are one step. In between, a second picture of the same name was told
    that name is free too and replaced the first one, though both were answered as saved; and a second try
    that overlaps the first didn't see it, and was stored again."""
    import threading
    import time
    from onenas import organize, phone
    a, h = _phone(cl)
    there = lambda: sorted(os.listdir(f"{NAS}/S5a/Phone"))

    def dawdle(patch, module, name, waits):
        """The real function, and then a wait before its answer is acted on, which makes that moment a long one."""
        real = getattr(module, name)

        def slow(*args, **kw):
            found = real(*args, **kw)
            time.sleep(waits.pop(0))
            return found
        patch.setattr(module, name, slow)

    def together(name, *bodies):
        gate, names = threading.Barrier(len(bodies)), []

        def go(body):
            gate.wait()
            names.append(a.post("/api/send", params={"name": name}, content=body, headers={**h, "Content-Type": "image/jpeg"}).json()["name"])
        threads = [threading.Thread(target=go, args=(body,)) for body in bodies]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return sorted(names)
    # two pictures that are both called IMG_1.jpg, from two phones or from two albums
    with monkeypatch.context() as m:
        dawdle(m, organize, "_unique", [.2, .2])
        assert together("IMG_1.jpg", JPEG, JPEG + b"another") == ["IMG_1 (2).jpg", "IMG_1.jpg"] == there()
    assert {open(f"{NAS}/S5a/Phone/{n}", "rb").read() for n in there()} == {JPEG, JPEG + b"another"}
    # one picture whose second try sets out while the first is still being put in place
    with monkeypatch.context() as m:
        dawdle(m, phone, "_earlier", [.1, .3])
        assert together("IMG_2.jpg", JPEG, JPEG) == ["IMG_2.jpg", "IMG_2.jpg"]
    assert there() == ["IMG_1 (2).jpg", "IMG_1.jpg", "IMG_2.jpg"] and cl.get("/api/phone").json()["devices"][0]["files"] == 3
