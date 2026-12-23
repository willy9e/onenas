"""End-to-end test with fake Tika / Ollama / Immich (see conftest.py).

Needs Postgres with pgvector. Locally:  DATABASE_URL=postgresql://... pytest -q tests
"""
import os, shutil
from conftest import PIC, reset_db, client


def test_end_to_end():
    # ---- test tree
    shutil.rmtree("/tmp/nas2", ignore_errors=True); shutil.rmtree("/tmp/onenas-cache", ignore_errors=True)
    for d in ["Rentals/Main St", "Downloads", "Photos/2025", "Taxes", "Bills/Utilities"]:
        os.makedirs(f"/tmp/nas2/{d}", exist_ok=True)
    open("/tmp/nas2/Downloads/scan0001.txt", "w").write("Lease agreement 123 Main St Springfield. Dated 2025-03-01")
    shutil.copy("/tmp/nas2/Downloads/scan0001.txt", "/tmp/nas2/Taxes/copy.txt")
    open("/tmp/nas2/Downloads/duke_bill.txt", "w").write("Duke Energy Progress bill account 1234 amount due")
    from PIL import Image
    Image.new("RGB", (1200, 800), (40, 120, 200)).save("/tmp/nas2/Photos/2025/IMG_1.jpg")
    from reportlab.pdfgen import canvas
    cv = canvas.Canvas("/tmp/nas2/Taxes/form.pdf"); cv.drawString(100, 750, "1099 tax form"); cv.save()


    reset_db()
    from onenas import db, scanner, extract, reading, api
    from fastapi.testclient import TestClient

    db.init(); db.init()
    c = db.connect()
    print("scanned", scanner.scan(c))
    folders = scanner.list_folders()
    extract.process_batch(c)
    cl = client()

    # rule created BEFORE tagging: Duke Energy -> Bills/Utilities
    r = cl.post("/api/rules/test", json={"name": "Duke", "field": "text", "match_type": "contains", "pattern": "duke energy",
                "set_category": "Work", "add_tags": ["utility"], "target_folder": "Bills/Utilities"}).json()
    print("rule test", r["matched"]); assert r["matched"] == 1
    assert cl.post("/api/rules", json={"name": "Duke", "field": "text", "match_type": "contains", "pattern": "duke energy",
                   "set_category": "Work", "add_tags": ["utility"], "target_folder": "Bills/Utilities"}).json()
    bad = cl.post("/api/rules", json={"name": "x", "match_type": "regex", "pattern": "([", "field": "any"})
    assert bad.status_code == 400, bad.text
    print("tagged", reading.process_batch(c, folders, limit=50))
    duke = c.execute("SELECT * FROM items WHERE name='duke_bill.txt'").fetchone()
    print("duke", duke["category"], duke["tags"]); assert duke["category"] == "Work" and "utility" in duke["tags"]
    sug = cl.get("/api/suggestions").json()
    ds = [s for s in sug if s["from_path"].endswith("duke_bill.txt")][0]
    print("duke suggestion", ds["to_path"], ds["reason"]); assert ds["to_path"] == "Bills/Utilities/duke_bill.txt"

    # search + facets + filters
    s = cl.get("/api/search", params={"q": "lease"}).json(); print("search lease", [x["path"] for x in s["results"]], s["total"])
    assert s["results"]
    s = cl.get("/api/search", params={"kind": "image"}).json(); assert all(x["kind"] == "image" for x in s["results"]) and s["results"]
    s = cl.get("/api/search", params={"folder": "Taxes", "sort": "name"}).json(); print("folder Taxes", [x["name"] for x in s["results"]])
    assert all(x["path"].startswith("Taxes/") for x in s["results"])
    s = cl.get("/api/search", params={"date_from": "2000-01-01", "date_to": "2100-01-01", "size_max": "1"}).json(); assert s["total"] >= 1
    fa = cl.get("/api/facets", params={"q": "lease"}).json(); print("facets", {k: len(v) for k, v in fa.items()}, fa["kind"])
    s = cl.get("/api/search", params={"category": "__none__"}).json(); print("uncategorized", s["total"])

    # browse
    b = cl.get("/api/browse").json(); print("root folders", [f["name"] for f in b["folders"]], "files", len(b["files"]))
    b = cl.get("/api/browse", params={"path": "Rentals"}).json(); print("Rentals", b)
    b = cl.get("/api/browse", params={"path": "Downloads"}).json(); assert {f["name"] for f in b["files"]} >= {"duke_bill.txt"}
    assert cl.get("/api/browse", params={"path": "../etc"}).status_code == 400

    # thumbs
    img = c.execute("SELECT id FROM items WHERE name='IMG_1.jpg'").fetchone()["id"]
    t = cl.get(f"/api/thumb/{img}"); print("img thumb", t.status_code, t.headers.get("content-type"), len(t.content)); assert t.status_code == 200
    pdf = c.execute("SELECT id FROM items WHERE ext='.pdf'").fetchone()
    if pdf:
        t = cl.get(f"/api/thumb/{pdf['id']}"); print("pdf thumb", t.status_code, len(t.content))
    txt = c.execute("SELECT id FROM items WHERE name='copy.txt'").fetchone()["id"]
    assert cl.get(f"/api/thumb/{txt}").headers["content-type"] == "image/webp"     # text files get a page preview

    # item detail + edit + lock respected by AI
    d = cl.get(f"/api/items/{txt}").json(); print("detail copies", d["copies"], "has_thumb", d["has_thumb"])
    e = cl.patch(f"/api/items/{txt}", json={"tags": ["Taxes", "2025"], "category": "Taxes & Finance"}).json()
    assert e["locked"] and e["tags"] == ["2025", "taxes"], e["tags"]
    c.execute("UPDATE items SET status='extracted' WHERE id=%s", (txt,)); reading.process_batch(c, folders, limit=50)
    again = c.execute("SELECT category, tags FROM items WHERE id=%s", (txt,)).fetchone(); print("locked after AI", again)
    assert again["category"] == "Taxes & Finance" and again["tags"] == ["2025", "taxes"]
    assert cl.patch(f"/api/items/{txt}", json={"category": "Nope"}).status_code == 400
    assert cl.post("/api/items/bulk", json={"ids": [txt, img], "add_tags": ["review"], "remove_tags": ["2025"]}).json()
    print("bulk", c.execute("SELECT name, tags FROM items WHERE id = ANY(%s)", ([txt, img],)).fetchall())

    # saved searches
    sv = cl.post("/api/saved", json={"name": "Leases", "params": {"q": "lease", "kind": "", "sort": "newest"}}).json()
    assert cl.get("/api/saved").json()[0]["params"] == {"q": "lease", "sort": "newest"}
    cl.delete(f"/api/saved/{sv['id']}"); assert cl.get("/api/saved").json() == []

    # rules apply-now on existing
    r2 = cl.post("/api/rules", json={"name": "Leases", "field": "name", "match_type": "regex", "pattern": "scan\\d+",
                 "add_tags": ["scanned"]}).json()
    ap = cl.post(f"/api/rules/{r2['id']}/apply").json(); print("apply", ap); assert ap["matched"] == 1
    assert "scanned" in c.execute("SELECT tags FROM items WHERE name='scan0001.txt'").fetchone()["tags"]
    ext_rule = cl.post("/api/rules/test", json={"name": "pics", "match_type": "ext", "pattern": "jpg, png"}).json(); assert ext_rule["matched"] == 1

    # duplicates: resolve -> _to_delete, undo
    du = cl.get("/api/duplicates").json(); print("dupes", du["total_groups"], du["total_wasted"]); assert du["total_groups"] == 1
    g = du["groups"][0]; keep, rm = g["files"][0]["id"], g["files"][1]["id"]
    res = cl.post("/api/duplicates/resolve", json={"keep_id": keep, "remove_ids": [rm]}).json(); print("resolve", res)
    assert res["moved"] and os.path.exists("/tmp/nas2/" + res["moved"][0])
    assert cl.post("/api/duplicates/resolve", json={"keep_id": keep, "remove_ids": [img]}).json()["failed"]
    scanner.scan(c); assert not c.execute("SELECT 1 FROM items WHERE path LIKE '_to_delete/%%'").fetchone()
    mv = cl.get("/api/moves").json()[0]; u = cl.post(f"/api/moves/{mv['id']}/undo").json(); print("undo", u)
    assert os.path.exists("/tmp/nas2/" + u["path"])

    # photos
    print("timeline", cl.get("/api/photos/timeline").json())
    assert cl.get(f"/api/immich/thumb/{PIC}", params={"size": "preview"}).status_code == 200
    assert cl.get(f"/api/immich/thumb/{PIC}", params={"size": "huge"}).status_code == 404
    print("config", cl.get("/api/config").json())
    st = cl.get("/api/stats").json(); print("kinds", st["kinds"])
    assert cl.get("/").status_code == 200
    c.close()
