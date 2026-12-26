"""A second pair of eyes on the last repairs before 0.27.0: what still went wrong after them. Each test here failed before
its correction."""
import os

import pytest

from test_fixes_v3 import T7, nas  # noqa: F401  (a fixture)
from test_fixes_x12 import FILMS, ONENAS, _drives_page, _runs, box, volumes  # noqa: F401  (the last two are fixtures)
from test_last_look_eyes import SCANNER, _anew, _full, _listed, _rows, _scan, _write, cl  # noqa: F401  (the last one is a fixture)


# ---------------------------------------------------------------- the updater, when Docker refuses to start OneNAS
@pytest.mark.parametrize("says", [
    "Error response from daemon: driver failed programming external connectivity on endpoint onenas-web-1 (4e1f):  (iptables failed: iptables --wait -t nat -A DOCKER -p tcp "
    "-d 0/0 --dport 8484 -j DNAT --to-destination 172.18.0.5:8080 ! -i br-4e1f: iptables: No chain/target/match by that name.\n (exit status 1))",
    "Error response from daemon: failed to set up container networking: driver failed programming external connectivity on endpoint onenas-web-1 (4e1f): Unable to enable DIRECT "
    "ACCESS FILTERING - DROP rule:  (iptables failed: iptables --wait -t raw -A PREROUTING -p tcp -d 172.18.0.5 --dport 8080 ! -i br-4e1f -j DROP: iptables v1.8.7 (legacy): "
    "can't initialize iptables table `raw': Table does not exist (do you need to insmod?)\nPerhaps iptables or your kernel needs to be upgraded.\n (exit status 3))"])
def test_when_dockers_firewall_rules_are_gone_the_scanner_isnt_started_anew_every_half_hour(volumes, nas, says):
    """The NAS's firewall was set up anew, or its system is too old for the Docker on it: the pages can't get their port, and it has
    nothing to do with the volumes either. The scanner and the inbox were cut off twice every half hour, without them and with them."""
    volumes.docker(ONENAS.replace("start() {\n", "start() {" + SCANNER + """
  [ -z "$REFUSES" ] || { rm -f "$HOME/onenas"; echo "$REFUSES" >&2; echo "$REFUSES" > "$HOME/stopped"; exit 1; }
""", 1))
    (volumes.at / "scanner").write_text(f"{T7}\n{FILMS}\n")
    (volumes.at / "onenas").unlink()                                    # the NAS has just come on, and Docker started all but the pages
    (volumes.at / "stopped").write_text(says)
    volumes.turn(LATE="0", REFUSES=says)
    assert "OneNAS couldn't be started" in volumes.log() and _anew(volumes) == [], volumes.log()
    assert _drives_page(nas) == (False, None)
    volumes.turn(LATE="0")                                              # Docker was started again
    assert _runs(volumes) == ["v1", T7, FILMS] and _anew(volumes) == [] and _drives_page(nas) == (False, None)


# ---------------------------------------------------------------- programs' own files that somebody sends or puts back
def _known():
    return {r["path"]: (r["id"], r["tags"]) for r in _rows("SELECT id, path, tags FROM items")}


@pytest.mark.parametrize("kind", ["photos", "Documents", ".git"])
def test_a_link_to_a_folder_counts_as_one_for_what_is_sent_too(cl, kind):
    """With a folder called photos beside its compose file, or a .git, a folder isn't an app's to scans, and a link to a folder
    is one for them. For what was sent there, or came back from the Trash, it was no folder: a letter wasn't in the list until
    the next scan, and one that was put back had lost its tags."""
    _write("Pictures of ours/one.jpg", "Stuff/docker-compose.yml", "Stuff/letter.txt")
    os.symlink("../Pictures of ours", _full(f"Stuff/{kind}"))
    _scan()
    assert "Stuff/letter.txt" in _listed()
    r = cl.post("/api/fs/upload", params={"path": "Stuff", "name": "more.txt"}, content=b"sent").json()
    assert r["id"] and "Stuff/more.txt" in _listed()
    _rows("UPDATE items SET tags = '{holiday}' WHERE path = 'Stuff/letter.txt' RETURNING id")
    was = _known()
    assert cl.post("/api/fs/trash", json={"item_ids": [was["Stuff/letter.txt"][0]]}).json()["trashed"] == 1
    assert cl.post("/api/trash/restore", json={"paths": ["_to_delete/Stuff/letter.txt"]}).json()["restored"] == 1
    for _ in range(2):                                                  # and after the next scan
        assert _known() == was
        _scan()


@pytest.mark.parametrize("last", ["Documents", "letter.txt", "compose.yml"])
def test_what_comes_back_in_one_go_is_judged_when_all_of_it_is_there(cl, last):
    """A folder with a compose file is an app's, unless there's one called Documents beside it. Put back from the Trash together,
    the letter came before Documents did: it was taken for the app's at that moment, and its tags were gone for good."""
    things = ["Stuff/compose.yml", "Stuff/letter.txt", "Stuff/Documents"]
    _write("Stuff/compose.yml", "Stuff/letter.txt", "Stuff/Documents/lease.pdf")
    _scan()
    _rows("UPDATE items SET tags = '{holiday}' RETURNING id")
    was = _known()
    files, folder = [was[p][0] for p in things[:2]], things[2:]
    assert cl.post("/api/fs/trash", json={"item_ids": files, "folders": folder}).json()["trashed"] == 3 and _listed() == []
    order = sorted(things, key=lambda p: p.endswith(last))
    r = cl.post("/api/trash/restore", json={"paths": [f"_to_delete/{p}" for p in order]}).json()
    assert (r["restored"], r["paths"], r["errors"]) == (3, order, [])
    for _ in range(2):                                                  # and after the next scan
        assert _known() == was and not _rows("SELECT 1 FROM trash_kept")
        _scan()


def test_a_folder_is_looked_up_once_for_all_that_comes_back_into_it(cl, monkeypatch):
    """It was listed anew for each of them: 300 photos put back into a folder of 20,000 took ten seconds, on a fast disk."""
    from onenas import appfiles
    names = [f"letter {n}.txt" for n in range(5)]
    _write(*(f"In/{n}" for n in names))
    _scan()
    was, asked, sort = _known(), [], appfiles.Sorter.sort
    assert cl.post("/api/fs/trash", json={"item_ids": [i for i, _ in was.values()]}).json()["trashed"] == 5
    monkeypatch.setattr(appfiles.Sorter, "sort", lambda self, rel, *a: asked.append(rel) or sort(self, rel, *a))
    assert cl.post("/api/trash/restore", json={"paths": [f"_to_delete/In/{n}" for n in names]}).json()["restored"] == 5
    assert _known() == was and asked == ["", "In"]
