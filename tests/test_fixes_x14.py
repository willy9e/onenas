"""Late fixes to the web app: an album that can't be read, Settings' sections, Drives & folders, the menu's options.
The web app has no tests of its own, so what only a browser runs is pinned here by reading its source (as
test_fixes_x9.py does), and whatever it leans on at the NAS is run for real."""
import os

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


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

