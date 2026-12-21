"""Settings/wizard, login, key details, vision OCR, deadlines, Ask."""
import json, os, shutil, time
from conftest import SOON, reset_db, client


def test_v21_features():
    shutil.rmtree("/tmp/nas2", ignore_errors=True); shutil.rmtree("/tmp/onenas-cache", ignore_errors=True)
    for d in ["Downloads", "Scans", "Photos/2025", "Rentals/Main St"]:
        os.makedirs(f"/tmp/nas2/{d}", exist_ok=True)
    open("/tmp/nas2/Downloads/duke_bill.txt", "w").write("Duke Energy Progress bill account 1234 amount due $1,234.50")
    open("/tmp/nas2/Downloads/scan0001.txt", "w").write("Lease agreement 123 Main St Springfield. Dated 2025-03-01")
    from PIL import Image
    Image.new("RGB", (900, 1200), (250, 250, 250)).save("/tmp/nas2/Scans/receipt.jpg")
    Image.new("RGB", (900, 600), (40, 120, 200)).save("/tmp/nas2/Photos/2025/IMG_2.jpg")

    reset_db()
    from onenas import ai, api, config, db, extract, scanner
    from fastapi.testclient import TestClient
    db.init()
    config.AUTH["hash"] = None; config.SETUP_DONE = False; config.invalidate()
    c = db.connect(); config.refresh(c, max_age=0)
    cl = client()

    # ---- settings + wizard helpers
    cfg = cl.get("/api/config").json()
    assert cfg["setup_done"] is False and cfg["has_password"] is True and cfg["version"]
    st = cl.get("/api/settings").json()
    assert st["values"]["ollama_url"] == "http://127.0.0.1:11434" and st["values"]["immich_api_key"] == {"set": True}
    st = cl.put("/api/settings", json={"about": "I run a small business", "categories": ["Work", "Home", "Receipts", "Other"],
                                       "immich_api_key": "", "exclude_patterns": "@eaDir, #recycle"}).json()
    assert st["values"]["categories"][0] == "Work" and st["values"]["immich_api_key"] == {"set": True}
    assert config.ABOUT == "I run a small business" and config.EXCLUDE == ["@eaDir", "#recycle"]
    assert cl.put("/api/settings", json={"nope": 1}).status_code == 400
    assert cl.put("/api/settings", json={"suggest_min_confidence": "abc"}).status_code == 400
    t = cl.post("/api/setup/test", json={"service": "ollama", "url": "http://127.0.0.1:11434"}).json()
    assert t["ok"] and "gemma4:26b" in t["models"], t
    assert cl.post("/api/setup/test", json={"service": "immich", "url": "http://127.0.0.1:2283"}).json()["ok"]
    bad = cl.post("/api/setup/test", json={"service": "ollama", "url": "http://127.0.0.1:1"}).json()
    assert not bad["ok"] and "Couldn't reach" in bad["message"]
    assert cl.post("/api/setup/test-embed", json={}).json()["ok"]
    cl.post("/api/setup/pull", json={"model": "gemma4:26b"})
    for _ in range(30):
        p = cl.get("/api/setup/pull").json()["gemma4:26b"]
        if p["done"]: break
        time.sleep(0.1)
    assert p["status"] == "ready" and not p["error"], p
    assert isinstance(cl.post("/api/setup/detect").json(), dict)

    # ---- pipeline: key details + vision OCR
    scanner.scan(c); extract.process_batch(c)
    st_rows = {r["name"]: r for r in c.execute("SELECT name, status, category FROM items").fetchall()}
    assert st_rows["IMG_2.jpg"]["status"] == "done" and st_rows["IMG_2.jpg"]["category"] == "Media"   # photo folder
    assert st_rows["receipt.jpg"]["status"] == "extracted"                                          # document photo
    ai.process_batch(c, scanner.list_folders(), limit=50)
    duke = c.execute("SELECT * FROM items WHERE name='duke_bill.txt'").fetchone()
    assert duke["doc_type"] == "bill" and duke["correspondent"] == "Duke Energy" and float(duke["amount"]) == 1234.5
    assert str(duke["doc_date"]) == "2026-03-01" and str(duke["expires"]) == SOON
    lease = c.execute("SELECT * FROM items WHERE name='scan0001.txt'").fetchone()
    assert lease["doc_type"] == "lease" and lease["expires"] is None          # "not a date" rejected
    rec = c.execute("SELECT * FROM items WHERE name='receipt.jpg'").fetchone()
    assert rec["ocr_source"] == "vision" and "Home Depot" in rec["text_content"] and rec["doc_type"] == "receipt", rec

    # manual vision re-read
    assert cl.post(f"/api/items/{rec['id']}/vision").json()["ok"]
    assert cl.post(f"/api/items/{duke['id']}/vision").status_code == 400      # text file
    assert c.execute("SELECT status, vision_requested FROM items WHERE id=%s", (rec["id"],)).fetchone() == {"status": "extracted", "vision_requested": True}
    ai.process_batch(c, scanner.list_folders(), limit=50)
    assert c.execute("SELECT vision_requested, status FROM items WHERE id=%s", (rec["id"],)).fetchone() == {"vision_requested": False, "status": "done"}

    # ---- deadlines, facets, search on details
    dl = cl.get("/api/deadlines").json()
    assert [d["name"] for d in dl] == ["duke_bill.txt"] and dl[0]["days_left"] == 12
    assert cl.get("/api/stats").json()["due_30"] == 1
    fa = cl.get("/api/facets").json()
    assert {"bill", "lease", "receipt"} <= {r["v"] for r in fa["doc_type"]} and any(r["v"] == "Duke Energy" for r in fa["correspondent"])
    assert [r["name"] for r in cl.get("/api/search", params={"doc_type": "bill"}).json()["results"]] == ["duke_bill.txt"]
    assert cl.get("/api/search", params={"correspondent": "Home Depot"}).json()["total"] == 1
    assert any(r["name"] == "receipt.jpg" for r in cl.get("/api/search", params={"q": "home depot", "mode": "keyword"}).json()["results"])

    # ---- edit details; AI keeps them
    assert cl.patch(f"/api/items/{lease['id']}", json={"amount": "abc"}).status_code == 400
    assert cl.patch(f"/api/items/{lease['id']}", json={"expires": "13/40/2027"}).status_code == 400
    e = cl.patch(f"/api/items/{lease['id']}", json={"expires": "2027-02-28", "amount": "1,450", "correspondent": "John Doe"}).json()
    assert e["locked"] and str(e["expires"]) == "2027-02-28" and float(e["amount"]) == 1450
    c.execute("UPDATE items SET status='extracted' WHERE id=%s", (lease["id"],)); ai.process_batch(c, [], limit=50)
    again = c.execute("SELECT expires, correspondent, amount FROM items WHERE id=%s", (lease["id"],)).fetchone()
    assert str(again["expires"]) == "2027-02-28" and again["correspondent"] == "John Doe" and float(again["amount"]) == 1450

    # ---- Ask (streamed)
    r = cl.post("/api/ask", json={"messages": [{"role": "user", "content": "How much was the Duke Energy bill?"}]})
    lines = [json.loads(l) for l in r.text.strip().split("\n")]
    assert "sources" in lines[0] and lines[0]["sources"][0]["title"].startswith("Duke Energy"), lines[0]
    assert "".join(l.get("t", "") for l in lines) == "Your Duke Energy bill was $1,234.50 [1]." and lines[-1] == {"done": True}
    assert cl.post("/api/ask", json={"messages": []}).status_code == 400

    # ---- reprocess
    c.execute("UPDATE items SET doc_type=NULL WHERE id=%s", (duke["id"],))
    assert cl.post("/api/reprocess", json={"scope": "missing_details"}).json()["queued"] == 1
    assert cl.post("/api/reprocess", json={"scope": "bogus"}).status_code == 400

    # ---- password + login (the full rules are in test_auth.py)
    from conftest import TEST_PASSWORD
    assert cl.post("/api/settings/password", json={"current_password": TEST_PASSWORD, "password": "123"}).status_code == 400
    assert cl.post("/api/settings/password", json={"current_password": "nope", "password": "Another-Good-Pass-77"}).status_code == 403
    assert cl.post("/api/settings/password", json={"current_password": TEST_PASSWORD, "password": "Another-Good-Pass-77"}).json()["has_password"]
    assert cl.get("/api/stats").status_code == 200                    # this browser stays signed in
    anon = TestClient(api.app)
    assert anon.get("/api/stats").status_code == 401
    assert anon.get("/", follow_redirects=False).headers["location"] == "/login"
    assert anon.get("/login").status_code == 200 and anon.get("/api/health").status_code == 200
    assert anon.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert anon.post("/api/login", json={"password": "Another-Good-Pass-77"}).status_code == 200
    assert anon.get("/api/stats").status_code == 200
    assert cl.post("/api/settings/password", json={"remove": True}).status_code == 403      # can't remove it any more
    assert cl.post("/api/settings/password", json={"current_password": "Another-Good-Pass-77", "password": TEST_PASSWORD}).status_code == 200
    assert anon.get("/api/stats").status_code == 401                  # changing it signed the other browser out

    # ---- finish wizard
    assert cl.post("/api/setup/complete").json()["ok"] and cl.get("/api/config").json()["setup_done"] is True
    c.close()
