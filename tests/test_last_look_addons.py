"""The last look at the add-ons before 0.27.0: what they did that a person would meet, tried on the whole of it."""
import os
import time
from types import SimpleNamespace

import pytest
from conftest import client, reset_db


def _nas(tmp_path, monkeypatch, *addons):
    """Signed in as the owner, with these add-ons and a NAS folder of its own."""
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


def _file(rel, body):
    """A file on the disk, found by a scan. Its id."""
    from onenas import db, scanner
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(body)
    with db.connect() as c:
        return scanner.index_one(c, rel)


def _read(rel):
    with open(_full(rel), "rb") as f:
        return f.read()


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- the document editor
@pytest.fixture()
def ed(tmp_path, monkeypatch):
    return _nas(tmp_path, monkeypatch, "docedit")


def _opened(ed, monkeypatch, item, hours=0):
    """What the page was given for a document it opened so many hours ago."""
    from addon_docedit import docedit
    with monkeypatch.context() as m:
        m.setattr(docedit, "time", SimpleNamespace(time=lambda: time.time() - hours * 3600))
        return _ok(ed.get(f"/api/docedit/config/{item}"))["config"]


def _saved(ed, monkeypatch, cfg, body, status=2):
    """The editor's server says that a document it has open was saved (6), or closed by the last who had it open (2)."""
    from addon_docedit import docedit
    monkeypatch.setattr(docedit, "_fetch_edited", lambda url: body)
    said = {"key": cfg["document"]["key"], "status": status, "url": "http://x/office/cache/files/out.docx", "users": ["owner"]}
    return ed.post(cfg["editorConfig"]["callbackUrl"].replace(docedit.SELF, ""), json={**said, "token": docedit.jwt_sign(said)})


@pytest.mark.parametrize("hours", [30, 24 * 9])
def test_a_document_left_open_for_days_is_still_saved(ed, monkeypatch, hours):
    """The link the editor's server saves by was good for twelve hours after the document was opened. In one that stayed
    open overnight, what was written the next day was refused, at Save and when it was closed, and wasn't on the NAS."""
    from addon_docedit import docedit
    doc = _file("Docs/plan.docx", b"PK first draft")
    cfg = _opened(ed, monkeypatch, doc, hours)
    assert _ok(_saved(ed, monkeypatch, cfg, b"PK written today", status=6)) == {"error": 0} and _read("Docs/plan.docx") == b"PK written today"
    assert _ok(_saved(ed, monkeypatch, cfg, b"PK and this evening")) == {"error": 0} and _read("Docs/plan.docx") == b"PK and this evening"
    # the one it fetches the document by, which needs no more than itself, is for the opening alone, as it was
    assert ed.get(cfg["document"]["url"].replace(docedit.SELF, "")).status_code == 403
    # and neither is good for ever, nor one that was changed
    old = _opened(ed, monkeypatch, doc, 24 * 400)
    assert _saved(ed, monkeypatch, old, b"PK long ago").status_code == 403
    cfg["editorConfig"]["callbackUrl"] = cfg["editorConfig"]["callbackUrl"].replace("&u=", "&u=9")
    assert _saved(ed, monkeypatch, cfg, b"PK somebody else's").status_code == 403 and _read("Docs/plan.docx") == b"PK and this evening"


# ---------------------------------------------------------------- the bank's exports
def test_a_blank_or_a_currencys_sign_inside_a_banks_amount_isnt_taken_out(tmp_path, monkeypatch):
    """Everywhere else "12€50" and "12 50" are no amount since "12,50" is understood, so that they never pass for 1250. In a
    bank's file they still did: there the blanks and the signs were taken out before the number was looked at. "12€50" had
    been left out before."""
    _nas(tmp_path, monkeypatch, "rentals")
    from addon_rentals import bank
    for typed in ("12€50", "12 50", "-12$50", "(12€50)", "12\u00a050 €"):
        assert bank._amount(typed) is None, typed
    for typed, meant in {"1 234,50 €": "1234.50", "- 45,00 €": "-45.00", "$ (1,234.50)": "-1234.50", "(1\u202f234,50 €)": "-1234.50", "\u00a0-$7.25 ": "-7.25", "€ -12,50": "-12.50",
                         "$": "None", "()": "None", "": "None"}.items():
        assert str(bank._amount(typed)) == meant, typed
    _file("Bank/checking.csv", "Date,Description,Amount\n2026-03-02,Hardware store,-1 234.50\n2026-03-03,Bakery,12€50\n2026-03-04,Rent,$950.00\n".encode())
    _, rows = bank.read_csv(_full("Bank/checking.csv"), "checking.csv")
    assert [(r["payee"], str(r["amount"])) for r in rows] == [("Hardware store", "-1234.50"), ("Rent", "950.00")]
