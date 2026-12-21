"""Review in groups: approve or reject every suggestion going to one folder (or from one folder,
or of one category) at once, optionally only the confident ones."""
import os, shutil
from conftest import reset_db, client

NAS = "/tmp/nas2"


def _setup():
    reset_db()
    from onenas import config, db
    db.init(); config.invalidate()
    shutil.rmtree(f"{NAS}/Rv", ignore_errors=True); os.makedirs(f"{NAS}/Rv/Downloads")
    c = db.connect()
    rows = [("a.pdf", "Rv/Bills/Duke", 0.95, "Bills"), ("b.pdf", "Rv/Bills/Duke", 0.92, "Bills"),
            ("c.pdf", "Rv/Bills/Duke", 0.6, "Bills"), ("d.pdf", "Rv/Taxes/2025", 0.9, "Taxes"),
            ("e.pdf", "Rv/Taxes/2025", 0.5, None)]
    for name, folder, conf, cat in rows:
        open(f"{NAS}/Rv/Downloads/{name}", "w").write(name)
        iid = c.execute("INSERT INTO items (path, name, ext, status, category) VALUES (%s, %s, '.pdf', 'done', %s) RETURNING id",
                        (f"Rv/Downloads/{name}", name, cat)).fetchone()["id"]
        c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, %s, %s, 'x')",
                  (iid, f"Rv/Downloads/{name}", f"{folder}/{name}", conf))
    return c


def test_groups_and_group_approval():
    c = _setup()
    cl = client()
    g = cl.get("/api/suggestions/groups?by=to").json()
    assert g["total"] == 5
    assert [(x["key"], x["n"]) for x in g["groups"]] == [("Rv/Bills/Duke", 3), ("Rv/Taxes/2025", 2)]
    assert g["groups"][0]["examples"][0] == "a.pdf"                          # most confident first
    assert [x["n"] for x in cl.get("/api/suggestions/groups?by=to&min_conf=0.9").json()["groups"]] == [2, 1]
    assert {x["key"] for x in cl.get("/api/suggestions/groups?by=from").json()["groups"]} == {"Rv/Downloads"}
    assert {x["key"] for x in cl.get("/api/suggestions/groups?by=category").json()["groups"]} == {"Bills", "Taxes", "(no category)"}
    assert cl.get("/api/suggestions/groups?by=i.path;drop").status_code == 400  # only fixed groupings
    one = cl.get("/api/suggestions?by=to&key=Rv/Bills/Duke&min_conf=0.9").json()
    assert sorted(s["to_path"] for s in one) == ["Rv/Bills/Duke/a.pdf", "Rv/Bills/Duke/b.pdf"]

    # approve the confident Duke bills: only those two move; the 60% one waits
    r = cl.post("/api/suggestions/bulk", json={"action": "approve", "group": {"by": "to", "key": "Rv/Bills/Duke", "min_conf": 0.9}}).json()
    assert len(r["done"]) == 2 and r["failed"] == []
    assert os.path.exists(f"{NAS}/Rv/Bills/Duke/a.pdf") and os.path.exists(f"{NAS}/Rv/Downloads/c.pdf")
    # reject a whole category
    r = cl.post("/api/suggestions/bulk", json={"action": "reject", "group": {"by": "category", "key": "Taxes"}}).json()
    assert len(r["done"]) == 1
    left = {s["to_path"] for s in cl.get("/api/suggestions").json()}
    assert left == {"Rv/Bills/Duke/c.pdf", "Rv/Taxes/2025/e.pdf"}
    # "approve all shown" at a confidence nothing reaches does nothing
    assert cl.post("/api/suggestions/bulk", json={"action": "approve", "group": {"all": True, "min_conf": 0.99}}).json()["done"] == []
    # a group needs a key (or all), and the action must be one of the two
    assert cl.post("/api/suggestions/bulk", json={"action": "approve", "group": {"by": "to"}}).status_code == 400
    assert cl.post("/api/suggestions/bulk", json={"action": "delete", "ids": [1]}).status_code == 400
    # every group move can be undone like any other
    moves = cl.get("/api/moves").json()
    assert len(moves) == 2 and cl.post(f"/api/moves/{moves[0]['id']}/undo").status_code == 200


def test_review_history_and_undo():
    c = _setup()
    cl = client()
    sid = {s["to_path"]: s["id"] for s in cl.get("/api/suggestions").json()}
    a, d = sid["Rv/Bills/Duke/a.pdf"], sid["Rv/Taxes/2025/d.pdf"]
    assert cl.post(f"/api/suggestions/{a}/approve").status_code == 200
    assert cl.post(f"/api/suggestions/{d}/reject").status_code == 200
    h = cl.get("/api/suggestions/history").json()
    assert [(r["id"], r["status"]) for r in h["rows"]] == [(d, "rejected"), (a, "approved")]      # newest first
    assert h["counts"] == {"approved": 1, "rejected": 1} and all(r["can_undo"] for r in h["rows"])
    assert [r["id"] for r in cl.get("/api/suggestions/history?status=approved").json()["rows"]] == [a]
    assert cl.get("/api/suggestions/history?status=pending").status_code == 400

    # undo the approval: the file goes back and the suggestion waits again
    assert os.path.exists(f"{NAS}/Rv/Bills/Duke/a.pdf")
    assert cl.post(f"/api/suggestions/{a}/undo").json()["result"] == "moved back and back in Review"
    assert os.path.exists(f"{NAS}/Rv/Downloads/a.pdf") and not os.path.exists(f"{NAS}/Rv/Bills/Duke/a.pdf")
    # undo the rejection: it waits again too
    assert cl.post(f"/api/suggestions/{d}/undo").json()["result"] == "back in Review"
    assert {a, d} <= {s["id"] for s in cl.get("/api/suggestions").json()}
    assert cl.get("/api/suggestions/history").json()["rows"] == []
    assert cl.post(f"/api/suggestions/{a}/undo").status_code == 409                  # already waiting
    # approve again, then undo the move in History: Review's undo just puts it back in the queue
    assert cl.post(f"/api/suggestions/{a}/approve").status_code == 200
    mid = cl.get("/api/moves").json()[0]["id"]
    assert cl.post(f"/api/moves/{mid}/undo").status_code == 200
    row = cl.get("/api/suggestions/history").json()["rows"][0]
    assert row["id"] == a and row["undone_at"]
    assert cl.post(f"/api/suggestions/{a}/undo").json()["result"] == "back in Review"
    assert os.path.exists(f"{NAS}/Rv/Downloads/a.pdf")


def test_bulk_undo():
    c = _setup()
    cl = client()
    sid = {s["to_path"]: s["id"] for s in cl.get("/api/suggestions").json()}
    a, b = sid["Rv/Bills/Duke/a.pdf"], sid["Rv/Bills/Duke/b.pdf"]
    for k in ("Rv/Bills/Duke/a.pdf", "Rv/Bills/Duke/b.pdf"):
        assert cl.post(f"/api/suggestions/{sid[k]}/approve").status_code == 200
    for k in ("Rv/Bills/Duke/c.pdf", "Rv/Taxes/2025/d.pdf", "Rv/Taxes/2025/e.pdf"):
        assert cl.post(f"/api/suggestions/{sid[k]}/reject").status_code == 200
    # filter History by text in either path; % and _ are matched literally
    h = cl.get("/api/suggestions/history?q=taxes").json()
    assert h["total"] == 2 and {r["id"] for r in h["rows"]} == {sid["Rv/Taxes/2025/d.pdf"], sid["Rv/Taxes/2025/e.pdf"]}
    assert cl.get("/api/suggestions/history?q=%25").json()["total"] == 0
    assert cl.get("/api/suggestions/history").json()["total"] == 5

    # undo the picked ones: the approval moves back, the rejection just waits again
    r = cl.post("/api/suggestions/undo", json={"ids": [a, sid["Rv/Bills/Duke/c.pdf"]]}).json()
    assert (r["done"], r["moved_back"], r["skipped"]) == (2, 1, 0)
    assert os.path.exists(f"{NAS}/Rv/Downloads/a.pdf") and os.path.exists(f"{NAS}/Rv/Bills/Duke/b.pdf")
    # everything matching a filter: only the rejected Taxes ones
    r = cl.post("/api/suggestions/undo", json={"filter": {"status": "rejected", "q": "Taxes"}}).json()
    assert (r["done"], r["moved_back"]) == (2, 0)
    assert cl.get("/api/suggestions/history").json()["total"] == 1                  # b is still approved
    # one that can't be undone is skipped, not fatal: a file now sits where b came from
    open(f"{NAS}/Rv/Downloads/b.pdf", "w").write("new")
    r = cl.post("/api/suggestions/undo", json={"filter": {}}).json()
    assert (r["done"], r["skipped"]) == (0, 1) and "already exists" in r["why"][0]["reason"]
    # bad requests
    assert cl.post("/api/suggestions/undo", json={}).status_code == 400
    assert cl.post("/api/suggestions/undo", json={"ids": ["1; drop"]}).status_code == 400
    assert cl.post("/api/suggestions/undo", json={"filter": {"status": "pending"}}).status_code == 400
    assert cl.post("/api/suggestions/undo", json={"ids": list(range(5001))}).status_code == 400


def test_app_libraries_left_alone():
    from onenas import config, scanner, organize
    assert config.in_library("T9/Master Catalog Previews.lrdata/D/DDF3/x_1188")
    assert config.in_library("T9/Master Catalog.lrcat-data/000023.blob")
    assert config.in_library("T9/Master Catalog.lrcat")                         # the catalog file itself
    assert config.in_library("Pics/Photos Library.photoslibrary/originals/A/IMG.HEIC")
    assert config.in_library("code/app/node_modules/x/index.js") and config.in_library("repo/.git/HEAD")
    assert not config.in_library("T9/Master Picture Folder/IMG_1.jpg") and not config.in_library("Bills/lrdata-notes.txt")
    c = _setup()
    # an older version indexed inside a catalog, with suggestions waiting and rejected
    lib = "Rv/Master Catalog Previews.lrdata/0/0D44/0D44-_1028"
    os.makedirs(os.path.dirname(f"{NAS}/{lib}"), exist_ok=True); open(f"{NAS}/{lib}", "w").write("x")
    iid = c.execute("INSERT INTO items (path, name, ext, status) VALUES (%s, '0D44-_1028', NULL, 'done') RETURNING id", (lib,)).fetchone()["id"]
    c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, 'Rv/0D44.jpg', 0.9, 'x')", (iid, lib))
    assert scanner.forget_libraries(c) == 1
    assert c.execute("SELECT count(*) AS n FROM suggestions WHERE from_path=%s", (lib,)).fetchone()["n"] == 0
    # scanning doesn't index it again, and nothing inside one is ever suggested or moved
    scanner.scan(c)
    assert not c.execute("SELECT 1 FROM items WHERE path=%s", (lib,)).fetchone()
    assert organize.propose(c, {"id": 1, "path": "Rv/x.lrcat", "name": "x.lrcat"}, {"confidence": 1, "suggested_folder": "Rv/Bills"}) is None


def test_filters_views_and_rules_from_review():
    c = _setup()
    cl = client()
    os.makedirs(f"{NAS}/Rv/Bills", exist_ok=True)
    os.makedirs(f"{NAS}/Rv/Inbox", exist_ok=True); open(f"{NAS}/Rv/Inbox/pic.jpg", "w").write("x")
    iid = c.execute("INSERT INTO items (path, name, ext, status) VALUES ('Rv/Inbox/pic.jpg', 'pic.jpg', '.jpg', 'done') RETURNING id").fetchone()["id"]
    c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, 'Rv/Inbox/pic.jpg', 'Rv/Photos/pic.jpg', 0.4, 'x')", (iid,))
    g = lambda q: {x["key"]: x["n"] for x in cl.get("/api/suggestions/groups?by=to&" + q).json()["groups"]}
    assert g("kind=image") == {"Rv/Photos": 1} and g("kind=document") == {"Rv/Bills/Duke": 3, "Rv/Taxes/2025": 2}
    assert g("max_conf=0.7") == {"Rv/Bills/Duke": 1, "Rv/Taxes/2025": 1, "Rv/Photos": 1}      # under 70%
    assert g("src=inbox") == {"Rv/Photos": 1} and g("q=a.pdf") == {"Rv/Bills/Duke": 1}
    assert len(cl.get("/api/suggestions?kind=document&max_conf=0.7").json()) == 2
    assert cl.get("/api/suggestions/groups?kind=bogus").status_code == 400
    # a group action only touches what the filters show
    r = cl.post("/api/suggestions/bulk", json={"action": "reject", "group": {"all": True, "kind": "image"}}).json()
    assert len(r["done"]) == 1 and cl.get("/api/suggestions/groups").json()["total"] == 5

    # saved views
    assert cl.get("/api/review/views").json() == []
    v = cl.put("/api/review/views", json=[{"name": "Unsure docs", "kind": "document", "max": 0.7, "evil": "x"}]).json()
    assert v == [{"name": "Unsure docs", "kind": "document", "max": 0.7}] and cl.get("/api/review/views").json() == v
    assert cl.put("/api/review/views", json=[{"name": ""}]).status_code == 400
    assert cl.put("/api/review/views", json=[{"name": "x", "by": "i.path"}]).status_code == 400

    # a correction becomes a rule: matched on the sender the AI found, else the folder it came from
    c.execute("UPDATE items SET correspondent='Duke Energy', text_content='Duke Energy statement' WHERE name IN ('a.pdf', 'c.pdf')")
    sid = {s["from_path"]: s["id"] for s in cl.get("/api/suggestions").json()}
    p = cl.get(f"/api/suggestions/{sid['Rv/Downloads/a.pdf']}/rule?folder=Rv/Bills/Utilities").json()
    assert p["describe"] == "files from Duke Energy" and p["waiting"] == 1                  # c.pdf
    r = cl.post(f"/api/suggestions/{sid['Rv/Downloads/a.pdf']}/rule", json={"folder": "Rv/Bills/Utilities"}).json()
    assert r["name"] == "Duke Energy → Rv/Bills/Utilities" and r["retargeted"] == 2
    s = {x["from_path"]: x for x in cl.get("/api/suggestions").json()}
    assert s["Rv/Downloads/c.pdf"]["to_path"] == "Rv/Bills/Utilities/c.pdf" and s["Rv/Downloads/c.pdf"]["reason"].startswith("Rule: ")
    assert s["Rv/Downloads/b.pdf"]["to_path"] == "Rv/Bills/Duke/b.pdf"                     # not from Duke Energy
    assert cl.get(f"/api/suggestions/{sid['Rv/Downloads/b.pdf']}/rule?folder=Rv/Bills").status_code == 400   # Downloads: too broad
    c.execute("UPDATE suggestions SET from_path='Rv/Scans/Ally/b.pdf' WHERE id=%s", (sid['Rv/Downloads/b.pdf'],))
    assert cl.get(f"/api/suggestions/{sid['Rv/Downloads/b.pdf']}/rule?folder=Rv/Bills").json()["describe"] == "files in Rv/Scans/Ally"
    assert cl.get(f"/api/suggestions/{sid['Rv/Downloads/b.pdf']}/rule?folder=../etc").status_code == 400
    assert cl.get(f"/api/suggestions/{sid['Rv/Downloads/b.pdf']}/rule?folder=Nope/x").status_code == 400
