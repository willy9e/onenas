"""Fixes to Ask, to changes made by asking, and to the add-ons' own server code: what saving the emergency binder does
to its folder, the time a total is asked for, the folder a move is asked into, and what the AI page and the document
editor say and send."""
import asyncio
import gc
import json
import os
import threading
import time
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
    deleted with the folder; it goes to the Trash now, where it can be put back from. And it stays where it is while
    the document itself can't be found (the drive it's on is unplugged, say): it may be the last copy there is."""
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
    assert said[0] == "Saved the emergency binder with 1 document into Emergency binder/. 1 earlier copy went to the Trash"
    # put back from there it's somebody's own file, and the next save leaves it alone
    assert _ok(bd.post("/api/trash/restore", json={"paths": [went]}))["paths"] == [gone]
    assert _saved(bd)[0] == 1 and _read(gone) == b"%PDF the deed" and _tree("_to_delete") == []
    # out of a locked folder nothing is moved: what's in there is shown to nobody but the owner, and the Trash is
    _ok(bd.post("/api/locked", json={"path": BINDER}))
    _ok(bd.delete(f"/api/binder/{entries['will']}"))
    assert _saved(bd)[0] == 0 and _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will" and _tree("_to_delete") == []


@pytest.mark.parametrize("old, new, deleted", [("Papers/will.pdf", "Papers/will.pdf", True), ("Papers/will.pdf", "Papers/will 2026.pdf", True),
                                               ("Papers/will.pdf", "New/will.pdf", False)], ids=["of the same name", "of another name", "the old one kept"])
def test_the_old_will_leaves_the_binders_folder_when_a_new_one_takes_its_place(bd, old, new, deleted):
    """The old will is deleted in Browse, a new one is uploaded and "The will" linked to that. The old one's copy stayed
    in the folder that gets shared, for good: beside the new one's, and with the plain name when both are called will.pdf."""
    was = _file(old, b"%PDF the old will")
    entry = _entry(bd, "wishes", "The will", was)
    assert _saved(bd)[0] == 1
    if deleted:
        _ok(bd.post("/api/fs/trash", json={"item_ids": [was]}))
    now = _file(new, b"%PDF the will of 2026")
    _ok(bd.put(f"/api/binder/{entry}", json={"item_id": now}))
    copy = f"Wishes - {os.path.basename(new)}"
    for again in range(2):
        n, page = _saved(bd)
        assert n == 1 and _tree(COPIES) == [copy] and _read(f"{COPIES}/{copy}") == b"%PDF the will of 2026" and f'href="Documents/{copy}"' in page
        assert _read("_to_delete/Emergency binder/Documents/Wishes - will.pdf") == b"%PDF the old will"


def test_a_document_that_was_renamed_has_one_copy_that_opens(bd):
    """To a Mac's disk, and to a TrueNAS dataset made for Windows shares, will.pdf and Will.pdf are one file. With the
    document's name changed to that, the save wrote its copy anew and then put it in the Trash, for the old name's: the
    page opened nothing."""
    will = _file("Papers/will.pdf", b"%PDF the will")
    _entry(bd, "wishes", "The will", will)
    assert _saved(bd)[0] == 1

    def renamed(was, name):
        os.rename(_full(f"Papers/{was}"), _full(f"Papers/{name}"))
        _rows("UPDATE items SET path = %s, name = %s WHERE id = %s RETURNING id", f"Papers/{name}", name, will)
    renamed("will.pdf", "Will.pdf")
    for changed in (None, b"%PDF the will, with a codicil"):
        if changed:
            _write("Papers/Will.pdf", changed, LONG_AGO + 86400)
        n, page = _saved(bd)
        assert n == 1 and _tree(COPIES) == ["Wishes - will.pdf"] and 'href="Documents/Wishes - will.pdf"' in page
        assert _read(f"{COPIES}/Wishes - will.pdf") == (changed or b"%PDF the will")
    assert _tree("_to_delete") == []
    # and a new name is a new copy, with the old one's out of the way
    renamed("Will.pdf", "Last will and testament.pdf")
    n, page = _saved(bd)
    assert n == 1 and _tree(COPIES) == ["Wishes - Last will and testament.pdf"] and 'href="Documents/Wishes - Last will and testament.pdf"' in page
    assert _tree("_to_delete") == ["Emergency binder/Documents/Wishes - will.pdf"]


def test_a_document_that_is_in_the_binders_own_folder_stays_there(bd):
    """The entry is linked to the binder's own copy, which a search finds as well as the document. As the copy of a
    document that's not in the binder any more it would go to the Trash, and the binder would lose what it's linked to."""
    will = _file("Papers/will.pdf", b"%PDF the will")
    entry = _entry(bd, "wishes", "The will", will)
    assert _saved(bd)[0] == 1
    copy = _file(f"{COPIES}/Wishes - will.pdf", b"%PDF the will")            # as the scan after that save lists it
    _ok(bd.put(f"/api/binder/{entry}", json={"item_id": copy}))
    for again in range(2):
        n, page = _saved(bd)
        assert n == 1 and _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will" and _tree("_to_delete") == []
        assert _rows("SELECT path FROM items WHERE id = %s", copy) == [{"path": f"{COPIES}/Wishes - will.pdf"}]
        assert 'href="Documents/Wishes - Wishes - will.pdf"' in page and _read(f"{COPIES}/Wishes - Wishes - will.pdf") == b"%PDF the will"


def test_a_second_click_on_save_waits_for_the_first(bd, monkeypatch):
    """Two saves at the same moment wrote every copy twice, the second with a number, and the binder knew of one of them:
    the other stayed. Or one of them ended in a server error, its page taken away by the other."""
    from addon_binder import binder
    for name in ("will", "deed", "car title"):
        _entry(bd, "places", name, _file(f"Papers/{name}.pdf", f"%PDF the {name}".encode()))
    real, saving, together, said = binder.gather, [], [], []

    def slow(c):
        saving.append(1)
        time.sleep(0.3)                 # long enough for the other one to come in, if it may
        together.append(len(saving))
        d = real(c)
        saving.pop()
        return d
    monkeypatch.setattr(binder, "gather", slow)
    clicks = [threading.Thread(target=lambda: said.append(bd.post("/api/binder/save").json())) for _ in range(2)]
    for t in clicks:
        t.start()
    for t in clicks:
        t.join()
    assert together == [1, 1] and said == [{"ok": True, "folder": BINDER, "documents": 3}] * 2
    assert _tree(COPIES) == ["Where things are - car title.pdf", "Where things are - deed.pdf", "Where things are - will.pdf"]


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


@pytest.mark.parametrize("found", [True, False], ids=["every document is there", "one can't be found"])
def test_a_document_that_changed_since_an_earlier_binder_was_saved(bd, found):
    """A binder saved before the list was kept, and since then one of its documents has changed, one has another name and
    one was taken out. What the page of that save opens and nobody has touched since is the binder's own: it goes to
    the Trash, and doesn't stay for good beside the fresh copy, with the plain name. Unless a document of the binder
    can't be found: any of them may be the last copy of that."""
    names = ("what to do.txt", "claim form.pdf", "deed & map.pdf", "accounts.txt")
    ids = {name: _file(f"Papers/{name}", f"{name}, as it was".encode()) for name in names}
    entries = {name: _entry(bd, "other", name, i) for name, i in ids.items()}
    _entry(bd, "other", "The boat", _file("USB drive/boat.txt", b"the boat"))
    assert _saved(bd)[0] == 5
    _rows("DELETE FROM state WHERE key = 'binder_copies' RETURNING key")
    time.sleep(0.02)
    _write(f"{COPIES}/Anything else - claim form.pdf", b"filled in")
    for name in names:
        _write(f"Papers/{name}", f"{name}, as it is now".encode(), LONG_AGO + 86400)
    os.rename(_full("Papers/deed & map.pdf"), _full("Papers/deed.pdf"))
    _rows("UPDATE items SET path = 'Papers/deed.pdf', name = 'deed.pdf' WHERE id = %s RETURNING id", ids["deed & map.pdf"])
    _ok(bd.delete(f"/api/binder/{entries['accounts.txt']}"))
    if not found:
        os.rename(_full("USB drive"), _full("USB drive, unplugged"))
    n, page = _saved(bd)
    here = {name: _read(f"{COPIES}/{name}").decode() for name in _tree(COPIES)}
    fresh = {"boat.txt": "the boat", "claim form.pdf": "filled in", "claim form (2).pdf": "claim form.pdf, as it is now", "deed.pdf": "deed & map.pdf, as it is now"}
    if found:
        assert n == 4 and here == {f"Anything else - {k}": v for k, v in {**fresh, "what to do.txt": "what to do.txt, as it is now"}.items()}
        assert 'href="Documents/Anything else - what to do.txt"' in page
        assert _tree("_to_delete/Emergency binder/Documents") == [f"Anything else - {k}" for k in ("accounts.txt", "deed & map.pdf", "what to do.txt")]
    else:
        assert n == 3 and here == {f"Anything else - {k}": v for k, v in {**fresh, "what to do (2).txt": "what to do.txt, as it is now", **{
            k: f"{k}, as it was" for k in ("what to do.txt", "deed & map.pdf", "accounts.txt")}}.items()}
        assert _tree("_to_delete") == []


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
    assert _tree(COPIES) == ["Where things are - deed.pdf", "Wishes - will.pdf"] and sorted(os.listdir(_full(COPIES))) == _tree(COPIES)
    assert _read(f"{COPIES}/Wishes - will.pdf") == b"%PDF the will" and _read(f"{COPIES}/Where things are - deed.pdf") == b"%PDF the deed, with the new lot"
    # the copy that was written before it failed is still known as the binder's own
    _write("Papers/deed.pdf", b"%PDF the deed, with both lots", LONG_AGO + 2 * 86400)
    assert _saved(bd)[0] == 2 and _read(f"{COPIES}/Where things are - deed.pdf") == b"%PDF the deed, with both lots" and len(_tree(COPIES)) == 2


# ---------------------------------------------------------------- the time a total is asked for
@pytest.fixture()
def ai(tmp_path, monkeypatch):
    """Signed in as the owner, with the AI add-on, on Monday 15 June 2026."""
    t = _nas(tmp_path, monkeypatch, "ai")
    from datetime import date

    from addon_ai import ask
    from onenas import ask_actions, times

    class Day(date):
        @classmethod
        def today(cls):
            return cls(2026, 6, 15)
    for at in (ask, ask_actions, times):
        monkeypatch.setattr(at, "date", Day)
    return t


def _ask(c, q, **more):
    """A question, answered: the lines of the reply."""
    r = c.post("/api/ask", json={"messages": [{"role": "user", "content": q}], **more})
    assert r.status_code == 200, r.text
    return [json.loads(x) for x in r.text.strip().split("\n")]


def _total(c, q):
    """The total OneNAS worked out for a question."""
    found = [x["totals"] for x in _ask(c, q) if "totals" in x]
    assert len(found) == 1, (q, found)
    return found[0]


def _hear(monkeypatch):
    """What the AI is sent with each question from here on."""
    from addon_ai import ask
    real, sent = ask.requests.post, []

    def post(url, **kw):
        if url.endswith("/api/chat") and kw.get("stream"):
            sent.append(json.dumps(kw["json"], ensure_ascii=False))
        return real(url, **kw)
    monkeypatch.setattr(ask.requests, "post", post)
    return sent


HVAC = ["2016-02-01", "2023-06-14", "2023-06-15", "2024-06-15", "2025-06-14", "2025-06-15", "2025-09-30", "2025-11-20", "2025-12-18", "2026-03-14",
        "2026-03-15", "2026-04-30", "2026-05-01", "2026-05-16", "2026-05-31", "2026-06-01", "2026-06-07", "2026-06-08", "2026-06-14", "2026-06-15", "2026-06-28"]


def _hvac():
    """An HVAC bill of each of these days, for $1, $2, $4 and so on: a sum tells which of them are in it."""
    for n, day in enumerate(HVAC):
        _file(f"Bills/hvac {day}.pdf", title="HVAC repair", text_content="HVAC repair bill", amount=2 ** n, doc_date=day)


def _bills(*stretches, years=()):
    """What the bills of these stretches of days, and of these years, come to."""
    return sum(2 ** n for n, day in enumerate(HVAC) if int(day[:4]) in years or any(a <= day <= b for a, b in stretches))


MAY, JUNE = ("2026-05-01", "2026-05-31"), ("2026-06-01", "2026-06-30")
STRETCHES = [("last month", [MAY]), ("this month", [JUNE]), ("in the last three years", [("2023-06-15", "2026-06-15")]),
             ("since last month", [("2026-05-01", "2026-06-30")]), ("last month and this month", [("2026-05-01", "2026-06-30")]),
             ("in the last 30 days", [("2026-05-16", "2026-06-15")]), ("within the past 3 months", [("2026-03-15", "2026-06-15")]),
             ("over the last three months", [("2026-03-15", "2026-06-15")]), ("during the past year", [("2025-06-15", "2026-06-15")]),
             ("in the last twenty-four months", [("2024-06-15", "2026-06-15")]), ("over the previous 2 weeks", [("2026-06-01", "2026-06-15")]),
             ("in the Last  Twelve Months", [("2025-06-15", "2026-06-15")]), ("in the last 2000 days", [("2020-12-23", "2026-06-15")]),
             # a week begins on Sunday, unless the account's options say otherwise
             ("last week", [("2026-06-07", "2026-06-13")]), ("this week", [("2026-06-14", "2026-06-20")]),
             ("this week and last month", [MAY, ("2026-06-14", "2026-06-20")])]


# What stands before or after a stretch of days, or in place of its number. The bill of 2016 is the first there is.
ELSEWHERE = [("before last month", ("2016-02-01", "2026-04-30")), ("until last month", ("2016-02-01", "2026-05-31")), ("up to this week", ("2016-02-01", "2026-06-20")),
             ("before the last three months", ("2016-02-01", "2026-03-14")), ("since last month until today", ("2026-05-01", "2026-06-30")),
             ("from 2025 to last month", ("2025-01-01", "2026-05-31")), ("since last year until last month", ("2025-01-01", "2026-05-31")),
             ("between 2024 and last month", ("2024-01-01", "2026-05-31")), ("this year before last month", ("2026-01-01", "2026-04-30")),
             ("this month last year", ("2025-06-01", "2025-06-30")), ("this week last year", ("2025-06-15", "2025-06-21")), ("since this month last year", ("2025-06-01", "2026-06-30")),
             ("in the last three months of 2025", ("2025-10-01", "2025-12-31")), ("in the last two weeks of last year", ("2025-12-18", "2025-12-31")),
             ("in the last month of 2025", ("2025-12-01", "2025-12-31")), ("in the last 3 months of this year", ("2026-03-15", "2026-06-15")),
             ("in the last few months", ("2026-03-15", "2026-06-15")), ("over the past couple of years", ("2024-06-15", "2026-06-15")), ("in the last couple weeks", ("2026-06-01", "2026-06-15")),
             ("in the last two or three months", ("2026-03-15", "2026-06-15")), ("in the last 1-2 years", ("2024-06-15", "2026-06-15")),
             ("the previous month", MAY), ("the month before last", ("2026-04-01", "2026-04-30")), ("the week before last week", ("2026-05-31", "2026-06-06"))]


def test_a_total_is_of_the_days_asked_about(ai, monkeypatch):
    """ "Last month" added up every year there is, and the AI was told to answer with that. "In the last three years"
    looked for the word "three" as well and came to nothing. And once these were read, "before last month" was only last
    month, and "this month last year" was all of last year and this month."""
    _hvac()
    sent, wrong = _hear(monkeypatch), {}
    for when, days in [*STRETCHES, *((when, [days]) for when, days in ELSEWHERE)]:
        sent.clear()
        t = _total(ai, f"How much did I spend on HVAC {when}?")
        got = (t["sum"], t["words"], t["years"], t.get("days"))
        if got != (_bills(*days), ["hvac"], [], [list(d) for d in days]):
            wrong[when] = got
        told = " and ".join(f"from {a} to {b}" for a, b in days)
        if f"that mention hvac {told}: ${_bills(*days):,.2f} in all" not in sent[0]:
            wrong[when + ", as the AI is told"] = sent[0][sent[0].find("Total OneNAS worked out"):][:200]
    assert not wrong
    # the card counts them and lists them, the newest first
    t = _total(ai, "How much did I spend on HVAC last month?")
    assert (t["n"], [x["date"] for x in t["items"]], t["by_year"]) == (3, ["2026-05-31", "2026-05-16", "2026-05-01"], {"2026": float(_bills(MAY))})
    # and with no bill in those days it comes to nothing, not to all there is
    for when, days in (("last month", MAY), ("before last month", ("1900-01-01", "2026-04-30")), ("in the last 9999 years", ("1900-01-01", "2026-06-15"))):
        none = _total(ai, f"How much did I spend on plumbing and HVAC {when}?")
        assert (none["n"], none["sum"], none["days"]) == (0, 0.0, [list(days)])


def test_the_card_under_an_answer_says_which_days_its_total_is_of():
    """It named the years a total was of. Of a stretch of days it would say nothing, as if it were of all there is."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "web", "src", "ask.ts"), encoding="utf-8") as f:
        card = f.read().split("export function totalsHTML(", 1)[1].split("\n}\n", 1)[0]
    assert "(t.days ?? []).map(([a, b]) => a === b ? `on ${fmtDate(a)}` : `from ${fmtDate(a)} to ${fmtDate(b)}`)" in card          # a conversation kept from before has none
    assert card.count('${when && " " + when}') == 2 and "t.years.length ? ` in " not in card         # with a total, and without one


def test_a_total_of_years_is_still_of_those_years(ai):
    """What a question says in years stays as it was, also next to a stretch of days."""
    _hvac()
    for when, years, days in (("last year", [2025], []), ("this year", [2026], []), ("so far", [2026], []), ("since 2025", [2025, 2026], []),
                              ("from 2023 to 2025", [2023, 2024, 2025], []), ("in 2016", [2016], []), ("", [], []), ("in the last year", [2025], []),
                              ("from 2023 to last year", [2023, 2024, 2025], []), ("before last year", [2016, 2023, 2024], []), ("since last year", [2025, 2026], []),
                              ("the previous year", [2025], []), ("the year before last", [2024], []),
                              ("during 2025", [2025], []), ("within 2025", [2025], []), ("over 2025 and 2026", [2025, 2026], []),
                              ("in 2016 and last month", [2016], [MAY]), ("last year and this month", [2025], [JUNE]), ("so far this month", [], [JUNE])):
        t = _total(ai, f"How much did I spend on HVAC {when}?")
        assert (t["sum"], t["words"], t["years"], t["days"]) == (_bills(*days, years=years) if years or days else 2 ** len(HVAC) - 1,
                                                                 ["hvac"], years, [list(d) for d in days]), when


def test_a_week_begins_on_the_day_the_account_has_chosen(ai):
    _hvac()
    assert ai.put("/api/prefs", json={"ui.week": "mon"}).status_code == 200
    for when, days in (("last week", ("2026-06-08", "2026-06-14")), ("this week", ("2026-06-15", "2026-06-21"))):
        t = _total(ai, f"How much did I spend on HVAC {when}?")
        assert (t["sum"], t["days"]) == (_bills(days), [list(days)]), when


def test_what_isnt_a_stretch_of_days_is_still_looked_for_as_words(ai):
    """Only what says a time for certain is taken for one."""
    from addon_ai import ask
    from onenas import db
    _hvac()
    _file("Bills/week.pdf", title="The Week, last issue", text_content="The Week magazine, past due, the last three issues", amount=7, doc_date="2020-01-01")
    with db.connect() as c:
        for q, words in (("how much did I pay for the last three issues of The Week?", ["three", "issues", "week"]),
                         ("how much is past due for The Week?", ["past", "due", "week"])):
            t = ask.totals(c, q)
            assert (t["sum"], t["words"], t["days"]) == (7, words, []), q


# ---------------------------------------------------------------- the folder a move is asked into
def _dirs(*rels):
    for rel in rels:
        os.makedirs(_full(rel), exist_ok=True)


def _plan(c, text, **more):
    return _ok(c.post("/api/ask/plan", json={"text": text, **more}))["action"]


def _refused(c, text):
    """Why a change that was asked for can't be made."""
    r = c.post("/api/ask/plan", json={"text": text})
    assert r.status_code in (400, 403), r.text
    return r.json()["detail"]


def _account(cl, name, role="editor"):
    """Somebody else's account on this NAS, signed in."""
    from fastapi.testclient import TestClient
    from onenas import api, auth
    word = "Another-Strong-Pass-88"
    _ok(cl.post("/api/accounts", json={"name": name, "password": word, "role": role}))
    auth.reset_limits()
    t = TestClient(api.app)
    _ok(t.post("/api/login", json={"name": name, "password": word}))
    return t


def test_a_folder_called_my_documents_is_meant_by_its_whole_name(ai):
    """ "Move the Duke bills to My Documents": the My was taken for a word of the sentence. Ask said that there was no
    folder called Documents, or offered to put the bills into Documents where there was such a folder as well."""
    bill = _file("In/duke.pdf", title="Duke bill", text_content="Duke bill")
    _dirs("My Documents", "The Beatles", "Taxes", "Music/The Beatles", "The Vault")
    for said, there in (("to My Documents", "My Documents"), ("to my documents", "My Documents"), ("into The Beatles", "The Beatles"),
                        ("in the beatles folder", "The Beatles"), ("to My Documents/Bills", "My Documents/Bills"), ("under my documents/bills/2026", "My Documents/bills/2026"),
                        ("to My Documents, please", "My Documents"), ("to The Beatles. Thank you!", "The Beatles"),
                        # "my" and "the" are words of the sentence where the folder is called without them, as they were
                        ("to the Taxes folder", "Taxes"), ("to my Taxes", "Taxes"), ("into the taxes/2024", "Taxes/2024"), ("to the folder My Documents", "My Documents"),
                        ("to the My Documents folder", "My Documents"), ("to Music/The Beatles", "Music/The Beatles"), ("to the folder Taxes", "Taxes"),
                        # and a name in quotes is the name
                        ('to "My Documents"', "My Documents"), ("to my “Taxes”", "Taxes"), ("to the 'Taxes' folder", "Taxes"), ("to 'The Beatles'", "The Beatles")):
        assert _plan(ai, f"move the Duke bills {said}")["target"] == there, said
    # with a folder of the shorter name beside it, each is meant by its own
    _dirs("Documents", "Beatles")
    for said, there in (("to My Documents", "My Documents"), ("to Documents", "Documents"), ("into the Beatles", "The Beatles"), ("to Beatles", "Beatles"),
                        ('to the "Beatles" folder', "Beatles"), ("to the folder Beatles", "Beatles")):
        assert _plan(ai, f"move the Duke bills {said}")["target"] == there, said
    # neither of them is there: said as it was
    assert _refused(ai, "move the Duke bills to My Stuff") == "There's no folder called “Stuff” at the top of the NAS. Use a folder that's there, like Documents/Stuff."
    # a folder that files can't go to isn't swapped for its neighbour
    _dirs("Vault")
    assert _ok(ai.post("/api/locked", json={"path": "The Vault"}))["folders"] == ["The Vault"]
    assert "locked folder" in _refused(ai, "move the Duke bills to The Vault") and _plan(ai, "move the Duke bills to Vault")["target"] == "Vault"
    # to another account, which isn't shown a locked folder, it isn't there
    ann = _account(ai, "Ann")
    for said, there in (("to the Vault", "Vault"), ("to Vault", "Vault"), ("to My Documents", "My Documents")):
        assert _plan(ann, f"move the Duke bills {said}")["target"] == there, said
    # and the files go where the list said
    done = _ok(ai.post("/api/ask/apply", json={"text": "move the Duke bills to My Documents", "ids": [bill]}))
    assert done["message"] == "Moved 1 file into My Documents" and _rows("SELECT path FROM items WHERE id = %s", bill) == [{"path": "My Documents/duke.pdf"}]
    assert _tree("My Documents") == ["duke.pdf"] and _tree("Documents") == []


# ---------------------------------------------------------------- the document editor
@pytest.fixture()
def ed(tmp_path, monkeypatch):
    return _nas(tmp_path, monkeypatch, "docedit")


def test_a_document_on_its_way_to_the_editor_isnt_to_be_kept(ed):
    """The editor's server fetches a document by a signed link, without signing in. The reply didn't say that no copy
    may be kept, as a file's own does: whatever passes it on between the two could have held on to it."""
    from addon_docedit import docedit
    doc = _file("Docs/plan.docx", b"PK the plan")
    cfg = _ok(ed.get(f"/api/docedit/config/{doc}"))["config"]
    ed.cookies.clear()
    r = ed.get(cfg["document"]["url"].replace(docedit.SELF, ""))
    assert (r.status_code, r.content) == (200, b"PK the plan") and 'filename="plan.docx"' in r.headers["content-disposition"]
    assert r.headers.get("cache-control") == "private, no-store"


def _report(cfg, name):
    """What the editor's server tells OneNAS when a document it has open was saved, and where: the edited file is to be
    fetched from it under this name."""
    from addon_docedit import docedit
    said = {"key": cfg["document"]["key"], "status": 6, "url": f"http://x/office/cache/files/{name}", "users": ["owner"]}
    return cfg["editorConfig"]["callbackUrl"].replace(docedit.SELF, ""), {**said, "token": docedit.jwt_sign(said)}


class _Loop:
    """The NAS's one loop, for requests made while others are still being answered. The suite's own client waits for
    each answer before it sends the next request."""
    def __init__(self, ed):
        self.cookie = "; ".join(f"{c.name}={c.value}" for c in ed.cookies.jar)

    async def ask(self, method, path, body=None):
        """One request, as the web server hands it to OneNAS: (the answer's status, what it says)."""
        from onenas import api
        path, _, query = path.partition("?")
        sent = [{"type": "http.request", "body": json.dumps(body).encode() if body is not None else b"", "more_body": False}]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
                 "query_string": query.encode(), "root_path": "", "client": ("testclient", 50000), "server": ("testserver", 80),
                 "headers": [(b"host", b"testserver"), (b"content-type", b"application/json"), (b"content-length", str(len(sent[0]["body"])).encode()),
                             (b"cookie", self.cookie.encode())]}
        reply = {"body": b""}

        async def receive():
            if sent:
                return sent.pop()
            await asyncio.Event().wait()            # nothing more comes, and nobody hangs up

        async def send(msg):
            if msg["type"] == "http.response.start":
                reply["status"] = msg["status"]
            elif msg["type"] == "http.response.body":
                reply["body"] += msg.get("body", b"")
        await api.app(scope, receive, send)
        return reply["status"], json.loads(reply["body"])


def _kept(ed, item_id):
    """What a file held before, by its earlier versions."""
    return sorted(ed.get(f"/api/items/{item_id}/versions/{v['id']}/file").content for v in _ok(ed.get(f"/api/items/{item_id}/versions")))


def test_pages_are_answered_while_the_editor_saves_a_document(ed, monkeypatch):
    """OneNAS fetched the edited document from the editor's server, and wrote it, in the one place where every request is
    answered from. Until that was done, up to two minutes with a server slow to answer, nobody's page got anything."""
    from addon_docedit import docedit
    doc = _file("Docs/plan.txt", b"first draft")
    link, report = _report(_ok(ed.get(f"/api/docedit/config/{doc}"))["config"], "out.txt")
    order, begun, answered = [], threading.Event(), threading.Event()

    def slow(url):
        begun.set()
        answered.wait(3)                # the server takes its time over the file: here, until somebody else has an answer
        order.append("the document came")
        return b"second draft"
    monkeypatch.setattr(docedit, "_fetch_edited", slow)

    async def both(nas):
        saving = asyncio.create_task(nas.ask("POST", link, report))
        while not begun.is_set():
            await asyncio.sleep(0.01)
        page = await nas.ask("GET", "/api/me")
        order.append("a page was answered")
        answered.set()
        return page[0], await saving, _read("Docs/plan.txt")                # the editor is told once it's saved, not before
    assert asyncio.run(both(_Loop(ed))) == (200, (200, {"error": 0}), b"second draft")
    assert order == ["a page was answered", "the document came"]


def test_two_saves_of_a_document_are_written_in_the_order_they_came(ed, monkeypatch):
    """The later one may be fetched sooner than the one before it. Written first, it would be written over by the older."""
    from addon_docedit import docedit
    doc = _file("Docs/plan.txt", b"first draft")
    cfg = _ok(ed.get(f"/api/docedit/config/{doc}"))["config"]
    (link, first), (_, second) = _report(cfg, "first.txt"), _report(cfg, "second.txt")
    fetched, sent = [], threading.Event()

    def fetch(url):
        name = url.rsplit("/", 1)[1]
        fetched.append(name)
        if name == "first.txt":         # slow, this once: the next report has long come when it's here
            sent.wait(3)
            time.sleep(0.3)
        return {"first.txt": b"second draft", "second.txt": b"third draft"}[name]
    monkeypatch.setattr(docedit, "_fetch_edited", fetch)

    async def both(nas):
        one = asyncio.create_task(nas.ask("POST", link, first))
        while not fetched:
            await asyncio.sleep(0.01)
        two = asyncio.create_task(nas.ask("POST", link, second))
        await asyncio.sleep(0.1)
        sent.set()
        return await one, await two
    assert asyncio.run(both(_Loop(ed))) == ((200, {"error": 0}), (200, {"error": 0}))
    assert fetched == ["first.txt", "second.txt"] and _read("Docs/plan.txt") == b"third draft"
    assert _kept(ed, doc) == [b"first draft", b"second draft"]


def test_the_editor_is_told_when_its_document_couldnt_be_fetched(ed, monkeypatch):
    """As it was: "error 1" makes the editor say that it couldn't save, and the next save is taken as any other."""
    import requests
    from addon_docedit import docedit
    doc = _file("Docs/plan.txt", b"first draft")
    link, report = _report(_ok(ed.get(f"/api/docedit/config/{doc}"))["config"], "out.txt")

    def away(url):
        raise requests.ConnectionError("the editor's server doesn't answer")
    monkeypatch.setattr(docedit, "_fetch_edited", away)
    assert _ok(ed.post(link, json=report)) == {"error": 1} and _read("Docs/plan.txt") == b"first draft" and _kept(ed, doc) == []
    monkeypatch.setattr(docedit, "_fetch_edited", lambda url: b"second draft")
    assert _ok(ed.post(link, json=report)) == {"error": 0} and _read("Docs/plan.txt") == b"second draft" and _kept(ed, doc) == [b"first draft"]
    gc.collect()
    assert not docedit._saving                                              # nothing is kept of a document nobody is saving


# ---------------------------------------------------------------- Test, on the AI page
class _Says:
    """What something at an address answers, for a test to make up. said: what's in it, or None when it isn't JSON."""
    def __init__(self, said=None, status=200):
        self.said, self.status_code, self.ok = said, status, status < 400

    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error")

    def json(self):
        if self.said is None:
            raise ValueError("not JSON")
        return self.said


NOT_OLLAMA = ("Something answers at http://192.168.1.1, but not as Ollama does. It may be another program's address, or another port: "
              "Ollama's is 11434 unless it was changed.")


def _tested(ai, monkeypatch, answer):
    """What Test says of an address where this is the answer to "which models have you got?"."""
    from addon_ai import models
    monkeypatch.setattr(models.requests, "get", lambda url, **kw: answer() if callable(answer) else answer)
    return _ok(ai.post("/api/ai/test", json={"url": "192.168.1.1"}))


@pytest.mark.parametrize("answer", [_Says({"status": "ok", "device": "router"}), _Says({}), _Says([1, 2]), _Says("ok"), _Says(7), _Says({"models": "none"}), _Says({"models": {}}),
                                    _Says({"models": [{"model": "x"}]}), _Says({"models": [{"name": "a"}, 5]}), _Says({"models": [{"name": None}]}), _Says(),
                                    _Says({"models": []}, 404), _Says({"error": "no such page"}, 500), _Says(None, 302), _Says(None, 401)],
                         ids=["a router's own", "nothing in it", "a list", "a word", "a number", "models in a word", "models by name", "a model without a name", "a model that is a number",
                              "a name that is none", "a page", "not found", "its own error", "sent on to its sign-in page", "a password asked"])
def test_what_answers_at_an_address_is_only_taken_for_ollama_when_it_is(ai, monkeypatch, answer):
    """A router, or another program, at the address typed for the AI was "Connected: 0 models installed", or a server error."""
    assert _tested(ai, monkeypatch, answer) == {"ok": False, "message": NOT_OLLAMA}


def test_an_ollama_is_still_an_ollama(ai, monkeypatch):
    import requests
    for said, names in (({"models": []}, []), ({"models": None}, []), ({"models": [{"name": "nomic-embed-text:latest", "size": 5}, {"name": "gemma4:26b", "model": "gemma4:26b"}]},
                                                                        ["gemma4:26b", "nomic-embed-text:latest"])):
        assert _tested(ai, monkeypatch, _Says(said)) == {"ok": True, "models": names, "message": f"Connected: {len(names)} models installed"}, said

    def off():
        raise requests.ConnectionError("nobody there")
    assert _tested(ai, monkeypatch, off) == {"ok": False, "message": "Couldn't reach http://192.168.1.1: ConnectionError. Is that computer awake, and is Ollama set to listen on the network?"}
    # and the stand-in for one, asked for real
    monkeypatch.undo()
    from onenas import config
    real = _ok(ai.post("/api/ai/test", json={"url": config.OLLAMA_URL}))
    assert real["ok"] and "gemma4:26b" in real["models"] and real["message"] == "Connected: 2 models installed"


@pytest.mark.parametrize("answer", [_Says({"status": "ok", "device": "router"}), _Says([1, 2]), _Says({"models": "none"}), _Says({"models": [{"model": "x"}]}), _Says()],
                         ids=["a router's own", "a list", "models in a word", "a model without a name", "a page"])
def test_system_check_doesnt_take_another_program_for_ollama_either(ai, monkeypatch, answer):
    """There it was "Ollama answers at 192.168.1.1, but these models aren't on it: download them", or "The check itself stopped"."""
    from addon_ai import check
    from onenas import config
    monkeypatch.setattr(config, "OLLAMA_URL", "http://192.168.1.1")

    def row(said):
        monkeypatch.setattr(check.requests, "get", lambda url, **kw: said)
        r = _ok(ai.post("/api/selfcheck/ai"))
        return r["state"], r["said"], r["fix"]
    assert row(answer) == ("fail", "Something answers at 192.168.1.1, but not as Ollama does.", NOT_OLLAMA.split("does. ")[1] + " Put the right one in here.")
    # Ollama itself, with no model yet
    for none in ([], None):
        assert row(_Says({"models": none}))[1].startswith(f"Ollama answers at 192.168.1.1, but these models aren't on it: {config.OLLAMA_MODEL}")


# ---------------------------------------------------------------- an address for the AI that can't be one
def test_photos_wait_too_while_the_ais_address_has_a_mistake_in_it(ai, monkeypatch):
    """With two dots in a row in the AI's address, files wait for it to be put right (tests/test_fixes_x7.py). Looking at
    a photo, to describe it or to check it, asked the same address and ended in an error nobody was ready for: the
    checking of photos broke off with it, every minute anew."""
    import io

    import requests
    from PIL import Image
    from addon_ai import ollama
    from onenas import config, db, sensitive
    pic = io.BytesIO()
    Image.new("RGB", (64, 48), "navy").save(pic, "JPEG")
    photo = _file("Photos/shore.jpg", pic.getvalue())
    for attr, now in (("OLLAMA_URL", "http://192.168.1..20:11434"), ("SENSITIVE_CHECK", True)):
        monkeypatch.setattr(config, attr, now)
    for look in (ollama.caption, ollama.sensitive):
        with pytest.raises(requests.ConnectionError):       # as from a computer that's off
            look(pic.getvalue())
    with db.connect() as c:
        assert sensitive.next_batch(c) == 0
    assert _rows("SELECT sensitive, sensitive_by FROM items WHERE id = %s", photo) == [{"sensitive": None, "sensitive_by": None}]
