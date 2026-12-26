"""Files on their way in from Browse, upload links, phones and scans, and what's left of them when something goes
wrong on the way (files.py, uploads.py, phone.py, capture.py, organize.py)."""
import asyncio
import errno
import io
import json
import os
import shutil
import subprocess
import time
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, with a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    t = client(addons=())
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(config, "TRASH_DAYS", 30)
    os.makedirs(tmp_path / "In")
    return t


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body=b"x"):
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    return _full(rel)


def _read(rel):
    with open(_full(rel), "rb") as f:
        return f.read()


def _names(rel):
    return sorted(os.listdir(_full(rel)))


def _anon():
    """Somebody who isn't signed in."""
    from fastapi.testclient import TestClient
    from onenas.api import app
    return TestClient(app)


def _link(cl, folder="In", **more):
    """Where an upload link into this folder takes files."""
    r = cl.post("/api/upload-links", json={"folder": folder, "ask_name": False, **more})
    assert r.status_code == 200, r.text
    return r.json()["url"][r.json()["url"].index("/u/"):] + "/file"


def _phone(cl, folder="In"):
    """The header of a key that sends into this folder."""
    r = cl.post("/api/phone", json={"name": "Sam's iPhone", "folder": folder})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["key"]}


# ---------------------------------------------------------------- a sender that's gone, and says nothing
WAYS = ["Browse", "an upload link", "a phone", "a phone's form"]


def _sending(cl, way):
    """How a file goes that way: the method, the path, what's asked with it, and the headers."""
    from onenas import auth
    if way == "Browse":
        return "POST", "/api/fs/upload", {"path": "In"}, {"Cookie": f"{auth.COOKIE}={cl.cookies[auth.COOKIE]}"}
    if way == "an upload link":
        return "PUT", _link(cl), {}, {}
    form = {"Content-Type": "multipart/form-data; boundary=here"} if way == "a phone's form" else {}
    return "POST", "/api/send", {}, {**_phone(cl), **form}


async def _send(how, name, pieces, every=0.0, silent=False):
    """A file that comes in piece by piece, one `every` so many seconds. With `silent` nothing comes after the last of
    them, and nobody says goodbye either: the phone has left the Wi-Fi. What it's answered: status, headers, words."""
    from onenas import api
    method, path, query, headers = how
    said, left = [], list(pieces)

    async def receive():
        if not left:
            await asyncio.Event().wait()
        await asyncio.sleep(every)
        return {"type": "http.request", "body": left.pop(0), "more_body": bool(left) or silent}

    async def send(msg):
        said.append(msg)
    await api.app({"type": "http", "method": method, "path": path, "query_string": urlencode({**query, "name": name}).encode(), "client": ("testclient", 1),
                   "server": ("testserver", 80), "scheme": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}, receive, send)
    return said[0]["status"], {k.decode().lower(): v.decode() for k, v in said[0]["headers"]}, json.loads(b"".join(m.get("body", b"") for m in said[1:]))


def _wait(doing, seconds=8):
    async def go():
        return await asyncio.wait_for(doing, seconds)
    try:
        return asyncio.run(go())
    except TimeoutError:
        pytest.fail(f"after {seconds} seconds OneNAS is still waiting for the rest")


def _form(*pieces):
    """The same pieces as a form's file, the way an iPhone Shortcut sends one."""
    head = b'--here\r\nContent-Disposition: form-data; name="file"; filename="film.mov"\r\nContent-Type: video/quicktime\r\n\r\n'
    return [head + pieces[0], *pieces[1:]]


@pytest.mark.parametrize("way", WAYS)
def test_an_upload_thats_gone_silent_is_ended(cl, monkeypatch, way):
    """A phone that leaves the Wi-Fi in the middle of a film doesn't say goodbye. OneNAS waited for the rest for ever, with
    the half of it that it had, hidden, in the folder."""
    from onenas import files
    monkeypatch.setattr(files, "SILENCE", .3, raising=False)
    how, half = _sending(cl, way), [b"half ", b"of it"]
    status, headers, words = _wait(_send(how, "film.mov", _form(*half) if way == "a phone's form" else half, silent=True))
    assert status == 408 and headers["connection"] == "close" and "end it again" in words["detail"], (status, headers, words)
    assert _names("In") == []
    # the silence is what's measured, not how long all of it takes: one that's slow, and still sending, arrives
    monkeypatch.setattr(files, "SILENCE", 1.0, raising=False)
    slow = [b"%d " % n for n in range(12)]
    whole, began = [*_form(*slow), b"\r\n--here--\r\n"] if way == "a phone's form" else slow, time.monotonic()
    status, _, words = _wait(_send(how, "film.mov", whole, every=.12))
    assert status == 200 and time.monotonic() - began > 1.3, words
    assert _names("In") == ["film.mov"] and _read("In/film.mov") == b"".join(slow)


def test_eight_guests_who_vanished_dont_keep_the_others_out(cl, monkeypatch):
    """OneNAS takes eight files at a time through its upload links. Eight guests whose phone lost the Wi-Fi held every one of
    those places until OneNAS was restarted: "Too many files at once" was all that anybody else heard, on any link."""
    from onenas import files
    monkeypatch.setattr(files, "SILENCE", 4, raising=False)        # long enough for all eight, and the ninth, on a busy computer
    how, other = _sending(cl, "an upload link"), _sending(cl, "an upload link")

    async def party():
        gone = [asyncio.create_task(_send(how, f"guest {n}.mov", [b"half"], silent=True)) for n in range(8)]
        while len(_names("In")) < 8:                # each has its hidden file: all eight are on their way
            await asyncio.sleep(.02)
        assert (await _send(other, "ninth.txt", [b"hello"]))[0] == 503
        assert [(await g)[0] for g in gone] == [408] * 8
        return await _send(other, "ninth.txt", [b"hello"])
    assert _wait(party(), 40)[0] == 200
    assert _names("In") == ["ninth.txt"]


# ---------------------------------------------------------------- the two halves of a Live Photo
FFMPEG = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="no ffmpeg here")
_made: dict[tuple, bytes] = {}


def _photo(clock=None, more=b""):
    """A small picture, taken when the phone's clock said `clock` (or it doesn't say when)."""
    from PIL import Image
    b, ex = io.BytesIO(), Image.Exif()
    if clock:
        ex.get_ifd(0x8769)[36867] = f"2026:07:04 {clock}"
    Image.new("RGB", (8, 8), (200, 10, 10)).save(b, "JPEG", exif=ex)
    return b.getvalue() + more


def _clip(tmp_path, clock=None, utc=None, seconds=1, more=b""):
    """Some seconds of red. An iPhone writes the time on its clock into its clips, others only the moment in UTC."""
    if (clock, utc, seconds) not in _made:
        full = tmp_path / "clip.mov"
        said = ["-movflags", "use_metadata_tags", "-metadata", f"com.apple.quicktime.creationdate=2026-07-04T{clock}+0200"] if clock else []
        said += ["-metadata", f"creation_time=2026-07-04T{utc}Z"] if utc else []
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=red:s=16x16:r=2:d={seconds}", *said, "-y", str(full)], check=True, timeout=30)
        _made[clock, utc, seconds] = full.read_bytes()
    return _made[clock, utc, seconds] + more


def _file(rel, body=b"x"):
    """A file on disk and in the index, read already. Its id."""
    from onenas import db, scanner
    _write(rel, body)
    with db.connect() as c:
        i = scanner.index_one(c, rel)
        c.execute("UPDATE items SET status = 'done' WHERE id = %s", (i,))
    return i


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return c.execute(sql, args).fetchall()


ARRIVES = ["Browse", "an upload link", "a phone"]


def _arrives(cl, way):
    """A file that comes into In that way: what's told of it."""
    if way == "Browse":
        return lambda name, body: cl.post("/api/fs/upload", params={"path": "In", "name": name}, content=body)
    if way == "an upload link":
        link = _link(cl)
        return lambda name, body: _anon().put(link, params={"name": name}, content=body)
    key = {**_phone(cl), "Content-Type": "binary/octet-stream"}
    return lambda name, body: _anon().post("/api/send", params={"name": name}, content=body, headers=key)


def _whose():
    """What's in In, each with whose it is: the word after the last bytes of the picture itself."""
    return {name: _read(f"In/{name}").rsplit(b" ", 1)[-1].decode() for name in _names("In")}


def _plays(cl, photo):
    """The clip that OneNAS plays with this photo in In."""
    i = _rows("SELECT id FROM items WHERE path = %s", f"In/{photo}")[0]["id"]
    clip = cl.get(f"/api/items/{i}").json().get("live_id")
    return clip and os.path.basename(_rows("SELECT path FROM items WHERE id = %s", clip)[0]["path"])


@pytest.mark.parametrize("way", ARRIVES)
def test_a_live_photos_clip_gets_the_number_of_its_photo(cl, way):
    """A Live Photo is a photo and a clip of one name. The photo's was taken and it became "IMG_7 (2).HEIC"; the clip's was free
    and it stayed IMG_7.MOV: it played with somebody else's photo, and the new one had none. Nothing here says when it was
    taken: then a clip goes with the photo that came last of those that have none."""
    send, ann = _arrives(cl, way), _file("In/IMG_7.HEIC", b"photo ann")
    for name in ("IMG_7.HEIC", "IMG_7.MOV"):
        assert send(name, b"a half of bob").status_code == 200
    assert _whose() == {"IMG_7.HEIC": "ann", "IMG_7 (2).HEIC": "bob", "IMG_7 (2).MOV": "bob"}
    assert _plays(cl, "IMG_7.HEIC") is None and _plays(cl, "IMG_7 (2).HEIC") == "IMG_7 (2).MOV" and ann
    # and where nothing is in the way both keep their name, whichever of them comes first
    for name in ("IMG_8.HEIC", "IMG_8.MOV", "IMG_9.MOV", "IMG_9.HEIC"):
        assert send(name, b"a half of bob").status_code == 200
    assert _names("In")[3:] == ["IMG_8.HEIC", "IMG_8.MOV", "IMG_9.HEIC", "IMG_9.MOV"]
    # sent a second time from a phone, since the answer got lost, it's stored once
    if way == "a phone":
        from onenas import phone
        before = _names("In")
        for _ in range(2):
            r = send("IMG_7.MOV", b"a half of bob")
            assert (r.status_code, r.json()["name"]) == (200, "IMG_7 (2).MOV") and _names("In") == before
            phone._stored.clear()       # OneNAS was restarted


ANN, BOB = "10:00:00", "12:30:15"


@FFMPEG
@pytest.mark.parametrize("way", ARRIVES)
@pytest.mark.parametrize("there, come, want", [
    # whichever half comes first, and whatever of the first picture is there already
    (["IMG_7.JPG"], ["IMG_7.JPG", "IMG_7.MOV"], {"IMG_7.JPG": "ann", "IMG_7 (2).JPG": "bob", "IMG_7 (2).MOV": "bob"}),
    (["IMG_7.JPG"], ["IMG_7.MOV", "IMG_7.JPG"], {"IMG_7.JPG": "ann", "IMG_7 (2).JPG": "bob", "IMG_7 (2).MOV": "bob"}),
    (["IMG_7.MOV"], ["IMG_7.JPG", "IMG_7.MOV"], {"IMG_7.MOV": "ann", "IMG_7 (2).JPG": "bob", "IMG_7 (2).MOV": "bob"}),
    # neither name is taken, but a clip would play with both photos
    (["IMG_7.jpeg"], ["IMG_7.JPG", "IMG_7.MOV"], {"IMG_7.jpeg": "ann", "IMG_7 (2).JPG": "bob", "IMG_7 (2).MOV": "bob"})])
def test_the_dates_in_them_tell_whose_clip_it_is(cl, tmp_path_factory, way, there, come, want):
    tmp, send = tmp_path_factory.mktemp("clips"), _arrives(cl, way)

    def half(name, clock, who):
        return _photo(clock, b" " + who) if name.endswith(("JPG", "jpeg")) else _clip(tmp, clock, more=b" " + who)
    for name in there:
        _file(f"In/{name}", half(name, ANN, b"ann"))
    for name in come:
        assert send(name, half(name, BOB, b"bob")).status_code == 200
    assert _whose() == want


@FFMPEG
def test_what_belongs_together_stays_together(cl, tmp_path_factory):
    """A clip that only has the moment in UTC, hours away from the clock its photo goes by; a photo that has lost its date; a
    film with its poster, which isn't a Live Photo; and a second photo made of the first."""
    tmp, send = tmp_path_factory.mktemp("clips"), _arrives(cl, "Browse")
    for name, body in {"a.JPG": _photo("12:30:15"), "a.MP4": _clip(tmp, utc="10:30:14"), "b.MP4": _clip(tmp, utc="10:30:14"), "b.JPG": _photo("12:30:15"),
                       "c.MOV": _clip(tmp, "12:30:15"), "c.JPG": _photo(), "d.JPG": _photo(), "d.MOV": _clip(tmp, "12:30:15"),
                       "film.mp4": _clip(tmp, utc="09:11:12", seconds=12), "film.jpg": _photo("20:21:22"),
                       "poster.jpg": _photo("20:21:22"), "poster.mp4": _clip(tmp, utc="09:11:12", seconds=12),
                       "e.JPG": _photo("12:30:15"), "e.jpeg": _photo("12:30:15"), "e.MOV": _clip(tmp, "12:30:15")}.items():
        assert send(name, body).json()["path"] == f"In/{name}"
    # and with somebody else's photo there, also one that was taken two hours before to the second
    for name, body, now in [("g.JPG", _photo("10:00:00"), "g.JPG"), ("g.JPG", _photo("12:30:15"), "g (2).JPG"), ("g.MP4", _clip(tmp, utc="10:30:14"), "g (2).MP4"),
                            ("h.JPG", _photo("10:30:15"), "h.JPG"), ("h.JPG", _photo("12:30:15"), "h (2).JPG"), ("h.MOV", _clip(tmp, "12:30:15"), "h (2).MOV")]:
        assert send(name, body).json()["path"] == f"In/{now}"


@pytest.mark.parametrize("order", [["IMG_7.HEIC", "IMG_7.MOV"], ["IMG_7.MOV", "IMG_7.HEIC"]])
def test_both_halves_of_a_live_photo_are_moved_to_one_name(cl, order):
    """Moved in Browse, where only the photo's name is taken. Nothing in them says when they were taken, but both were ticked."""
    _file("In/IMG_7.HEIC", b"photo ann")
    ids = [_file(f"Cam/{name}", b"a half of bob") for name in order]
    r = cl.post("/api/fs/move", json={"item_ids": ids, "to": "In"})
    assert r.json() == {"moved": 2, "errors": []}, r.text
    assert _whose() == {"IMG_7.HEIC": "ann", "IMG_7 (2).HEIC": "bob", "IMG_7 (2).MOV": "bob"}
    assert _plays(cl, "IMG_7.HEIC") is None and _plays(cl, "IMG_7 (2).HEIC") == "IMG_7 (2).MOV"
    # a number is one that's free for both: here only the clip's name is taken, and then only the photo's
    for n, name in enumerate(["IMG_8.MOV", "IMG_8 (2).HEIC"]):
        _file(f"In/{name}", b"a half of ann")
    ids = [_file("Cam/" + name.replace("7", "8"), b"a half of bob") for name in order]
    assert cl.post("/api/fs/move", json={"item_ids": ids, "to": "In"}).json()["moved"] == 2
    assert sorted(k for k, v in _whose().items() if v == "bob" and "8" in k) == ["IMG_8 (3).HEIC", "IMG_8 (3).MOV"]
    # where neither is taken, both keep theirs
    os.makedirs(_full("New"))
    ids = [r["id"] for r in _rows("SELECT id FROM items WHERE path LIKE 'In/IMG!_7 (2)%%' ESCAPE '!'")]
    assert cl.post("/api/fs/move", json={"item_ids": ids, "to": "New"}).json()["moved"] == 2
    assert _names("New") == ["IMG_7 (2).HEIC", "IMG_7 (2).MOV"]


@FFMPEG
@pytest.mark.parametrize("way", ["filed from Review", "asked for in Ask"])
def test_a_live_photo_that_is_filed_keeps_its_clip(cl, tmp_path_factory, way):
    """The same where each half is filed by itself: a rule, an automation or Review's yes, and Ask's "move ... to"."""
    from onenas import db, organize
    tmp = tmp_path_factory.mktemp("clips")
    _file("In/IMG_7.JPG", _photo(ANN, b" ann"))
    ids = [_file("Cam/IMG_7.MOV", _clip(tmp, BOB, more=b" bob")), _file("Cam/IMG_7.JPG", _photo(BOB, b" bob"))]
    if way == "asked for in Ask":
        r = cl.post("/api/ask/apply", json={"text": "move IMG_7 to In", "ids": ids, "folder": "Cam"}).json()
        assert (r["done"], r["errors"]) == (2, []), r
    else:
        with db.connect() as c:
            for i in ids:
                it = c.execute("SELECT * FROM items WHERE id = %s", (i,)).fetchone()
                organize.approve(c, organize.propose(c, it, {"confidence": 1.0, "suggested_folder": "In", "suggested_name": "", "reason": "Automation: phone"}))
    assert _whose() == {"IMG_7.JPG": "ann", "IMG_7 (2).JPG": "bob", "IMG_7 (2).MOV": "bob"}


@pytest.mark.parametrize("pattern, now", [("{date}", ["2026-07-04", "2026-07-04 (2)", "2026-07-04 (3)", "2026-07-04 (4)"]),
                                          ("Trip {n:2}", ["Trip 01", "Trip 02", "Trip 03", "Trip 04"])])
@pytest.mark.parametrize("ends", [["HEIC", "MOV"], ["MOV", "HEIC"]])
def test_a_live_photo_renamed_with_others_keeps_its_clip(cl, pattern, now, ends):
    """Many renamed at once by a pattern, where only some of the photos have a clip. Each half was numbered by itself: by the date a
    clip played with the photo before its own, and with a counter every Live Photo fell apart."""
    ids = [_file(f"In/IMG_{n}.{end}", b"a half of p%d" % n) for n in (1, 2, 3, 4) for end in ends if (n, end) not in ((1, "MOV"), (4, "HEIC"))]
    was = _rows("UPDATE items SET doc_date = '2026-07-04' RETURNING path") and _whose()
    said = cl.post("/api/rename/preview", json={"ids": ids, "pattern": pattern}).json()
    assert [r["id"] for r in said["rows"]] == ids and said["changes"] == 6
    r = cl.post("/api/rename/apply", json={"ids": ids, "pattern": pattern}).json()
    assert (r["done"], r["skipped"]) == (6, [])
    assert _whose() == {f"{now[0]}.HEIC": "p1", f"{now[1]}.HEIC": "p2", f"{now[1]}.MOV": "p2", f"{now[2]}.HEIC": "p3", f"{now[2]}.MOV": "p3", f"{now[3]}.MOV": "p4"}
    assert {os.path.basename(r["to"]) for r in said["rows"]} == set(_whose())
    assert [_plays(cl, f"{n}.HEIC") for n in now[:3]] == [None, f"{now[1]}.MOV", f"{now[2]}.MOV"]
    assert cl.post(f"/api/moves/batch/{r['batch']}/undo").json() == {"done": 6, "skipped": []} and _whose() == was


def test_and_doesnt_take_a_name_that_another_picture_has(cl):
    """The same with what's there already, from an earlier rename by the date. The index says when they were taken."""
    def known(rel, clock=None, length=None):
        i = _file(f"In/{rel}", b"a half of " + (b"ann" if rel.startswith("Day") else b"bob"))
        _rows("UPDATE items SET meta = %s::jsonb WHERE id = %s RETURNING id",
              json.dumps({k: v for k, v in (("DateTimeOriginal", clock and f"2026-07-04T{clock}"), ("Length", length)) if v}), i)
        return i

    def rename(*ids):
        rows = cl.post("/api/rename/preview", json={"ids": ids, "pattern": "Day"}).json()["rows"]
        return [os.path.basename(r["to"]) for r in rows]
    known("Day.HEIC", ANN)
    pair = [known("IMG_1.HEIC", BOB), known("IMG_1.MOV", BOB, "0:03")]
    assert rename(*pair) == ["Day (2).HEIC", "Day (2).MOV"]                 # a number that's free for both
    clip, late, film, unread = known("IMG_2.MOV", BOB, "0:03"), known("IMG_3.MOV", "09:59:58", "0:03"), known("IMG_4.MOV", BOB, "1:10"), known("IMG_5.MOV")
    assert [rename(i) for i in (clip, late, film, unread)] == [["Day (2).MOV"], ["Day.MOV"], ["Day.MOV"], ["Day.MOV"]]
    known("Day (2).JPG", ANN)
    known("Day (2).MOV", ANN, "0:03")
    photo, other = known("IMG_6.jpeg", BOB), known("IMG_7.HEIC", BOB)
    assert rename(photo) == ["Day (3).jpeg"] and rename(*pair, photo, other, film) == [
        "Day (3).HEIC", "Day (3).MOV", "Day (4).jpeg", "Day (5).HEIC", "Day.MOV"]
    # a second photo made of the first goes along, and a film keeps the name of its poster
    pair.append(known("IMG_1.JPG", BOB))
    both = [known("Movie.mp4", BOB, "1:10:00"), known("Movie.jpg", ANN)]
    assert rename(*both, *pair) == ["Day.mp4", "Day.jpg", "Day (3).HEIC", "Day (3).MOV", "Day (3).JPG"]


@FFMPEG
@pytest.mark.parametrize("dated", [True, False])
@pytest.mark.parametrize("order", [["IMG_7.JPG", "IMG_7.MOV"], ["IMG_7.MOV", "IMG_7.JPG"]])
def test_a_live_photo_put_back_from_the_trash_keeps_its_clip(cl, tmp_path_factory, order, dated):
    """Both halves were in the Trash, and somebody else's photo has their name by now: the clip went back beside that."""
    tmp = tmp_path_factory.mktemp("clips")
    half = {"JPG": _photo(dated and BOB, b" bob"), "MOV": _clip(tmp, dated and BOB, more=b" bob")}
    names = [*order, *(name.replace("7", "8") for name in order)]
    assert cl.post("/api/fs/trash", json={"item_ids": [_file(f"In/{name}", half[name[-3:]]) for name in names]}).json()["trashed"] == 4
    _file("In/IMG_7.JPG", _photo(dated and ANN, b" ann"))
    r = cl.post("/api/trash/restore", json={"paths": [f"_to_delete/In/{name}" for name in names]}).json()
    assert (r["restored"], r["errors"]) == (4, [])
    assert _whose() == {"IMG_7.JPG": "ann", "IMG_7 (2).JPG": "bob", "IMG_7 (2).MOV": "bob", "IMG_8.JPG": "bob", "IMG_8.MOV": "bob"}
    assert [_plays(cl, f"IMG_{n}.JPG") for n in ("7", "7 (2)", "8")] == [None, "IMG_7 (2).MOV", "IMG_8.MOV"]
    # two of one name that went in one after the other and come back at once
    for who, clock in ((b" bob", BOB), (b" ann", ANN)):
        one = {"JPG": _photo(dated and clock, who), "MOV": _clip(tmp, dated and clock, more=who)}
        assert cl.post("/api/fs/trash", json={"item_ids": [_file(f"In/{name.replace('7', '9')}", one[name[-3:]]) for name in order]}).json()["trashed"] == 2
    r = cl.post("/api/trash/restore", json={"paths": [e["path"] for e in cl.get("/api/trash").json()["items"]]}).json()
    now = _whose()
    assert r["restored"] == 4 and {now["IMG_9.JPG"], now["IMG_9 (2).JPG"]} == {"ann", "bob"}
    assert now["IMG_9.JPG"] == now["IMG_9.MOV"] and now["IMG_9 (2).JPG"] == now["IMG_9 (2).MOV"]


@FFMPEG
@pytest.mark.parametrize("one_by_one", [False, True])
def test_and_doesnt_come_back_with_the_photo_it_lies_beside_in_there(cl, tmp_path_factory, one_by_one):
    """Somebody else's photo of that name went in before, without a clip: in the Trash the clip is beside that one."""
    tmp = tmp_path_factory.mktemp("clips")
    for halves in ({"JPG": _photo(ANN, b" ann")}, {"JPG": _photo(BOB, b" bob"), "MOV": _clip(tmp, BOB, more=b" bob")}):
        assert cl.post("/api/fs/trash", json={"item_ids": [_file(f"In/IMG_7.{end}", body) for end, body in halves.items()]}).json()["errors"] == []
    paths = [f"_to_delete/In/{name}" for name in ("IMG_7.JPG", "IMG_7.MOV", "IMG_7 (2).JPG")]
    for some in ([[p] for p in paths] if one_by_one else [paths]):
        assert cl.post("/api/trash/restore", json={"paths": some}).json()["errors"] == []
    assert _whose() == {"IMG_7.JPG": "ann", "IMG_7 (2).JPG": "bob", "IMG_7 (2).MOV": "bob"} and _plays(cl, "IMG_7.JPG") is None


# ---------------------------------------------------------------- what the disk refuses
def _page(cl, monkeypatch, tmp_path_factory):
    """A photographed page waiting in the cache, as a save names it: all of the photo is the page."""
    from PIL import Image
    monkeypatch.setenv("CACHE_DIR", str(tmp_path_factory.getbasetemp() / "y8-cache"))
    b = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(b, "JPEG")
    r = cl.post("/api/capture/page", content=b.getvalue(), headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 200, r.text
    return {"id": r.json()["id"], "corners": [[0, 0], [1, 0], [1, 1], [0, 1]]}


def _pdf(words="A page"):
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(72, 720, words)
    c.showPage()
    c.save()
    return b.getvalue()


@pytest.mark.parametrize("way", ["an upload link", "a phone", "a scan", "the PDF tools"])
def test_a_full_nas_says_so_whoever_sends(cl, monkeypatch, tmp_path_factory, way):
    """Browse's upload says "The NAS is full"; the other ways in were a server error without a word. None of what they say
    is a 403, which the phone's photo backup takes to mean that this account may not add files."""
    from onenas import files, organize
    os.makedirs(_full("Docs"))
    if way in ("an upload link", "a phone"):
        send = _arrives(cl, way)
        go = lambda: send("a.txt", b"x" * 5000)
    elif way == "a scan":
        page = _page(cl, monkeypatch, tmp_path_factory)
        go = lambda: cl.post("/api/capture/save", json={"pages": [page], "name": "Paper", "folder": "In"})
    else:
        doc = _file("Docs/doc.pdf", _pdf())
        go = lambda: cl.post("/api/pdf/save", json={"name": "one", "folder": "In", "pages": [{"item": doc, "page": 0}]})

    def no(code):
        def refuses(*a, **k):
            raise OSError(code, os.strerror(code))
        return refuses

    class Full(io.FileIO):              # a file on a disk with no room left
        write = no(errno.ENOSPC)
    for code, status, words in ((errno.ENOSPC, 507, "The NAS is full"), (errno.EACCES, 500, "The NAS couldn't write there (Permission denied)."),
                                (errno.ENOENT, 409, "That folder isn't there any more. It may have been moved or renamed just now.")):
        for where, name in ((files.tempfile, "mkstemp"), (organize, "place")):
            with monkeypatch.context() as m:
                m.setattr(where, name, no(code))
                r = go()
                assert (r.status_code, r.json()) == (status, {"detail": words}) and _names("In") == [], (name, r.text)
    with monkeypatch.context() as m:
        m.setattr(os, "fdopen", lambda fd, mode: Full(fd, "w"))
        r = go()
        assert (r.status_code, r.json()) == (507, {"detail": "The NAS is full"}) and _names("In") == [], r.text
    with monkeypatch.context() as m:    # nor for a folder that has to be made first: the phone's, or the one of who sends through a link
        m.setattr(os, "mkdir", no(errno.ENOSPC))
        if way == "a phone":
            os.rmdir(_full("In"))
            assert (r := go()).status_code == 507, r.text
        elif way == "an upload link":
            named = _link(cl, ask_name=True)
            r = _anon().put(named, params={"name": "a.txt", "who": "Kit"}, content=b"x")
            assert (r.status_code, r.json()) == (507, {"detail": "The NAS is full"}) and _names("In") == [], r.text
        elif way == "a scan":           # nor for the photo of a page, which waits in OneNAS's own folder
            from PIL import Image
            photo = _photo()
            m.setattr(Image.Image, "save", no(errno.ENOSPC))
            r = cl.post("/api/capture/page", content=photo, headers={"Content-Type": "image/jpeg"})
            assert (r.status_code, r.json()) == (507, {"detail": "The NAS is full"}), r.text
    assert go().status_code == 200 and len(_names("In")) == 1


# ---------------------------------------------------------------- what OneNAS was still writing when it was stopped
def _scan():
    from onenas import db, scanner
    with db.connect() as c:
        scanner.scan(c)


def _hourly(monkeypatch, later=0.0):
    """What the web container does every hour (files.start), `later` days from now."""
    from onenas import files

    class Over(Exception):
        pass

    def sleep(seconds):
        if seconds >= 3600:
            raise Over

    def thread(target, **_):
        def start():
            with pytest.raises(Over):
                target()
        return SimpleNamespace(start=start)
    with monkeypatch.context() as m:
        m.setattr(files, "time", SimpleNamespace(sleep=sleep, monotonic=time.monotonic, time=lambda: time.time() + later * 86400))
        m.setattr(files, "threading", SimpleNamespace(Thread=thread))
        files.start()


def _under(rel="."):
    """Every file under a folder, with what's in it."""
    top = _full(rel)
    return {os.path.relpath(os.path.join(d, f), top): open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(top) for f in fs}


def test_what_was_never_finished_goes_into_the_trash(cl, monkeypatch):
    """An upload, a mail's attachment and a copy from another drive have a hidden name until all of them is there. When OneNAS was
    stopped in the middle of one, it kept that name: no list shows it and no scan counts it, so it took up room for good."""
    half = {"Docs/.onenas-upload-k3j_9abc": b"half a film", ".onenas-upload-00000000": b"half at the top", "Docs/.onenas-mail-abcdefgh": b"half a bill",
            "Docs/.onenas-moving-7/Film/film.mkv": b"half of another film", "Scans/.onenas-qwertyui/page.png": b"a page"}
    own = {"Docs/letter.txt": b"mine", "Docs/.onenas-upload-notes.txt": b"mine", "Docs/.onenas-upload-A3J_9ABC": b"mine", "Docs/.onenas-uploads": b"mine",
           "Docs/.onenas-moving-house/list.txt": b"mine", "Docs/.onenas-notebook/page.txt": b"mine", ".onenas-versions/ab/abcdef": b"an earlier version"}
    for rel, body in (half | own).items():
        _write(rel, body)
    _scan()
    _hourly(monkeypatch, 1.9)
    assert _under() == half | own               # it may be written to right now
    _hourly(monkeypatch, 2.1)
    left = _under()
    assert {p: b for p, b in left.items() if not p.startswith("_to_delete/")} == own
    assert sorted(left.values()) == sorted((half | own).values())               # and nothing is deleted
    today = time.strftime("%Y-%m-%d")
    there = {e["from"]: e for e in cl.get("/api/trash").json()["items"]}
    assert sorted(there) == [f"Docs/Unfinished attachment {today}", f"Docs/Unfinished copy {today}", f"Docs/Unfinished upload {today}",
                             f"Scans/Unfinished copy {today}", f"Unfinished upload {today}"]
    assert there[f"Docs/Unfinished copy {today}"]["folder"] and there[f"Docs/Unfinished copy {today}"]["bytes"] == len(b"half of another film")
    # Somebody wants a look at one after all: it's a file like any other then
    back = cl.post("/api/trash/restore", json={"paths": [there[f"Docs/Unfinished upload {today}"]["path"]]}).json()
    assert back["paths"] == [f"Docs/Unfinished upload {today}"] and _read(back["paths"][0]) == b"half a film"
    assert os.stat(_full(back["paths"][0])).st_mode & 0o777 == os.stat(_full("Docs")).st_mode & 0o666
    _scan()
    _hourly(monkeypatch, 9)
    assert _read(back["paths"][0]) == b"half a film" and len(cl.get("/api/trash").json()["items"]) == 4
    said = _rows("SELECT kind, detail, who FROM activity WHERE detail LIKE %s", "%never finished%")
    assert [(r["kind"], r["who"]) for r in said] == [("move", "")] and said[0]["detail"].startswith("Put 5 things into the Trash that were never finished:")


def test_and_so_does_what_an_earlier_version_never_finished(cl, monkeypatch):
    """Up to 0.23.20 the copy of a file had no folder around it, and an attachment was called what it was going to be called."""
    half = {"Docs/.onenas-moving-7": b"half a film", "In/.onenas-2026-12-01 Bank - bill for May.pdf.part": b"half a bill"}
    own = {"Docs/.onenas-moving-7.txt": b"mine", "In/.onenas-bill.pdf.part": b"mine", "In/2026-12-01 Bank - bill.pdf.part": b"mine",
           "In/.onenas-2026-12-01 Bank - bills.part/May.pdf": b"mine"}
    for rel, body in (half | own).items():
        _write(rel, body)
    _scan()
    _hourly(monkeypatch, 1.9)
    assert _under() == half | own
    _hourly(monkeypatch, 2.1)
    left = _under()
    assert {p: b for p, b in left.items() if not p.startswith("_to_delete/")} == own and sorted(left.values()) == sorted((half | own).values())
    today = time.strftime("%Y-%m-%d")
    assert sorted(e["from"] for e in cl.get("/api/trash").json()["items"]) == [f"Docs/Unfinished copy {today}", f"In/Unfinished attachment {today}"]


def test_what_isnt_finished_yet_is_left_alone(cl, monkeypatch):
    """What's still being written, a copy whose move waits for its drive, what's in a folder locked since the scan, and all of it
    while OneNAS is on hold."""
    from onenas import changes, db, storage
    left = ["Docs/.onenas-upload-aaaaaaaa", "Docs/.onenas-moving-7/film.mkv", "Docs/.onenas-moving-8/Box/new.mkv", "Safe/.onenas-upload-bbbbbbbb",
            "Scans/.onenas-upload-cccccccc", "Moved/Sub/.onenas-upload-dddddddd"]
    for rel in left:
        _write(rel, rel.encode())
    now = time.time() + 5 * 86400                       # both are days old, and there has just been more of them
    for rel in (left[0], left[2]):
        os.utime(_full(rel), (now - 60, now - 60))
    monkeypatch.setattr(storage, "offline", lambda c: ["Away"])
    with db.connect() as c:
        c.execute("""INSERT INTO moving (id, what, from_path, to_path) VALUES (7, 'file', 'Away/film.mkv', 'Docs/film.mkv'),
                                                                              (9, 'folder', 'Moved', 'Away/Moved')""")
        _scan()
        assert cl.post("/api/locked", json={"path": "Safe"}).status_code == 200
        changes.hold(c, "A lot has changed")
        _hourly(monkeypatch, 5)
        assert set(_under()) == set(left)
        changes.release(c)
        _hourly(monkeypatch, 5)
    stay = [*left[:4], left[5]]
    assert {p for p in _under() if not p.startswith("_to_delete/")} == set(stay) and [_read(p) for p in stay] == [p.encode() for p in stay]
    assert list(_under("_to_delete").values()) == [left[4].encode()]


# ---------------------------------------------------------------- what a phone sends once more, as the answer got lost
PICTURE = b"\xff\xd8\xff" + b"a picture" * 40


def _sends(cl, monkeypatch):
    """Sends into In with one phone's key, each a second after the last. The words and the name it's answered with."""
    from datetime import datetime, timedelta
    from onenas import phone
    key, clock = _phone(cl), [datetime(2026, 12, 25, 10, 30)]
    monkeypatch.setattr(phone, "datetime", SimpleNamespace(now=lambda: clock[0]))

    def send(body, name="", kind="image/jpeg", key=key):
        clock[0] += timedelta(seconds=1)
        r = _anon().post("/api/send", params={"name": name}, content=body, headers={**key, "Content-Type": kind})
        assert r.status_code == 200, r.text
        return r.json()["message"], r.json()["name"]
    return send


def _move(cl, item, to):
    os.makedirs(_full(to), exist_ok=True)
    assert cl.post("/api/fs/move", json={"item_ids": [item], "to": to}).json()["moved"] == 1


@pytest.mark.parametrize("since", ["without a name", "moved", "renamed", "made searchable", "a big one, and OneNAS was restarted"])
def test_a_second_try_from_a_phone_finds_the_first_wherever_it_is(cl, monkeypatch, since):
    """The NAS had stored it, only the answer got lost. When each try is named after its own second, the first one had another name or
    place by then, or it's too big to be read again and OneNAS was restarted, it was stored once more."""
    from onenas import db, intake, phone
    send = _sends(cl, monkeypatch)
    sent = {"without a name": (PICTURE,), "made searchable": (b"%PDF-1.4 a scan", "scan.pdf", "application/pdf")}.get(since, (PICTURE, "IMG_1.jpg"))
    first = send(*sent)
    (it,) = _rows("SELECT id, path FROM items")
    assert first == ("Saved to In", os.path.basename(it["path"]))
    if since == "moved":
        _move(cl, it["id"], "Photos/2026")
    elif since == "renamed":
        assert cl.post("/api/fs/rename", json={"item_id": it["id"], "name": "Beach.jpg"}).status_code == 200
    elif since == "made searchable":
        monkeypatch.setattr(intake, "pdf_needs_ocr", lambda full: True)
        monkeypatch.setattr(intake, "_ocrmypdf", lambda src, dst, image=False: _write(os.path.relpath(dst, _full("")), b"%PDF-1.7 with its text"))
        with db.connect() as c:
            assert intake.convert_item(c, it)
    elif since == "a big one, and OneNAS was restarted":
        monkeypatch.setattr(phone, "READ_AGAIN", 64)
        phone._stored.clear()
    there = _under()
    now = {"moved": "Photos/2026/IMG_1.jpg", "renamed": "In/Beach.jpg"}.get(since, it["path"])
    assert send(*sent) == send(*sent) == (f"Saved to {os.path.dirname(now)}", os.path.basename(now))
    assert _under() == there and now in there
    assert [r["path"] for r in _rows("SELECT path FROM items")] == [now] and _rows("SELECT files FROM device_keys")[0]["files"] == 1


@pytest.mark.parametrize("since", ["other bytes", "another name", "another phone", "it's in the Trash", "it was changed", "it isn't there", "a day went by"])
def test_what_isnt_a_second_try_is_stored(cl, monkeypatch, since):
    """A wrong yes would drop what was sent."""
    send = _sends(cl, monkeypatch)
    send(PICTURE, "IMG_1.jpg")
    (it,) = _rows("SELECT id FROM items")
    _move(cl, it["id"], "Photos")
    body, name, more = PICTURE, "IMG_1.jpg", {}
    if since == "other bytes":
        body = PICTURE[:-1] + b"!"
    elif since == "another name":
        name = "IMG_2.jpg"
    elif since == "another phone":
        more = {"key": _phone(cl)}
    elif since == "it's in the Trash":
        assert cl.post("/api/fs/trash", json={"item_ids": [it["id"]]}).json()["trashed"] == 1
    elif since == "it was changed":
        _write("Photos/IMG_1.jpg", PICTURE[:-1] + b"?")
    elif since == "it isn't there":
        os.rename(_full("Photos/IMG_1.jpg"), _full("Photos/Beach.jpg"))         # over the NAS's own file sharing
    else:
        _rows("UPDATE device_sent SET at = at - interval '25 hours' RETURNING 1")
    assert send(body, name, **more) == ("Saved to In", name) and _read(f"In/{name}") == body


def test_a_second_try_isnt_told_of_a_place_its_account_cant_see(cl, monkeypatch):
    """The first has been put where whoever has that phone may not look: it isn't said where, and what came is stored."""
    from onenas import auth
    word, send = "Pa55-word-of-hers", _sends(cl, monkeypatch)
    os.makedirs(_full("Shared"))
    assert cl.post("/api/accounts", json={"name": "Kit", "password": word, "role": "editor", "folders": ["Shared"]}).status_code == 200
    auth.reset_limits()
    kit = _anon()
    assert kit.post("/api/login", json={"name": "Kit", "password": word}).status_code == 200
    key = _phone(kit, "Users/Kit")
    assert send(PICTURE, "IMG_1.jpg", key=key) == ("Saved to Users/Kit", "IMG_1.jpg")
    (it,) = _rows("SELECT id FROM items")
    _move(cl, it["id"], "Shared")
    assert send(PICTURE, "IMG_1.jpg", key=key) == ("Saved to Shared", "IMG_1.jpg") and _names("Users/Kit") == []
    _move(cl, it["id"], "Taxes")
    assert send(PICTURE, "IMG_1.jpg", key=key) == ("Saved to Users/Kit", "IMG_1.jpg") and _names("Users/Kit") == _names("Taxes") == ["IMG_1.jpg"]


def test_the_same_words_later_in_the_day_are_another_note(cl, monkeypatch):
    """"I'm home", sent by a shortcut twice a day: each is a note with its own time. Only a moment later it's a second try."""
    send = _sends(cl, monkeypatch)
    send(b"I'm home", kind="text/plain")
    assert send(b"I'm home", kind="text/plain")[1] == "Note 2026-12-25 10.30.01.txt" and len(_names("In")) == 1
    _rows("UPDATE device_sent SET at = at - interval '1 hour' RETURNING 1")
    assert send(b"I'm home", kind="text/plain")[1] == "Note 2026-12-25 10.30.03.txt" and len(_names("In")) == 2


# ---------------------------------------------------------------- a folder called "Old ", while it's off the disk
NONE_THERE = "There's no folder called “Docs/Old ” right now. Its drive may be unplugged, or it was renamed."


@pytest.fixture()
def away(cl):
    """Docs has two folders, "Old " and "Old". The first one goes, as when its drive is unplugged, or comes back."""
    for d in ("Docs/Old ", "Docs/Old"):
        os.makedirs(_full(d))

    def go(back=False):
        os.rename(*(map(_full, ("Gone", "Docs/Old ")) if back else map(_full, ("Docs/Old ", "Gone"))))
    return go


def _suggested():
    return [r["to_path"] for r in _rows("SELECT to_path FROM suggestions ORDER BY id")]


@pytest.mark.parametrize("way", ["a rule", "a rule for the files that are here", "an automation"])
def test_what_files_into_a_folder_thats_away_leaves_its_neighbour_alone(cl, away, monkeypatch, way):
    """The folder was saved by the very name it has, space and all. While it was away, its name was tidied like something somebody
    typed, and the files went into the folder beside it."""
    from onenas import automations, config, db, reading
    monkeypatch.setattr(config, "OLLAMA_URL", "")
    if way == "an automation":
        made = cl.post("/api/automations", json={"name": "Bills", "match": {"field": "name", "pattern": "bill"}, "actions": {"folder": "Docs/Old "}})
    else:
        made = cl.post("/api/rules", json={"name": "Bills", "field": "name", "match_type": "contains", "pattern": "bill", "target_folder": "Docs/Old "})
    assert made.status_code == 200, made.text

    def comes(name):
        i = _file(f"In/{name}")
        with db.connect() as c:
            if way == "an automation":
                assert automations.next_batch(c) == 1
                return c.execute("SELECT said FROM automation_runs WHERE item_id = %s", (i,)).fetchone()["said"]
            if way == "a rule":
                c.execute("UPDATE items SET status = 'extracted', text_content = 'a bill' WHERE id = %s", (i,))
                assert reading.process_batch(c, []) == 1
                return (c.execute("SELECT detail FROM activity WHERE detail LIKE 'Rule%%' ORDER BY id DESC LIMIT 1").fetchone() or {"detail": ""})["detail"]
        r = cl.post(f"/api/rules/{made.json()['id']}/apply")
        return r.json()["detail"] if r.status_code == 409 else r.json()
    away()
    said = comes("bill 1.txt")
    assert _suggested() == [] and _names("In") == ["bill 1.txt"] and _names("Docs") == ["Old"] and _names("Docs/Old") == []
    assert said == {"a rule": f"Rule “Bills” can't file anything. {NONE_THERE}", "an automation": f"no move: {NONE_THERE}"}.get(way, NONE_THERE)
    away(back=True)
    said = comes("bill 2.txt")
    if way == "an automation":
        assert said == "moved to Docs/Old " and _names("Docs/Old ") == ["bill 2.txt"]
    else:
        assert "Docs/Old /bill 2.txt" in _suggested()


def test_a_scan_for_a_folder_thats_away_waits_for_another_one(cl, away, monkeypatch, tmp_path_factory):
    """Scan's own option. What's typed is tidied still, when it's saved and when it's sent."""
    page = _page(cl, monkeypatch, tmp_path_factory)
    save = lambda folder: cl.post("/api/capture/save", json={"pages": [page], "name": "Paper", "folder": folder})
    assert cl.put("/api/prefs", json={"scan.folder": "Docs/Old "}).json()["prefs"]["scan.folder"] == "Docs/Old "
    away()
    r = save("Docs/Old ")
    assert (r.status_code, r.json()) == (409, {"detail": NONE_THERE}) and _names("Docs") == ["Old"] and _names("Docs/Old") == []
    away(back=True)
    assert save("Docs/Old ").json()["path"] == "Docs/Old /Paper.pdf"
    page = _page(cl, monkeypatch, tmp_path_factory)
    assert save("In ").json()["path"] == "In/Paper.pdf"
    # an earlier version kept what was typed on a Windows computer as it was, and scans go there as before
    page = _page(cl, monkeypatch, tmp_path_factory)
    _rows("UPDATE ui_prefs SET prefs = jsonb_set(prefs, '{scan.folder}', %s) RETURNING 1", json.dumps("Docs\\Scans"))
    assert save("Docs\\Scans").json()["path"] == "Docs/Scans/Paper.pdf"


def test_nor_is_its_neighbour_suggested(cl, away):
    """By the files like it, whose folder is known while the drive is away. Nor does Review make a rule for the neighbour."""
    from onenas import db, organize
    i = _file("In/bill.txt")
    with db.connect() as c:
        it = c.execute("SELECT * FROM items WHERE id = %s", (i,)).fetchone()
        s = c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence) VALUES (%s, 'In/bill.txt', 'Docs/Old /bill.txt', 0.9) RETURNING id", (i,)).fetchone()["id"]
        c.execute("UPDATE items SET correspondent = 'Piedmont Power' WHERE id = %s", (i,))
    away()
    assert cl.get(f"/api/suggestions/{s}/rule").json()["folder"] == "Docs/Old "
    _rows("DELETE FROM suggestions RETURNING 1")
    with db.connect() as c:
        organize.propose(c, it, {"confidence": 0.9, "suggested_folder": "Docs/Old ", "suggested_name": "", "reason": "3 files like this one are in Docs/Old "})
        assert _suggested() == []
        organize.propose(c, it, {"confidence": 0.9, "suggested_folder": "Docs/New", "suggested_name": "", "reason": "It's a bill"})
        assert _suggested() == ["Docs/New/bill.txt"]


@pytest.mark.parametrize("typed", ["Docs\\New", "\\Docs\\New", "Docs\\{year}"])
def test_an_automation_from_an_earlier_version_goes_on_filing(cl, typed):
    """Up to v0.23.20 an automation's folder was kept the way it was typed, and tidied each time it was used."""
    from onenas import automations, db
    os.makedirs(_full("Docs"))
    _rows("INSERT INTO automations (name, enabled, match, actions) VALUES ('Bills', true, %s, %s) RETURNING 1",
          json.dumps({"field": "name", "match_type": "contains", "pattern": "bill", "folder": "", "category": ""}), json.dumps({"folder": typed, "review": False}))
    i = _file("In/bill.txt")
    to = "Docs/New" if "New" in typed else f"Docs/{time.strftime('%Y')}"
    with db.connect() as c:
        assert automations.next_batch(c) == 1
        assert c.execute("SELECT said FROM automation_runs WHERE item_id = %s", (i,)).fetchone()["said"] == f"moved to {to}"
    assert _names(to) == ["bill.txt"]


@pytest.mark.parametrize("says", ["Docs/New", "Docs\\New", "/Docs/New/"])
def test_what_the_ai_writes_is_tidied_as_before(cl, monkeypatch, says):
    """It's shown the folders, but writes the name of one itself, as somebody would who types it."""
    from onenas import config, db, meaning, reading
    client(addons=("ai",))
    from addon_ai import ollama
    os.makedirs(_full("Docs/New"))
    i = _file("In/bill.txt")
    _rows("UPDATE items SET status = 'extracted', text_content = %s WHERE id = %s RETURNING 1",
          "Piedmont Power. Your electric bill for March 2026. Energy charge 1,012 kWh. Total amount due $131.60 by April 3, 2026.", i)
    monkeypatch.setattr(ollama, "classify", lambda item, places: {
        "summary": "A power bill.", "title": "Power bill", "doc_type": "bill", "correspondent": "Piedmont Power", "amount": None, "doc_date": None, "expires": None,
        "category": None, "tags": [], "suggested_folder": says, "suggested_name": "", "confidence": 0.95, "reason": "It's a bill"})
    monkeypatch.setattr(ollama, "embed", lambda t, kind="document": [0.1] * config.EMBED_DIM)
    monkeypatch.setattr(meaning, "ready", lambda: False)
    with db.connect() as c:
        assert reading.process_batch(c, ["Docs", "Docs/New", "In"]) == 1
    assert [os.path.dirname(to) for to in _suggested()] == ["Docs/New"]


# ---------------------------------------------------------------- links whose maker isn't known any more
OLD_NAME = "Nobody can use it: no account is called “Kit” any more. Turn it off and make a new one."


@pytest.fixture()
def kits(cl):
    """Kit's links into a folder: one to send files with, one to see them. And who signed in as Kit."""
    from onenas import auth
    _file("Trip/a.txt")
    word = "Pa55-word-of-hers"
    assert cl.post("/api/accounts", json={"name": "Kit", "password": word, "role": "editor"}).status_code == 200
    auth.reset_limits()
    kit = _anon()
    assert kit.post("/api/login", json={"name": "Kit", "password": word}).status_code == 200
    see = kit.post("/api/shares", json={"path": "Trip"}).json()["url"]
    return SimpleNamespace(kit=kit, send=_link(kit, "Trip"), see=see[see.index("/s/"):], id=cl.get("/api/accounts").json()[0]["id"])


LISTS = ("/api/upload-links", "/api/shares")


def _said(who):
    """What the two lists of links say of each link: whether it's live, and why nobody can use it all the same. Its address
    is there to copy for as long as it works, and no longer."""
    lists = [who.get(at).json() for at in LISTS]
    assert not [x for rows in lists for x in rows if "token" in x or bool(x["url"]) != (x["live"] and "stopped" not in x)]
    return [[(x["live"], x.get("stopped")) for x in rows] for rows in lists]


def _work(links):
    """Whether they do: the page to send files with, a file sent, and the page that shows some."""
    return [_anon().get(links.send.removesuffix("/file")).status_code, _anon().put(links.send, params={"name": "b.txt"}, content=b"b").status_code,
            _anon().get(links.see).status_code]


def test_the_lists_say_when_nobody_knows_any_more_who_made_a_link(cl, kits):
    """A link knows its maker by the name. Before links went along with an account's new name, it was left with the old one: it's
    refused, and rightly, as nobody knows whose it was. But the lists went on calling it live, with its address to copy."""
    assert _work(kits) == [200, 200, 200] and _said(cl) == _said(kits.kit) == [[(True, None)]] * 2
    _rows("UPDATE users SET name = 'Kitty' RETURNING 1")        # the way an older OneNAS did it: the links stayed behind
    owners = _link(cl, "Trip")                  # has nothing to do with it
    assert _work(kits) == [404] * 3 and _said(cl) == [[(True, None), (True, OLD_NAME)], [(True, OLD_NAME)]]
    assert _anon().put(owners, params={"name": "c.txt"}, content=b"c").status_code == 200
    for at in LISTS:                            # as it says: it can be turned off, and nothing is said of it then
        assert cl.post(f"{at}/{cl.get(at).json()[-1]['id']}/end").status_code == 200
    assert _said(cl) == [[(True, None), (False, None)], [(False, None)]]


def test_and_while_its_maker_may_not_make_one(cl, kits):
    """That's so for a while, and it works again after it."""
    change = lambda **to: cl.put(f"/api/accounts/{kits.id}", json=to).status_code
    for to, back, why in (({"disabled": True}, {"disabled": False}, "is turned off"), ({"role": "viewer"}, {"role": "editor"}, "may not make links"),
                          ({"rights": ["add", "organize"]}, {"level": "editor"}, "may not make links")):
        assert change(**to) == 200 and _work(kits) == [404] * 3 and _said(cl) == [[(True, f"Nobody can use it while Kit's account {why}.")]] * 2
        assert change(**back) == 200 and _work(kits) == [200] * 3 and _said(cl) == [[(True, None)]] * 2
    assert change(folders=["Trip"]) == 200 and _work(kits) == [200] * 3          # it's in there that it may


def test_and_when_its_maker_cant_open_what_it_points_to_any_more(cl, kits):
    """The third thing a link stops by without having ended."""
    _file("Attic/a.txt"), _file("Users/Ann/Trip/a.txt")
    _rows("INSERT INTO folder_shares (path, user_id, from_who) VALUES ('Users/Ann/Trip', %s, 'owner') RETURNING 1", kits.id)
    assert cl.post("/api/accounts", json={"name": "Ann", "password": "An0ther-word-of-his", "role": "viewer"}).status_code == 200
    assert kits.kit.post("/api/upload-links", json={"folder": "Users/Ann/Trip"}).status_code == 403         # that's shared with Kit to look at
    into = _link(kits.kit, "Attic")
    send = lambda: _anon().put(into, params={"name": "b.txt"}, content=b"b").status_code
    assert send() == 200 and _said(cl) == [[(True, None)] * 2, [(True, None)]]
    assert cl.put(f"/api/accounts/{kits.id}", json={"folders": ["Trip"]}).status_code == 200
    assert send() == 409 and _said(cl) == [[(True, "Nobody can use it while Kit's account can't open what it points to."), (True, None)], [(True, None)]]


@pytest.mark.parametrize("renamed", [False, True], ids=["a new account", "one that gets another name"])
def test_links_left_under_a_name_arent_whose_it_is_next(cl, kits, renamed):
    """They're somebody else's. They would have worked again, for whatever is in the next one's folders by those names."""
    from onenas import auth
    word = "An0ther-word-of-his"
    _rows("UPDATE users SET name = 'Kitty' RETURNING 1")
    assert _work(kits) == [404] * 3
    uid = cl.post("/api/accounts", json={"name": "Bob" if renamed else "Kit", "password": word, "role": "editor"}).json()["id"]
    auth.reset_limits()
    him = _anon()
    assert him.post("/api/login", json={"name": "Bob" if renamed else "Kit", "password": word}).status_code == 200
    his = _link(him, "Trip")
    if renamed:
        assert cl.put(f"/api/accounts/{uid}", json={"name": "Kit"}).status_code == 200
    assert _work(kits) == [404] * 3 and _said(cl) == _said(him) == [[(True, None), (False, None)], [(False, None)]]
    assert _anon().put(his, params={"name": "c.txt"}, content=b"c").status_code == 200
