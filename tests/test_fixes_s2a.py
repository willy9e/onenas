"""Filing and organizing (organize.py): approving, rejecting and undoing when two things happen at
once, when a copy to another drive stops half way, and when what moved was a folder."""
import os
import shutil

from conftest import reset_db, client


def _root():
    from onenas import config
    return config.DATA_ROOT


def _setup():
    """Five files in S2a/Downloads, each with a suggestion waiting (as tests/test_review.py has them)."""
    reset_db()
    from onenas import config, db
    db.init(); config.invalidate()
    shutil.rmtree(f"{_root()}/S2a", ignore_errors=True); os.makedirs(f"{_root()}/S2a/Downloads")
    c = db.connect()
    rows = [("a.pdf", "S2a/Bills/Duke", 0.95, "Bills"), ("b.pdf", "S2a/Bills/Duke", 0.92, "Bills"),
            ("c.pdf", "S2a/Bills/Duke", 0.6, "Bills"), ("d.pdf", "S2a/Taxes/2025", 0.9, "Taxes"),
            ("e.pdf", "S2a/Taxes/2025", 0.5, None)]
    for name, folder, conf, cat in rows:
        open(f"{_root()}/S2a/Downloads/{name}", "w").write(name)
        iid = c.execute("INSERT INTO items (path, name, ext, status, category) VALUES (%s, %s, '.pdf', 'done', %s) RETURNING id",
                        (f"S2a/Downloads/{name}", name, cat)).fetchone()["id"]
        c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, %s, %s, 'x')",
                  (iid, f"S2a/Downloads/{name}", f"{folder}/{name}", conf))
    return c


def _waiting(cl):
    return {s["from_path"]: s for s in cl.get("/api/suggestions").json()}


# ---------------------------------------------------------------- one decision at a time
def test_approve_twice_at_once_moves_the_file_once(monkeypatch):
    from onenas import db, organize
    _setup()
    cl = client()
    a = _waiting(cl)["S2a/Downloads/a.pdf"]["id"]
    real, calls, second = organize._move, [], {}

    def slow_move(src, dst):
        calls.append(src)
        if len(calls) == 1:
            # the file is still being copied to another drive when Approve arrives again (a double
            # tap, a retry after a slow answer), and then a Reject
            with db.connect() as c2:
                for what in (organize.approve, organize.reject):
                    try:
                        what(c2, a)
                        second[what.__name__] = "went through"
                    except organize.MoveError as e:
                        second[what.__name__] = str(e)
        return real(src, dst)

    monkeypatch.setattr(organize, "_move", slow_move)
    r = cl.post(f"/api/suggestions/{a}/approve")
    assert second == {"approve": "suggestion not pending", "reject": "suggestion not pending"}
    assert r.status_code == 200 and r.json() == {"to_path": "S2a/Bills/Duke/a.pdf"}
    assert calls == ["S2a/Downloads/a.pdf"]                                       # moved once
    assert os.listdir(f"{_root()}/S2a/Bills/Duke") == ["a.pdf"] and not os.path.exists(f"{_root()}/S2a/Downloads/a.pdf")
    assert [(x["id"], x["status"]) for x in cl.get("/api/suggestions/history").json()["rows"]] == [(a, "approved")]
    assert len(cl.get("/api/moves").json()) == 1


def test_a_decision_that_fails_leaves_the_suggestion_free():
    """The lock goes with the decision, also when nothing came of it: the next one isn't turned away."""
    from onenas import db, organize
    import pytest
    _setup()
    cl = client()
    b = _waiting(cl)["S2a/Downloads/b.pdf"]["id"]
    with db.connect() as c1, db.connect() as c2:
        with pytest.raises(organize.MoveError, match="invalid target path"):
            organize.approve(c1, b, "../outside.pdf")
        assert organize.approve(c2, b) == "S2a/Bills/Duke/b.pdf"                   # on another connection
    # a Reject while another connection holds the suggestion is told so, as an Approve is
    d = _waiting(cl)["S2a/Downloads/d.pdf"]["id"]
    with db.connect() as c1:
        with organize._deciding(c1, d):
            r = cl.post(f"/api/suggestions/{d}/reject")
            assert r.status_code == 409 and r.json()["detail"] == "suggestion not pending"
            r = cl.post("/api/suggestions/bulk", json={"action": "reject", "ids": [d]}).json()
            assert r["done"] == [] and r["failed"] == [{"id": d, "error": "suggestion not pending"}]
    assert cl.post(f"/api/suggestions/{d}/reject").json() == {"ok": True}
    assert "S2a/Downloads/d.pdf" not in _waiting(cl)
