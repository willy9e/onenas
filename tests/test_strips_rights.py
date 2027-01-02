"""A frame of a video goes only to someone who may play that video."""
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone

import pytest
from conftest import client, reset_db

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")

PW = "Probe-Horse-77-Long"
ALL = ["add", "organize", "delete", "share", "ask", "addons"]
NOTHING = {"state": "none", "step": 0, "count": 0, "cols": 0, "w": 0, "h": 0}


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("film") / "a.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=70", "-c:v", "libx264",
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", p], check=True, capture_output=True, timeout=120)
    return p


@pytest.fixture
def nas(film, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from nasby import api, auth, config, db, rights, strips
    reset_db()
    owner = client(addons=())
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    shutil.rmtree(strips.DIR, ignore_errors=True)
    pw = auth.hash_password(PW)

    class Nas:
        api_ = owner

        def account(self, name, level="editor", folders=()):
            role, disabled = rights.legacy(level, ALL, list(folders), None, False)
            with db.connect() as c:
                c.execute("INSERT INTO users (name, pw_hash, level, rights, folders, role, disabled) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                          (name, pw, level, ALL, list(folders), role, disabled))
            (tmp_path / "Users" / name).mkdir(parents=True, exist_ok=True)

        def signin(self, name):
            auth.reset_limits()
            t = TestClient(api.app)
            assert t.post("/api/login", json={"name": name, "password": PW}).status_code == 200
            return t

        def file(self, path, sensitive=False):
            full = tmp_path / path
            full.parent.mkdir(parents=True, exist_ok=True)
            if path.endswith(".mp4"):
                shutil.copyfile(film, full)
            else:
                full.write_text("x")
            with db.connect() as c:
                return c.execute("INSERT INTO items (path, name, ext, size, mtime, status, sensitive) VALUES (%s, %s, %s, %s, %s, 'done', %s) RETURNING id",
                                 (path, full.name, full.suffix, full.stat().st_size, datetime.fromtimestamp(full.stat().st_mtime, timezone.utc), sensitive)).fetchone()["id"]

        def make(self, i):
            with db.connect() as c:
                it = c.execute("SELECT id, path, ext, mtime, kind FROM items WHERE id = %s", (i,)).fetchone()
            assert strips.make(it)
    yield Nas()
    for _ in range(600):
        if strips._thread is None:
            break
        time.sleep(0.1)


def codes(who, i):
    return who.get(f"/api/play/{i}/strip").status_code, who.get(f"/api/play/{i}/strip.webp").status_code


def test_asked_made_and_sent(nas):
    i = nas.file("Shared/a.mp4")
    assert nas.api_.get(f"/api/play/{i}").json()["strip"] is True
    assert nas.api_.get(f"/api/play/{i}/strip.webp").status_code == 404
    assert nas.api_.get(f"/api/play/{i}/strip").json() == {**NOTHING, "state": "making"}
    for _ in range(300):
        d = nas.api_.get(f"/api/play/{i}/strip").json()
        if d["state"] != "making":
            break
        time.sleep(0.1)
    assert d == {"state": "ready", "step": 10, "count": 7, "cols": 7, "w": 160, "h": 90}
    r = nas.api_.get(f"/api/play/{i}/strip.webp")
    assert r.status_code == 200 and r.content[8:12] == b"WEBP"
    assert r.headers["content-type"] == "image/webp"
    assert r.headers["cache-control"] == "private, no-store"


def test_owner_admin_editor_and_one_folder(nas):
    i = nas.file("Shared/a.mp4")
    nas.make(i)
    nas.account("Boss", "admin")
    nas.account("Ed")
    nas.account("Kim", folders=["Other"])
    nas.file("Other/x.txt")
    for who in (nas.api_, nas.signin("Boss"), nas.signin("Ed")):
        assert codes(who, i) == (200, 200)
    kim = nas.signin("Kim")
    assert codes(kim, i) == (404, 404)


def test_moved_out_of_an_accounts_folder_with_the_sheet_in_the_cache(nas):
    from nasby import db
    i = nas.file("Other/a.mp4")
    nas.make(i)
    nas.account("Kim", folders=["Other"])
    kim = nas.signin("Kim")
    assert codes(kim, i) == (200, 200)
    with db.connect() as c:
        c.execute("UPDATE items SET path = 'Shared/a.mp4' WHERE id = %s", (i,))
    assert codes(kim, i) == (404, 404)


def test_sensitive_is_refused_as_playing_is(nas):
    from nasby import db
    i = nas.file("Shared/a.mp4", sensitive=True)
    nas.make(i)
    nas.account("Ed")
    ed = nas.signin("Ed")
    assert ed.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert ed.get(f"/api/play/{i}").status_code == 404
    assert codes(ed, i) == (404, 404)
    assert codes(nas.api_, i) == (200, 200)
    with db.connect() as c:
        c.execute("UPDATE items SET sensitive = false WHERE id = %s", (i,))
    assert codes(ed, i) == (200, 200)


def test_a_locked_folder(nas):
    i = nas.file("Vault/a.mp4")
    nas.make(i)
    nas.account("Boss", "admin")
    boss = nas.signin("Boss")
    assert codes(boss, i) == (200, 200)
    assert nas.api_.post("/api/locked", json={"path": "Vault"}).status_code == 200
    boss = nas.signin("Boss")
    assert boss.get(f"/api/play/{i}").status_code == 404
    assert codes(boss, i) == (404, 404)


def test_what_isnt_a_video(nas):
    i = nas.file("Shared/a.txt")
    assert nas.api_.get(f"/api/play/{i}/strip").json() == NOTHING
    assert nas.api_.get(f"/api/play/{i}/strip.webp").status_code == 404
    assert codes(nas.api_, 999999) == (404, 404)
    from nasby import strips
    assert not os.path.exists(strips.DIR) or os.listdir(strips.DIR) == []


def test_the_table():
    from nasby import accounts, rights
    for url in ("/api/play/7/strip", "/api/play/7/strip.webp"):
        assert len(rights.entries("GET", url)) == 1
        assert accounts.allowed({"id": 1, "name": "Bob", "role": "viewer", "level": "viewer", "rights": frozenset(), "folders": ["Shared"]}, "GET", url)
