"""Late fixes to the web app: an album that can't be read, Settings' sections, Drives & folders, the menu's options.
The web app has no tests of its own, so what only a browser runs is pinned here by reading its source (as
test_fixes_x9.py does), and whatever it leans on at the NAS is run for real."""
import os
import re

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"
T7 = "/mnt/@usb/sdc1"


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _static(name):
    """A file the web app is served with as it is (its styles)."""
    with open(os.path.join(ROOT, "app", "onenas", "static", name), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    """Signed in as the owner of a NAS with folders of its own (as in test_fixes_v5.py). Its main folder is on /volume1."""
    reset_db()
    from onenas import config, storage
    (tmp_path / "files").mkdir()
    (tmp_path / "state" / "storage").mkdir(parents=True)
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "files"))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NAS_ROOT", "/volume1/homes/me")
    (tmp_path / "state" / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    _mounted()
    return client(addons=())


def _mounted(*paths):
    """What the NAS has mounted right now besides /volume1, as health.sh writes it down: a drive at each of these."""
    from onenas import storage
    lines = ["22 1 179:1 / / rw,relatime - ext4 /dev/mmcblk0p1 rw", "40 22 0:37 / /volume1 rw,relatime - btrfs /dev/mapper/vg1-volume_1 rw"]
    lines += [f"{50 + n} 22 8:{33 + 16 * n} / {p} rw,relatime - exfat /dev/disk/by-id/usb-{n} rw" for n, p in enumerate(paths)]
    with open(os.path.join(storage.STATE_DIR, "storage", "mountinfo"), "w") as f:
        f.write("\n".join(lines) + "\n")


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- albums
def test_a_smart_album_that_cant_be_read_still_has_a_page_to_delete_it_from(cl):
    """A smart album kept with a day that doesn't exist (from before the NAS refused those) answers every opening with
    the reason. The web app showed that as a line over the list of albums and drew no page: Rename and Delete album
    are only on that page, so the album could neither be put right nor got rid of."""
    from psycopg.types.json import Jsonb
    from onenas import db
    with db.connect() as c:
        aid = c.execute("INSERT INTO albums (name, owner, smart) VALUES ('Old receipts', 'owner', %s) RETURNING id",
                        (Jsonb({"q": "receipt", "date_from": "2026-13-40"}),)).fetchone()["id"]
    r = cl.get(f"/api/albums/{aid}?offset=0&limit=200")
    assert r.status_code == 400 and r.json()["detail"] == "date_from isn't a date (YYYY-MM-DD)"
    # the list doesn't run the search: the album is on it, with all the page below needs
    card = next(a for a in cl.get("/api/albums").json() if a["id"] == aid)
    assert (card["name"], card["smart"], card["mine"], card["shared_by"]) == ("Old receipts", True, True, None)

    web = _src("albums.ts")
    page = _part(web, "async function viewAlbum(", "\n}\n")
    # an album that can't be opened is looked for on the list, and drawn from there; anything else is said as before
    assert "try { d = await api<AlbumPage>(`/api/albums/${id}?offset=${off}&limit=200`); }" in page
    assert 'const a = more ? undefined : (await api<AlbumCard[]>("/api/albums").catch(() => [])).find(x => x.id === id && x.smart);' in page
    assert page.index("if (!a) throw e;") < page.index("if (here()) unread(a, errText(e));")
    unread = _part(web, "function unread(", "\n}\n")
    assert "${esc(a.name)}" in unread and "${esc(why)}" in unread
    # its two buttons, for whose album it is; and the name Rename offers is this album's, not the last one opened
    assert '${a.mine ? `<span class="right row"><button class="sm" data-act="albumRename" data-id="${a.id}">Rename</button>' in unread
    assert '<button class="sm ghost" data-act="albumDelete" data-id="${a.id}">Delete album</button>' in unread
    assert unread.index("A.page = {") < unread.index("view().innerHTML")
    assert 'prompt("New name:", A.page?.album.name ?? "")' in web

    # and both do their work on an album like this
    assert cl.put(f"/api/albums/{aid}", json={"name": "Receipts"}).status_code == 200
    assert next(a for a in cl.get("/api/albums").json() if a["id"] == aid)["name"] == "Receipts"
    assert cl.delete(f"/api/albums/{aid}").status_code == 200
    assert all(a["id"] != aid for a in cl.get("/api/albums").json())


# ---------------------------------------------------------------- Drives & folders
def test_a_volume_on_the_list_thats_inside_the_main_folder_now_has_a_tick_of_its_own(nas, monkeypatch):
    """The main folder was moved (NAS_ROOT), and a volume that's on the list lies inside it now. Its row had a plain
    tick and no box: Save reads the list from the boxes, so it was never in it, and every Save of the page asked
    whether to stop indexing it. It has a box now, ticked, and its row says what it is: left alone, Save asks
    nothing; unticked, the question comes once."""
    _mounted(T7)
    assert nas.post("/api/storage/drives", json={"drives": [{"path": T7, "name": "T7"}]}).status_code == 200
    monkeypatch.setenv("NAS_ROOT", "/mnt/@usb")
    d = nas.get("/api/storage").json()
    vol = next(v for v in d["volumes"] if v["path"] == T7)
    # still on the NAS's list, under its name, and no longer a volume that can be chosen
    assert d["drives"] == [{"path": T7, "name": "T7"}] and (vol["indexed"], vol["name"], vol["rel"]) == ("inside", "T7", "sdc1")

    s = _src("storage.ts")
    html = _part(s, "export function drivesHTML()", "\n}\n")
    assert "const stuck = !can && st.drives.some(d => d.path === v.path);" in html
    assert '${can || stuck ? `<input type="checkbox" data-drv="${esc(v.path)}" aria-label="Index ${esc(v.path)}" ${v.indexed === "added" || stuck ? "checked" : ""}>`' in html
    assert "${stuck ? `<div class=\"small\">On the list as the folder “${esc(v.name)}”" in html and "untick it to take it off the list" in html
    # it has no box for its name, which can't be changed: the list keeps the one the NAS has
    ticked = _part(s, "function chosen()", "\n}\n")
    assert "name: (n?.value ?? drawn.find(d => d.path === c.dataset.drv)?.name ?? \"\").trim()" in ticked
    assert "!same(want, drawn)" in _part(s, "export async function saveDrivesIfChanged()", "\n}\n")

    # The NAS takes no list with it: pressed with it still ticked, the button says so in the page's own words
    r = nas.post("/api/storage/drives", json={"drives": [{"path": T7, "name": "T7"}]})
    assert r.status_code == 400 and r.json()["detail"] == f"{T7} isn't a volume OneNAS can add"
    send = _part(s, "async function applyDrives(", "\n}\n")
    assert 'const stuck = want.find(d => S.stor?.volumes.some(v => v.path === d.path && v.indexed !== "no" && v.indexed !== "added"));' in send
    assert "Untick it, then press the button again." in send
    assert send.index("if (stuck) throw new Error(") < send.index("forgets(want)") < send.index('api("/api/storage/drives"')
    # and taking it off, which the page asks about as for any other volume, is what the NAS does take
    assert nas.post("/api/storage/drives", json={"drives": []}).status_code == 200
    assert nas.get("/api/storage").json()["drives"] == []


# ---------------------------------------------------------------- a toolbar's buttons
def test_a_toolbars_buttons_go_on_to_a_second_line_when_they_dont_fit():
    """Browse has up to ten buttons on the right of its toolbar. In a window some 1,000 px wide, and on a phone, they stayed on
    one line that ran off the page's right edge, and the whole page could be pushed sideways. System check had the answer,
    for itself alone."""
    css = _static("app.css")
    assert ".row{display:flex;gap:8px;align-items:center}" in css                 # a row is one line, wherever else it's used
    # a toolbar's own buttons on the right go on to the next line, and stay on the right there
    assert "\n.toolbar>.right.row{flex-wrap:wrap;justify-content:flex-end}\n" in css
    assert css.index("\n.toolbar{display:flex;") < css.index("\n.toolbar>.right.row{")
    # that's where Browse has them, and the other pages with buttons on the right of their toolbar
    bar = _part(_src("browse.ts"), '<div class="toolbar">', "\n    ${dfold.length")
    assert '\n      <span class="right row">${layoutButtons()}' in bar and bar.count("<div") == 1
    for name in ("albums.ts", "search.ts", "trash.ts", "pdf.ts", "status.ts", "people.ts"):
        assert '<span class="right row">' in _src(name), name
