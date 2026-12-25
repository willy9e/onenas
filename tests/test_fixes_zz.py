"""Small faults that came to light while the repairs were put together."""
import os

import pytest

from conftest import ROOT, client, reset_db


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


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
