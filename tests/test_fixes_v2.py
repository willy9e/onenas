"""Search by meaning and photo search, the bookkeeping around them: watching how far they've got isn't
using OneNAS."""
import pytest

from conftest import client, reset_db


@pytest.fixture()
def cl():
    from onenas import memo, tasks
    reset_db()
    tasks._now.clear(); tasks._did.clear(); tasks._counts.clear(); tasks._last_detail.clear()
    memo.forget()
    return client(addons=())


# ---------------------------------------------------------------- how far they've got
def test_watching_how_far_it_got_isnt_using_onenas(cl, monkeypatch):
    """Settings asks every second or two while a model downloads, and the iPhone app while there's something
    to go. Each time counted as somebody using OneNAS, and the work they were watching held off for that."""
    from onenas import background, db

    def held_off_by(path):
        monkeypatch.setattr(background, "_last_seen", 0.0)
        with db.connect() as c:
            db.set_state(c, "ui_seen", "0")
        assert cl.get(path).status_code == 200, path
        with db.connect() as c:
            return background.busy(c)                      # what the worker looks at before the heavy jobs
    assert [p for p in ("/api/meaning", "/api/pictures", "/api/pictures/chip") if held_off_by(p)] == []
    assert held_off_by("/api/pictures/search?q=dog") and held_off_by("/api/browse")        # somebody searching or looking around is using it
