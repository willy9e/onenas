"""Files on their way in from Browse, upload links, phones and scans, and what's left of them when something goes
wrong on the way (files.py, uploads.py, phone.py, capture.py, organize.py)."""
import asyncio
import json
import os
import time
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
    r = cl.post("/api/phone", json={"name": "Tyler's iPhone", "folder": folder})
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
    monkeypatch.setattr(files, "SILENCE", 1.5, raising=False)
    how, other = _sending(cl, "an upload link"), _sending(cl, "an upload link")

    async def party():
        gone = [asyncio.create_task(_send(how, f"guest {n}.mov", [b"half"], silent=True)) for n in range(8)]
        while len(_names("In")) < 8:                # each has its hidden file: all eight are on their way
            await asyncio.sleep(.02)
        assert (await _send(other, "ninth.txt", [b"hello"]))[0] == 503
        assert [(await g)[0] for g in gone] == [408] * 8
        return await _send(other, "ninth.txt", [b"hello"])
    assert _wait(party(), 20)[0] == 200
    assert _names("In") == ["ninth.txt"]
