"""One account can't see or change what's in another's home folder: every page and every change is tried."""
import os
import re
from datetime import date

import pytest
from conftest import client, reset_db
from psycopg.types.json import Jsonb

PW = "Probe-Horse-77-Long"
ANN, BOB = ({"id": i, "name": n, "role": "editor", "folders": []} for i, n in ((1, "Ann"), (2, "Bob")))


# every add-on with pages of its own (Edit documents and Remote access are containers)
ADDONS = ("rentals", "taxes", "household", "ai", "vehicles", "subscriptions", "business", "family", "recipes", "binder", "resumes", "travel", "shipping")


@pytest.fixture
def two(monkeypatch, tmp_path):
    """Ann's private files, in every table that could give them away, and Bob, who may change shared files."""
    from fastapi.testclient import TestClient
    from onenas import api, auth, config, db
    reset_db()
    client(ADDONS)
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    ids = {}

    def put(c, path, **k):
        os.makedirs(tmp_path / os.path.dirname(path), exist_ok=True)
        (tmp_path / path).write_text("x")
        k = {"path": path, "name": os.path.basename(path), "ext": os.path.splitext(path)[1], "size": 9, "status": "done", "hash": "aa" * 32, **k}
        return c.execute(f"INSERT INTO items ({', '.join(k)}) VALUES ({', '.join(['%s'] * len(k))}) RETURNING id", list(k.values())).fetchone()["id"]

    with db.connect() as c:
        for n in ("Ann", "Bob"):
            c.execute("INSERT INTO users (name, role, folders, pw_hash) VALUES (%s, 'editor', '{}', %s)", (n, auth.hash_password(PW)))
        words = {"title": "zzsecret", "summary": "zzsecret", "category": "zzsecret", "correspondent": "zzsecret", "tags": ["zzsecret"],
                 "text_content": "zzsecret words", "doc_type": "bill", "error": "zzsecret"}
        ids["a"] = put(c, "Users/Ann/zzsecret.pdf", expires="2027-01-05", **words)
        ids["copy"] = put(c, "Users/Ann/Sub/zzsecret.pdf", **words)
        put(c, "Users/Ann/zzsecret W-2.pdf", **{**words, "title": "zzsecret W-2", "doc_type": "tax", "doc_date": f"{date.today().year - 1}-06-01", "hash": None})
        ids["photo"] = put(c, "Users/Ann/zzsecret.jpg", hash="bb" * 32)
        ids["song"] = put(c, "Users/Ann/zzsecret.mp3", hash="ee" * 32, meta=Jsonb({"Artist": "zzsecret", "Album": "zzsecret", "Title": "zzsecret"}))
        ids["list"] = c.execute("INSERT INTO playlists (name) VALUES ('Mix') RETURNING id").fetchone()["id"]
        c.execute("INSERT INTO playlist_items VALUES (%s, %s, 1)", (ids["list"], ids["song"]))
        c.execute("INSERT INTO play_positions VALUES (%s, 99, 999)", (ids["song"],))
        os.makedirs(tmp_path / "Users/Bob")
        os.makedirs(tmp_path / "_originals/Users/Ann")
        ids["family"] = put(c, "Shared/family.txt", hash="cc" * 32)
        c.execute("UPDATE items SET status = 'error' WHERE id = %s", (ids["copy"],))
        sug = "INSERT INTO suggestions (item_id, from_path, to_path, confidence, status, decided_at) VALUES (%s, %s, %s, 0.9, %s, now()) RETURNING id"
        ids["wait"] = c.execute(sug, (ids["a"], "Users/Ann/zzsecret.pdf", "Shared/zzsecret.pdf", "pending")).fetchone()["id"]
        ids["done"] = c.execute(sug, (ids["copy"], "Users/Ann/zz0.pdf", "Users/Ann/Sub/zzsecret.pdf", "approved")).fetchone()["id"]
        ids["move"] = c.execute("INSERT INTO moves (suggestion_id, item_id, from_path, to_path, batch) VALUES (%s, %s, 'Users/Ann/zz0.pdf', 'Users/Ann/Sub/zzsecret.pdf', 'b1') RETURNING id",
                                (ids["done"], ids["copy"])).fetchone()["id"]
        os.makedirs(tmp_path / "_to_delete/Users/Ann")
        (tmp_path / "_to_delete/Users/Ann/zzsecret.txt").write_text("x")
        c.execute("INSERT INTO moves (from_path, to_path) VALUES ('Users/Ann/zzsecret.txt', '_to_delete/Users/Ann/zzsecret.txt')")
        who = c.execute("INSERT INTO people (name) VALUES ('Someone') RETURNING id").fetchone()["id"]
        ids["face"] = c.execute("INSERT INTO faces (item_id, box, person_id, embedding) VALUES (%s, %s, %s, %s::vector) RETURNING id",
                                (ids["photo"], [0.1, 0.1, 0.2, 0.2], who, str([0.1] * 128))).fetchone()["id"]
        # what add-ons keep about her files, and what's in the add-ons only the owner opens
        def one(sql, *a):
            return c.execute(sql + " RETURNING id", a).fetchone()["id"]
        ids["car"] = one("INSERT INTO vehicles (name) VALUES ('Car')")
        one("INSERT INTO vehicle_service (vehicle_id, done_on, what, item_id) VALUES (%s, '2026-01-02', 'Oil', %s)", ids["car"], ids["a"])
        ids["job"] = one("INSERT INTO home_tasks (name) VALUES ('Filter')")
        one("INSERT INTO home_task_log (task_id, done_on, item_id) VALUES (%s, '2026-01-02', %s)", ids["job"], ids["a"])
        one("INSERT INTO inventory (name, files) VALUES ('TV', %s)", [ids["a"]])
        ids["trip"] = one("INSERT INTO travel_trips (name, destination) VALUES ('Trip', 'zzsecre')")
        one("INSERT INTO travel_bookings (trip_id, title, item_id) VALUES (%s, 'zzsecret', %s)", ids["trip"], ids["a"])
        ids["recipe"] = one("INSERT INTO recipes (item_id, title, ingredients, tags) VALUES (%s, 'zzsecret', '{zzsecret}', '{zzsecret}')", ids["a"])
        c.execute("INSERT INTO meal_plan VALUES (current_date, 'dinner', %s)", (ids["recipe"],))
        ids["house"] = one("INSERT INTO properties (name, keywords) VALUES ('House', '{zzsecre}')")
        one("INSERT INTO units (property_id, name, lease_item_id) VALUES (%s, 'A', %s)", ids["house"], ids["a"])
        kin = one("INSERT INTO family_people (name) VALUES ('zzsecret')")
        one("INSERT INTO family_records (person_id, kind, title, expires) VALUES (%s, 'id', 'zzsecret passport', current_date + 9)", kin)
        one("INSERT INTO biz_invoices (number, issued, due, amount) VALUES ('zzsecret', current_date, current_date + 9, 5)")
        one("INSERT INTO job_apps (company, status, interview_on, follow_up) VALUES ('zzsecret', 'interview', current_date + 3, current_date + 3)")
        c.execute("INSERT INTO subscription_marks (key, name, trial_ends) VALUES ('zz', 'zzsecret', current_date + 9)")
        c.execute("INSERT INTO reminders (item_id, text, on_date) VALUES (%s, 'zzsecret', current_date + 3)", (ids["a"],))
        c.execute("INSERT INTO shares (token, path, is_dir, created_by, expires_at) VALUES ('tok', 'Users/Ann/zzsecret.pdf', false, 'Ann', now() + interval '9 days')")

    def signin(name):
        auth.reset_limits()
        t = TestClient(api.app, raise_server_exceptions=False)
        assert t.post("/api/login", json={"name": name, "password": PW}).status_code == 200
        return t
    return ids, signin, tmp_path


ASK = {"/api/search": ["?q=zzsecret", "?sort=newest"], "/api/suggest": ["?q=zzs"], "/api/browse": ["", "?path=Users", "?path=Users/Ann"],
       "/api/suggestions": ["", "?by=from&key=Users/Ann", "?status=approved"], "/api/suggestions/groups": ["?by=to", "?by=from", "?by=category"]}


def test_no_page_shows_anothers_files(two):
    from onenas import accounts, api
    ids, signin, _ = two
    ann, bob = signin("Ann"), signin("Bob")
    tried, shown, leaks = 0, set(), {}
    for path, methods in api.app.openapi()["paths"].items():
        if "get" not in methods or not path.startswith("/api/"):
            continue
        for i in sorted(set(ids.values())) if "{" in path else [0]:
            url = re.sub(r"\{[^}]*\}", str(i), path)
            if not accounts.allowed(BOB, "GET", url):
                continue
            for q in ASK.get(path, [""]):
                r = bob.get(url + q)
                assert r.status_code < 500, url + q
                tried += 1
                # what was asked comes back in some replies
                if "zzsecret" in r.text.lower().replace('"q":"zzsecret"', ""):
                    leaks[path + q] = r.text[:200]
                if path in ASK or path in ("/api/trash", "/api/moves", "/api/stats", "/api/analytics", "/api/suggestions/history", "/api/duplicates", "/api/music/tracks"):
                    if "zzsecret" in ann.get(url + q).text:
                        shown.add(path)
    assert not leaks
    assert tried > 100
    # and it is there to be shown: Ann sees it on these
    assert {"/api/search", "/api/browse", "/api/suggestions", "/api/suggestions/groups", "/api/suggestions/history", "/api/trash", "/api/moves",
            "/api/stats", "/api/analytics", "/api/duplicates", "/api/music/tracks"} <= shown, shown


def test_no_change_reaches_anothers_files(two):
    from onenas import accounts, db
    ids, signin, root = two
    bob = signin("Bob")
    a, wait, done, move = ids["a"], ids["wait"], ids["done"], ids["move"]
    trash = "_to_delete/Users/Ann/zzsecret.txt"

    def now():
        with db.connect() as c:
            rows = [c.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in ("suggestions", "moves", "faces", "reminders", "shares", "folder_shares", "upload_links", "device_keys")]
            rows.append(c.execute("SELECT * FROM play_positions").fetchall())
            rows.append(c.execute("SELECT id, path, title, tags, category, locked, status, ocr_state, vision_requested, pdf_lock, updated_at FROM items ORDER BY id").fetchall())
        return rows, sorted(os.path.join(d, f) for d, ds, fs in os.walk(root) for f in ds + fs)
    before = now()
    for method, url, body in (
            ("PATCH", f"/api/items/{a}", {"title": "x"}), ("POST", "/api/items/bulk", {"ids": [a], "add_tags": ["x"]}),
            ("POST", f"/api/items/{a}/sensitive", {"sensitive": True}), ("POST", f"/api/items/{a}/reminders", {"text": "x", "on_date": "2027-01-01"}),
            ("POST", f"/api/items/{a}/pdf-password", {"skip": True}), ("POST", "/api/rename/apply", {"ids": [a], "pattern": "{name}-x"}),
            ("POST", "/api/shares", {"item_id": a, "days": 1}), ("POST", "/api/shares", {"path": "Users/Ann", "days": 1}),
            ("POST", "/api/upload-links", {"folder": "Users/Ann", "days": 1}), ("POST", "/api/fs/folder", {"path": "Users/Ann", "name": "x"}),
            ("POST", "/api/fs/move", {"folders": ["Users/Ann/Sub"], "to": "Shared"}), ("POST", "/api/fs/move", {"item_ids": [a], "to": "Shared"}),
            ("POST", "/api/fs/rename", {"path": "Users/Ann/Sub", "name": "x"}), ("POST", "/api/fs/rename", {"item_id": a, "name": "x"}),
            ("POST", "/api/fs/trash", {"folders": ["Users/Ann/Sub"]}), ("POST", "/api/fs/trash", {"item_ids": [a]}), ("POST", "/api/trash/restore", {"paths": [trash]}),
            # the folder with everyone's private folders in it, and places in it that are nobody's yet
            ("POST", "/api/fs/move", {"folders": ["Users"], "to": "Shared"}), ("POST", "/api/fs/rename", {"path": "Users", "name": "x"}),
            ("POST", "/api/fs/trash", {"folders": ["Users"]}), ("POST", "/api/trash/restore", {"paths": ["_to_delete/Users"]}),
            ("POST", "/api/fs/move", {"folders": ["_originals"], "to": "Shared"}), ("POST", "/api/fs/folder", {"path": "Users", "name": "Carol"}),
            ("POST", "/api/fs/rename", {"path": "Users/Bob", "name": "Carol"}), ("POST", "/api/fs/move", {"folders": ["Shared"], "to": "Users"}),
            ("POST", "/api/shares", {"path": "Users"}), ("POST", "/api/upload-links", {"folder": "Users"}), ("POST", "/api/phone", {"folder": "Users"}),
            ("POST", "/api/shared/folders", {"path": "Users", "users": [1]}), ("POST", "/api/shared/folders", {"path": "Users/Ann", "users": [1]}),
            ("PUT", f"/api/music/position/{ids['song']}", {"position": 50, "duration": 900}),
            ("POST", "/api/duplicates/resolve", {"keep_id": a, "remove_ids": [ids["copy"]]}),
            ("POST", "/api/duplicates/folders/resolve", {"keep": "Users/Ann", "remove": "Users/Ann/Sub"}),
            ("POST", "/api/similar/keep", {"keep": ids["family"], "remove": [ids["photo"]]}),
            ("POST", f"/api/moves/{move}/undo", {}), ("POST", "/api/moves/batch/b1/undo", {}),
            ("POST", f"/api/suggestions/{wait}/approve", {}), ("POST", f"/api/suggestions/{wait}/reject", {}),
            ("POST", "/api/suggestions/bulk", {"action": "reject", "ids": [wait]}), ("POST", "/api/suggestions/bulk", {"action": "approve", "group": {"all": True}}),
            ("POST", f"/api/suggestions/{done}/undo", {}), ("POST", "/api/suggestions/undo", {"ids": [done]}), ("POST", "/api/suggestions/undo", {"filter": {}}),
            ("POST", f"/api/faces/{ids['face']}", {"rejected": True})):
        assert accounts.allowed(BOB, method, url), url           # one an editor may otherwise use
        r = bob.request(method, url, json=body)
        assert "zzsecret" not in r.text, (url, r.text)
        assert now() == before, (method, url, body, r.status_code, r.text[:200])
    # Ann still can
    ann = signin("Ann")
    assert ann.patch(f"/api/items/{a}", json={"title": "Mine"}).json()["title"] == "Mine"
    assert ann.post("/api/trash/restore", json={"paths": [trash]}).json()["restored"] == 1
    assert ann.post(f"/api/suggestions/{wait}/reject").status_code == 200


def test_an_addon_wont_point_at_anothers_file(two):
    """A service, a job or a booking can carry a file's number; its page then says where that file is."""
    ids, signin, _ = two
    from onenas import db
    bob = signin("Bob")
    car, job = ids["car"], ids["job"]
    with db.connect() as c:
        kept = c.execute("INSERT INTO vehicle_service (vehicle_id, what, done_on) VALUES (%s, 'Oil', '2026-01-02') RETURNING id", (car,)).fetchone()["id"]
    assert bob.post(f"/api/vehicles/{car}/service", json={"what": "x", "item_id": ids["a"]}).status_code == 404
    assert bob.put(f"/api/vehicle-service/{kept}", json={"item_id": ids["a"]}).status_code == 404
    assert bob.post(f"/api/vehicles/{car}/service", json={"what": "x", "item_id": ids["family"]}).status_code == 200
    assert bob.post(f"/api/upkeep/{job}/done", json={"item_id": ids["a"]}).status_code == 404
    assert bob.post(f"/api/trips/{ids['trip']}/bookings", json={"item_id": ids["a"]}).status_code == 404
    bob.post("/api/inventory", json={"name": "x", "files": [ids["a"]]})
    bob.post(f"/api/properties/{ids['house']}/units", json={"name": "B", "lease_item_id": ids["a"]})
    assert "zzsecret" not in bob.get("/api/inventory").text + bob.get(f"/api/properties/{ids['house']}/units").text
    # one that Ann attached herself: Bob sees the job, not her file
    page, log = bob.get(f"/api/vehicles/{car}"), bob.get(f"/api/upkeep/{job}/log")
    assert page.status_code == log.status_code == 200 and len(page.json()["service"]) == 3 and len(log.json()) == 1
    assert "zzsecret" not in page.text + log.text
    assert "zzsecret" in signin("Ann").get(f"/api/upkeep/{job}/log").text


def test_filing_leaves_private_files_private(two, monkeypatch):
    from onenas import db, organize, reading
    ids, _, root = two
    os.makedirs(root / "Taxes")
    os.makedirs(root / "Users/Ann/Bills")
    with db.connect() as c:
        c.execute("DELETE FROM suggestions")
        private, shared = ({"id": ids[k], "path": p, "name": os.path.basename(p)} for k, p in (("a", "Users/Ann/zzsecret.pdf"), ("family", "Shared/family.txt")))
        say = lambda folder, **k: {"confidence": 1.0, "suggested_folder": folder, "suggested_name": "", **k}
        assert organize.propose(c, private, say("Taxes")) is None                      # out of a home folder: never
        assert organize.propose(c, private, say("Taxes", by_rule=True)) is None        # nor because of a rule
        assert organize.propose(c, shared, say("Users/Ann/Bills")) is None             # into one: not on a guess
        assert organize.propose(c, shared, say("Users/Ann/Bills", by_rule=True))       # but a rule names it
        assert organize.propose(c, private, say("Users/Ann/Bills"))                    # around in one's own: yes
    every = ["Shared", "Taxes", "Users", "Users/Ann"]
    assert reading._folders_for(shared, every) == ["Shared", "Taxes"]
    assert reading._folders_for(private, every) == ["Users/Ann", "Users/Ann/Bills", "Users/Ann/Sub"]


def test_taking_access_back_takes_all_of_it(two):
    from fastapi.testclient import TestClient
    from onenas import api, db
    ids, signin, _ = two
    out = TestClient(api.app)
    ann, bob, owner = signin("Ann"), signin("Bob"), client()
    with db.connect() as c:
        c.execute("INSERT INTO users (name, role, folders, pw_hash) SELECT 'Vic', 'viewer', '{}', pw_hash FROM users WHERE name = 'Ann'")
        u = {r["name"]: r["id"] for r in c.execute("SELECT id, name FROM users")}
        c.execute("UPDATE items SET sensitive = false")
    vic, sub, it = signin("Vic"), "Users/Ann/Sub", ids["copy"]
    assert ann.post("/api/shared/folders", json={"path": sub, "users": [u["Bob"]]}).json()["shared_with"] == [u["Bob"]]
    assert bob.get(f"/api/file/{it}").status_code == 200
    # Bob may use it, not pass it on: to another account, to the internet, or through an album
    assert bob.post("/api/shared/folders", json={"path": sub, "users": [u["Vic"]]}).status_code == 403
    assert bob.post("/api/shares", json={"path": sub}).status_code == 403
    assert bob.post("/api/shares", json={"item_id": it}).status_code == 403
    album = bob.post("/api/albums", json={"name": "Mine", "items": [it, ids["family"]]}).json()["id"]
    bob.put(f"/api/albums/{album}/share", json={"users": [u["Vic"]]})
    seen = lambda who: {x["id"] for x in who.get(f"/api/albums/{album}").json()["items"]}
    assert seen(bob) == {it, ids["family"]} and seen(vic) == {ids["family"]}
    assert vic.get(f"/api/albums/{album}/file/{it}").status_code == 404
    link = bob.post("/api/upload-links", json={"folder": sub}).json()["url"].rsplit("/", 1)[1]
    assert out.get(f"/u/{link}").status_code == 200
    with db.connect() as c:                                   # one passed on before this was refused
        c.execute("INSERT INTO folder_shares (path, user_id, from_who) VALUES (%s, %s, %s)", (sub, u["Vic"], f"user:{u['Bob']}"))
    for s in [x for x in ann.get("/api/shared").json()["mine"] if x["user_id"] == u["Bob"]]:
        ann.delete(f"/api/shared/folders/{s['id']}")
    assert bob.get(f"/api/file/{it}").status_code == vic.get(f"/api/file/{it}").status_code == 404
    assert seen(bob) == {ids["family"]} and bob.get(f"/api/albums/{album}/file/{it}").status_code == 404
    assert out.get(f"/u/{link}").status_code == 404
    # Ann's own photos in an album she shares do show, which is what it's for
    album = ann.post("/api/albums", json={"name": "Trip", "items": [ids["photo"]]}).json()["id"]
    ann.put(f"/api/albums/{album}/share", json={"users": [u["Bob"]]})
    assert seen(bob) == {ids["photo"]}
    # links go with the account that made them, and an account of the same name later doesn't bring them back
    made = [bob.post("/api/shares", json={"path": "Shared"}).json()["url"].rsplit("/", 1)[1] for _ in range(2)]
    works = lambda: [out.get(f"/s/{t}").status_code for t in made]
    assert works() == [200, 200]
    owner.put(f"/api/accounts/{u['Bob']}", json={"name": "Rob"})
    assert works() == [200, 200]
    owner.put(f"/api/accounts/{u['Bob']}", json={"disabled": True})
    assert works() == [404, 404]
    owner.put(f"/api/accounts/{u['Bob']}", json={"disabled": False})
    owner.delete(f"/api/accounts/{u['Bob']}")
    owner.post("/api/accounts", json={"name": "Rob", "role": "editor", "password": PW})
    assert works() == [404, 404]


def test_a_locked_folder_stays_locked_when_the_one_around_it_moves(two):
    _, _, root = two
    owner = client()
    os.makedirs(root / "Papers/IDs")
    assert owner.post("/api/locked", json={"path": "Papers/IDs"}).status_code == 200
    assert owner.post("/api/fs/rename", json={"path": "Papers", "name": "Old"}).status_code == 400
    assert owner.post("/api/fs/trash", json={"folders": ["Papers"]}).json()["trashed"] == 0
    assert owner.post("/api/fs/move", json={"folders": ["Papers"], "to": "Shared"}).json()["moved"] == 0
    assert (root / "Papers/IDs").is_dir()


def test_files_that_could_run_as_onenas_download(two):
    from onenas import db, delivery
    _, _, root = two
    for name in ("a.html", "a.HTM", "a.xhtml", "a.xht", "a.svg", "a.svgz", "a.xml", "a.xsl", "a.xslt", "a.rdf", "a.atom", "a.wsdl", "a.xpdl", "a.js", "a.mjs"):
        assert delivery.shown(name) == "attachment", name
    for name in ("a.pdf", "a.jpg", "a.png", "a.heic", "a.mp4", "a.mp3", "a.txt", "a.csv", "a.md", "a"):
        assert delivery.shown(name) == "inline", name
    owner = client()
    link = owner.post("/api/upload-links", json={"folder": "Shared"}).json()["url"].rsplit("/", 1)[1]
    assert owner.put(f"/u/{link}/file?name=evil.xsl", content=b"<script xmlns='http://www.w3.org/1999/xhtml'/>").status_code == 200
    page = b"<script>alert(1)</script>"
    (root / "Shared/note.html").write_bytes(page)
    with db.connect() as c:
        from onenas import extract, versions
        got = c.execute("SELECT id FROM items WHERE name = 'evil.xsl'").fetchone()["id"]
        h = extract.file_hash(str(root / "Shared/note.html"), len(page))
        n = c.execute("INSERT INTO items (path, name, ext, size, mtime, hash) VALUES ('Shared/note.html', 'note.html', '.html', %s, now(), %s) RETURNING *", (len(page), h)).fetchone()
        versions._keep_now(c, dict(n))
        v = c.execute("SELECT id FROM file_versions WHERE item_id = %s", (n["id"],)).fetchone()["id"]
    share = owner.post("/api/shares", json={"path": "Shared"}).json()["url"].rsplit("/", 1)[1]
    for url in (f"/api/file/{got}", f"/s/{share}/f/{got}", f"/api/file/{n['id']}", f"/api/items/{n['id']}/versions/{v}/file"):
        r = owner.get(url)
        assert r.status_code == 200 and r.headers["content-disposition"].startswith("attachment"), url


def test_wrong_passwords_sent_at_once_all_count(two):
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    with ThreadPoolExecutor(20) as ex:
        said = list(ex.map(lambda i: TestClient(api.app).post("/api/login", json={"password": f"wrong {i}"}).status_code, range(40)))
    auth.reset_limits()
    assert said.count(401) <= auth.FAIL_LIMIT and set(said) == {401, 429}
    assert not auth._trying
