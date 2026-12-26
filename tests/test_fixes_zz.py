"""Small faults that came to light while the repairs were put together."""
import os

import pytest

from conftest import ROOT, client, reset_db
from onenas import config


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def _put(rel):
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write("x")


def _source(*rel):
    with open(os.path.join(ROOT, *rel), encoding="utf-8") as f:
        return f.read()


def test_an_upload_link_that_was_turned_off_says_when(cl):
    """It was listed as "ended" on the day it would have ended by itself, which was still to come."""
    assert cl.post("/api/fs/folder", json={"path": "", "name": "ZZ"}).status_code == 200
    for title in ("Papers", "Photos"):
        assert cl.post("/api/upload-links", json={"folder": "ZZ", "title": title, "days": 30}).status_code == 200
    off = next(r["id"] for r in cl.get("/api/upload-links").json() if r["title"] == "Photos")
    assert cl.post(f"/api/upload-links/{off}/end").status_code == 200
    on, off = sorted(cl.get("/api/upload-links").json(), key=lambda r: r["title"])
    assert on["live"] and on["revoked_at"] is None
    assert not off["live"] and off["revoked_at"][:10] < off["expires_at"][:10]
    # and the page says that day, not the other
    with open(os.path.join(ROOT, "app", "web", "src", "phone.ts")) as f:
        assert "x.revoked_at ? `turned off ${fmtDate(x.revoked_at)}` : `ended ${fmtDate(x.expires_at)}`" in f.read()


def test_analytics_calls_only_that_free_which_the_disk_does():
    """With just OneNAS's own folder measured, everything else on the disk was listed as "Free": 926 GB of it right
    under "46 GB free". What's in use without having been measured has a name of its own now."""
    with open(os.path.join(ROOT, "app", "web", "src", "analytics.ts")) as f:
        js = f.read()
    bar = js[js.index("export function segbar("):js.index("export function columns(")]
    assert "const rest = disk.total - disk.free - " in bar
    assert '{ name: "Not measured", bytes: rest, look: "rest" }' in bar
    assert '{ name: "Free", bytes: disk.free, look: "free" }' in bar
    assert "segbar(v.groups, disk)" in js
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css")) as f:
        assert ".segbar i.rest,.sw.rest{" in f.read()


def test_a_folder_doesnt_get_a_name_that_the_nas_keeps_for_itself(cl):
    """Browse said that a folder "@Mine" at the top, or "#recycle" anywhere, was made, renamed or moved there, and never showed it:
    lists and scans pass the NAS's own folders by."""
    _put("ZZn/Plain/a.txt"), _put("ZZn/@Mine/b.txt")
    no = (400, "The NAS keeps that name for itself")
    for path, name in (("", "@ZZmine"), ("ZZn", "#recycle"), ("ZZn/Plain", "@eaDir")):
        r = cl.post("/api/fs/folder", json={"path": path, "name": name})
        assert (r.status_code, r.json()["detail"]) == no, (path, name)
        assert not os.path.exists(os.path.join(config.DATA_ROOT, path, name))
    r = cl.post("/api/fs/rename", json={"path": "ZZn/Plain", "name": "#recycle"})
    assert (r.status_code, r.json()["detail"]) == no
    r = cl.post("/api/fs/move", json={"folders": ["ZZn/@Mine"], "to": ""}).json()
    assert r["moved"] == 0 and r["errors"] == [f"ZZn/@Mine: {no[1]}"]
    assert os.path.isfile(os.path.join(config.DATA_ROOT, "ZZn/Plain/a.txt")) and os.path.isfile(os.path.join(config.DATA_ROOT, "ZZn/@Mine/b.txt"))
    # further down a name with an @ is one like any other, and it's listed
    assert cl.post("/api/fs/folder", json={"path": "ZZn", "name": "@Work"}).status_code == 200
    assert {"@Mine", "@Work", "Plain"} <= {f["name"] for f in cl.get("/api/browse", params={"path": "ZZn"}).json()["folders"]}


def test_a_file_dropped_on_another_page_doesnt_go_into_the_folder_seen_last():
    """What takes the files stays on the place that pages are drawn in: once Browse had been open, a file dropped on Photos was
    uploaded into the folder that was seen last."""
    js = _source("app", "web", "src", "browse.ts")
    drop = js[js.index("export function dropUpload("):js.index("/** Why sending a file got no answer")]
    assert 'const browsing = () => onPage("browse")();' in drop
    assert "if (browsing()) uploadFiles(files, where());" in drop and drop.count("uploadFiles(") == 1
    # words dragged into a box on any page stay the box's own business
    assert drop.index("if (!files.length) return;") < drop.index("e.preventDefault();\n    if (browsing())")


def test_a_mark_without_a_word_of_its_own_has_no_chip():
    """What's marked "not a subscription" had a chip that said "undefined"."""
    js = _source("addons", "subscriptions", "web", "subscriptions.ts")
    assert '${STATUS[x.status] ? `<span class="chip">${STATUS[x.status]}</span>` : ""}' in js


def test_travel_says_that_it_knows_the_papers_this_account_can_open():
    """An account that isn't shown somebody's passport read that there's none on the NAS."""
    js = _source("addons", "travel", "web", "travel.ts")
    assert "No passport document you can open mentions them" in js and "No passport document on the NAS" not in js


def test_the_page_of_one_drive_without_a_drive_goes_to_the_list_of_them():
    """Its address without a drive in it read the list as if it were one, and showed the program's own error."""
    js = _source("app", "web", "src", "drive.ts")
    page = js[js.index("export async function viewDrive("):]
    assert page.index('if (!key) return go("status");') < page.index("await api<DriveDetail>")
