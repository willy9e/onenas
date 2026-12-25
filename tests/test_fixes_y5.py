"""Fixes to Ask, to changes made by asking, and to the add-ons' own server code: what saving the emergency binder does
to its folder, the time a total is asked for, the folder a move is asked into, and what the AI page and the document
editor say and send."""
import json
import os
from datetime import datetime, timezone

import pytest

from conftest import client, reset_db

LONG_AGO = datetime(2025, 3, 1, 12, tzinfo=timezone.utc).timestamp()     # when the test's documents were last changed


def _nas(tmp_path, monkeypatch, *addons):
    """Signed in as the owner, with these add-ons and a NAS folder of its own: its top and its Trash are nobody else's."""
    reset_db()
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    t = client(addons=addons)
    from onenas import config
    (tmp_path / "nas").mkdir()
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "nas"))
    return t


def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _write(rel, body, when=None):
    """A file on the disk, as somebody's program leaves it: changed now, or `when`."""
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    if when:
        os.utime(_full(rel), (when, when))


def _read(rel):
    with open(_full(rel), "rb") as f:
        return f.read()


def _file(rel, body=b"x", **cols):
    """A file on the disk and in the index, read already. Its id."""
    from onenas import db
    _write(rel, body, LONG_AGO)
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": len(body),
            "mtime": datetime.fromtimestamp(LONG_AGO, timezone.utc), **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _rows(sql, *args):
    from onenas import db
    with db.connect() as c:
        return [dict(r) for r in c.execute(sql, args)]


def _tree(rel=""):
    """Every file under a folder of the NAS, by its place in it."""
    top = _full(rel)
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _, fs in os.walk(top) for f in fs)


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- the emergency binder's folder
BINDER, COPIES = "Emergency binder", "Emergency binder/Documents"


@pytest.fixture()
def bd(tmp_path, monkeypatch):
    return _nas(tmp_path, monkeypatch, "binder")


def _entry(bd, section, title, item=None):
    return _ok(bd.post("/api/binder", json={"section": section, "title": title, "item_id": item}))["id"]


def _saved(bd):
    """"Save to the NAS": how many documents it says it put there, and the page it wrote."""
    n = _ok(bd.post("/api/binder/save"))["documents"]
    return n, _read(f"{BINDER}/{BINDER}.html").decode()


def test_saving_the_binder_leaves_what_somebody_put_into_its_folder(bd):
    """Every "Save to the NAS" deleted Emergency binder/Documents with all that was in it before it wrote its copies
    anew. A file somebody had put there themselves was gone for good: it wasn't in the Trash either."""
    will = _file("Papers/will.pdf", b"%PDF the will")
    _entry(bd, "wishes", "The will", will)
    _entry(bd, "places", "The safe")
    assert _saved(bd)[0] == 1 and _tree(BINDER) == ["Documents/Wishes - will.pdf", "Emergency binder.html"]
    own = {f"{COPIES}/passport, my own scan.pdf": b"my own scan of the passport", f"{COPIES}/From Dad/will, signed.pdf": b"signed",
           f"{COPIES}/Wishes - what I'd like.txt": b"named as the binder names its copies", f"{BINDER}/read me first.txt": b"notes"}
    for rel, body in own.items():               # over the network share, or with Upload in Browse
        _write(rel, body)
    for again in range(2):
        n, page = _saved(bd)
        assert n == 1 and 'href="Documents/Wishes - will.pdf"' in page
        assert {rel: _read(rel) for rel in own} == own, "a file of somebody's own is gone, or isn't what it was"
        assert _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will"
        assert len(_tree(BINDER)) == 6 and not os.path.exists(_full("_to_delete")) and _rows("SELECT * FROM moves") == []


def test_the_binder_replaces_the_copies_it_wrote_and_nobody_elses(bd):
    """A copy somebody had changed in the binder's folder (notes in the margin, a form filled in) went with the rest
    at the next save. It's theirs now and stays; the document's fresh copy goes beside it, and that's the one the
    page opens."""
    will = _file("Papers/will.pdf", b"%PDF the will, as first written")
    policy = _file("Papers/policy.pdf", b"%PDF the policy")
    form = _file("Papers/claim form.pdf", b"%PDF a form, empty")
    _entry(bd, "wishes", "The will", will)
    _entry(bd, "insurance", "The policy", policy)
    _entry(bd, "insurance", "How to claim", form)
    assert _saved(bd)[0] == 3
    _write("Papers/will.pdf", b"%PDF the will, as changed this year", LONG_AGO + 86400)         # the document itself is written anew
    _write(f"{COPIES}/Insurance - claim form.pdf", b"%PDF a form, filled in by hand")           # the binder's copy is filled in
    _write(f"{COPIES}/Insurance - policy.pdf", b"%PDF THE POLICY")                              # and one is changed without getting longer
    n, page = _saved(bd)
    assert n == 3 and _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will, as changed this year"
    assert _read(f"{COPIES}/Insurance - claim form.pdf") == b"%PDF a form, filled in by hand"
    assert _read(f"{COPIES}/Insurance - claim form (2).pdf") == b"%PDF a form, empty"
    assert _read(f"{COPIES}/Insurance - policy.pdf") == b"%PDF THE POLICY" and _read(f"{COPIES}/Insurance - policy (2).pdf") == b"%PDF the policy"
    assert all(f'href="Documents/{name}"' in page for name in ("Wishes - will.pdf", "Insurance - claim form (2).pdf", "Insurance - policy (2).pdf"))
    # the next save writes to the same names again: no (3)
    _write("Papers/claim form.pdf", b"%PDF a form, a newer one", LONG_AGO + 86400)
    before = _tree(BINDER)
    assert _saved(bd)[0] == 3 and _tree(BINDER) == before and len(before) == 6
    assert _read(f"{COPIES}/Insurance - claim form (2).pdf") == b"%PDF a form, a newer one"
    assert _read(f"{COPIES}/Insurance - claim form.pdf") == b"%PDF a form, filled in by hand"
    assert not os.path.exists(_full("_to_delete")) and _rows("SELECT * FROM moves") == []


def test_a_document_taken_out_of_the_binder_leaves_its_folder_for_the_trash(bd):
    """The copy of a document that's no longer in the binder mustn't stay in the folder that gets shared. It was
    deleted with the folder; it goes to the Trash now, where it can be put back from. And it stays where it is when
    the document itself isn't on the NAS any more: it may be the last copy there is."""
    ids = {name: _file(f"Papers/{name}.pdf", f"%PDF the {name}".encode()) for name in ("will", "deed", "car title")}
    entries = {name: _entry(bd, "wishes" if name == "will" else "places", name, i) for name, i in ids.items()}
    assert _saved(bd)[0] == 3
    os.rename(_full("Papers/car title.pdf"), _full("car title, taken off the NAS"))         # nothing is where that document was
    for name in ("deed", "car title"):
        _ok(bd.delete(f"/api/binder/{entries[name]}"))
    n, page = _saved(bd)
    assert n == 1 and "deed" not in page
    assert _tree(BINDER) == ["Documents/Where things are - car title.pdf", "Documents/Wishes - will.pdf", "Emergency binder.html"]
    gone, went = f"{COPIES}/Where things are - deed.pdf", "_to_delete/Emergency binder/Documents/Where things are - deed.pdf"
    assert _read(went) == b"%PDF the deed" and _rows("SELECT from_path, to_path FROM moves") == [{"from_path": gone, "to_path": went}]
    assert [(e["path"], e["from"]) for e in _ok(bd.get("/api/trash"))["items"]] == [(went, gone)]
    said = [a["detail"] for a in _ok(bd.get("/api/activity"))["rows"] if a["detail"].startswith("Saved the emergency binder")]
    assert said[0] == "Saved the emergency binder with 1 documents into Emergency binder/. 1 copy of documents that aren't in it any more went to the Trash"
    # put back from there it's somebody's own file, and the next save leaves it alone
    assert _ok(bd.post("/api/trash/restore", json={"paths": [went]}))["paths"] == [gone]
    assert _saved(bd)[0] == 1 and _read(gone) == b"%PDF the deed" and _tree("_to_delete") == []
    # out of a locked folder nothing is moved: what's in there is shown to nobody but the owner, and the Trash is
    _ok(bd.post("/api/locked", json={"path": BINDER}))
    _ok(bd.delete(f"/api/binder/{entries['will']}"))
    assert _saved(bd)[0] == 0 and _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will" and _tree("_to_delete") == []


def test_what_an_earlier_binder_left_in_its_folder_is_sorted_out_once(bd):
    """The first save that keeps a list of the binder's copies finds the folder as the saves before it left it. A copy
    that is still its document, byte for byte, is the binder's: replaced, or sent to the Trash when the document was
    taken out. What can't be told from somebody's own file is left alone."""
    import shutil
    will = _file("Papers/will.pdf", b"%PDF the will")
    odd = _file("Papers/will? a draft.pdf", b"%PDF a draft")            # the binder writes "?" as "-" in a copy's name
    policy = _file("Papers/policy.pdf", b"%PDF the policy, as it was")
    _file("Papers/deed.pdf", b"%PDF the deed")
    for i, section in ((will, "wishes"), (odd, "wishes"), (policy, "insurance")):
        _entry(bd, section, "A document", i)
    for src, name in (("will.pdf", "Wishes - will.pdf"), ("will? a draft.pdf", "Wishes - will- a draft.pdf"), ("policy.pdf", "Insurance - policy.pdf"),
                      ("deed.pdf", "Where things are - deed.pdf")):         # the deed was in the binder then, and isn't now
        os.makedirs(_full(COPIES), exist_ok=True)
        shutil.copy2(_full(f"Papers/{src}"), _full(f"{COPIES}/{name}"))
    _write("Papers/policy.pdf", b"%PDF the policy, renewed", LONG_AGO + 86400)          # changed since that save
    _write(f"{COPIES}/Wishes - what I'd like.txt", b"somebody's own, named as the binder names its copies")
    n, page = _saved(bd)
    assert n == 3 and _tree(COPIES) == ["Insurance - policy (2).pdf", "Insurance - policy.pdf", "Wishes - what I'd like.txt",
                                        "Wishes - will- a draft.pdf", "Wishes - will.pdf"]
    assert _read(f"{COPIES}/Insurance - policy.pdf") == b"%PDF the policy, as it was" and _read(f"{COPIES}/Insurance - policy (2).pdf") == b"%PDF the policy, renewed"
    assert _read("_to_delete/Emergency binder/Documents/Where things are - deed.pdf") == b"%PDF the deed" and len(_tree("_to_delete")) == 1
    assert 'href="Documents/Insurance - policy (2).pdf"' in page and 'href="Documents/Wishes - will- a draft.pdf"' in page
    # from then on it goes by its list
    _write("Papers/will.pdf", b"%PDF the will, changed", LONG_AGO + 86400)
    assert _saved(bd)[0] == 3 and _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will, changed" and len(_tree(COPIES)) == 5


def test_two_documents_of_one_name_each_get_their_copy(bd):
    """Two documents called policy.pdf in one section shared a copy, the second one's, and both entries opened it."""
    house, car = _file("House/policy.pdf", b"%PDF the house's"), _file("Car/policy.pdf", b"%PDF the car's")
    _entry(bd, "insurance", "The house", house)
    _entry(bd, "insurance", "The car", car)
    for again in range(2):
        n, page = _saved(bd)
        assert n == 2 and _tree(COPIES) == ["Insurance - policy (2).pdf", "Insurance - policy.pdf"]
        assert _read(f"{COPIES}/Insurance - policy.pdf") == b"%PDF the house's" and _read(f"{COPIES}/Insurance - policy (2).pdf") == b"%PDF the car's"
        assert 'href="Documents/Insurance - policy.pdf"' in page and 'href="Documents/Insurance - policy (2).pdf"' in page


def test_the_binder_keeps_its_copy_of_a_document_that_isnt_there_right_now(bd):
    """With the drive a document is on unplugged, a save took the binder's copy of it away and couldn't make another."""
    will = _file("USB drive/will.pdf", b"%PDF the will")
    _entry(bd, "wishes", "The will", will)
    assert _saved(bd)[0] == 1
    os.rename(_full("USB drive"), _full("USB drive, unplugged"))
    for gone_from_the_index in (False, True):
        n, page = _saved(bd)
        assert n == 1 and 'href="Documents/Wishes - will.pdf"' in page and _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will"
        _rows("DELETE FROM items WHERE id = %s RETURNING id", will)         # and once a scan has found it gone
    assert _tree("_to_delete") == []


def test_a_save_of_the_binder_that_fails_leaves_the_folder_in_order(bd, monkeypatch):
    """The folder was emptied before the first copy was written: when one couldn't be (the drive is full), the copies
    of the last save were gone as well."""
    import shutil
    will, deed = _file("Papers/will.pdf", b"%PDF the will"), _file("Papers/deed.pdf", b"%PDF the deed")
    _entry(bd, "places", "The deed", deed)
    _entry(bd, "wishes", "The will", will)
    assert _saved(bd)[0] == 2
    _write("Papers/deed.pdf", b"%PDF the deed, with the new lot", LONG_AGO + 86400)
    real = shutil.copy2

    def full_disk(src, dst, **k):
        if src.endswith("will.pdf"):
            with open(dst, "wb") as f:
                f.write(b"%PDF the")
            raise OSError(28, "No space left on device")
        return real(src, dst, **k)
    with monkeypatch.context() as m, pytest.raises(OSError):
        m.setattr(shutil, "copy2", full_disk)
        bd.post("/api/binder/save")
    assert _tree(COPIES) == ["Where things are - deed.pdf", "Wishes - will.pdf"] and os.listdir(_full(COPIES)) == _tree(COPIES)
    assert _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will" and _read(f"{COPIES}/Where things are - deed.pdf") == b"%PDF the deed, with the new lot"
    # the copy that was written before it failed is still known as the binder's own
    _write("Papers/deed.pdf", b"%PDF the deed, with both lots", LONG_AGO + 2 * 86400)
    assert _saved(bd)[0] == 2 and _read(f"{COPIES}/Where things are - deed.pdf") == b"%PDF the deed, with both lots" and len(_tree(COPIES)) == 2
