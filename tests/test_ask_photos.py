"""Asking for photos by what's in them (addon_ai/ask.py): picture search and named people, not the AI."""
import json
import os

import pytest
from conftest import client, reset_db
from test_lighter import _add

pytestmark = pytest.mark.skipif(not os.environ.get("ONENAS_TESTS"), reason="needs the test database")


def test_which_questions_are_about_whats_in_photos():
    client(addons=("ai",))
    from addon_ai.ask import photo_question as pq
    what = lambda q: (pq(q) or {}).get("what")  # noqa: E731
    for q in ("show me all photos with a dog in them", "Find pictures of a dog", "photos of a dog", "do I have any photos of a dog?",
              "how many photos do I have with a dog", "which photos have a dog", "photos that have a dog", "Can you show me images of a dog?"):
        assert what(q) == "a dog", q
    assert what("show me my beach photos") == "beach" and what("show me all dog pictures") == "dog"
    assert pq("find videos of the birthday party") == {"what": "the birthday party", "kind": "videos", "year": None, "month": None}
    assert pq("photos of a dog from June 2024") == {"what": "a dog", "kind": "photos", "year": 2024, "month": 6}
    assert pq("photos with a dog in them in 2023")["year"] == 2023
    assert what("photos of a dog in the snow") == "a dog in the snow"
    for q in ("When does my car insurance renew?", "How much did I pay the photo studio?", "show me photos from 2024", "show me my latest photos",
              "find the manual for the camera", "How much did the wedding pictures cost?", "show me more photos", "Which warranties expire soon?"):
        assert pq(q) is None, q


def _ask(cl, q, **body):
    r = cl.post("/api/ask", json={"messages": [{"role": "user", "content": q}], **body})
    out = [json.loads(line) for line in r.text.strip().split("\n")]
    assert out[-1] == {"done": True} and not any("error" in d or "sources" in d for d in out), out
    return [p["name"] for d in out for p in d.get("photos", [])], "".join(d.get("t", "") for d in out)


def test_ask_shows_the_photos(monkeypatch):
    reset_db()
    cl = client(addons=("ai",))
    from addon_ai import ask
    from onenas import config, db, pictures
    monkeypatch.setattr(ask.requests, "post", lambda *a, **k: pytest.fail("the AI isn't needed for this"))
    monkeypatch.setattr(config, "refresh", lambda c: None)
    monkeypatch.setattr(config, "PICTURE_SEARCH", False)
    names, said = _ask(cl, "show me all photos with a dog in them")
    assert names == [] and "Photos page" in said

    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    monkeypatch.setattr(pictures, "text_vector", lambda q: [1.0 if "dog" in q else 0.0, 0.0 if "dog" in q else 1.0] + [0.0] * 510)
    with db.connect() as c:
        for n, v, when in (("Pets/rex.jpg", 0.30, "2024-06-05"), ("Pets/fido.jpg", 0.28, "2023-01-05"), ("Trip/sea.jpg", 0.10, "2024-06-05"),
                           ("Private/spot.jpg", 0.29, "2024-06-05")):
            _add(c, n, "")
            c.execute("UPDATE items SET mtime = %s WHERE path = %s", (when, n))
            c.execute("INSERT INTO image_vectors (item_id, embedding, mtime) SELECT id, %s::vector, mtime FROM items WHERE path = %s",
                      (str([v, 0.0, (1 - v * v) ** 0.5] + [0.0] * 509), n))
        pid = c.execute("INSERT INTO people (name) VALUES ('Sam') RETURNING id").fetchone()["id"]
        c.execute("INSERT INTO faces (item_id, box, embedding, person_id) SELECT id, '{0,0,1,1}', %s::vector, %s FROM items WHERE path = 'Trip/sea.jpg'",
                  (str([1.0] + [0.0] * 127), pid))
    names, said = _ask(cl, "show me all photos with a dog in them")
    assert names == ["rex.jpg", "spot.jpg", "fido.jpg"] and said.startswith("3 photos that look like “a dog”")
    assert _ask(cl, "photos of a dog from June 2024")[0] == ["rex.jpg", "spot.jpg"]
    assert _ask(cl, "photos of a dog", folder="Pets")[0] == ["rex.jpg", "fido.jpg"]
    assert _ask(cl, "show me photos of sam")[0] == ["sea.jpg"]
    assert _ask(cl, "show me photos of a tractor") == ([], "No photos look like “a tractor”.")

    # another account's private photo isn't among them
    from onenas import accounts
    monkeypatch.setattr(accounts, "scope_sql", lambda col="path": (f" AND {col} NOT LIKE %s", ["Private/%"]))
    assert _ask(cl, "photos of a dog")[0] == ["rex.jpg", "fido.jpg"]
