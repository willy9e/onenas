"""Small safety limits: query parameter bounds, filing-rule patterns, error messages."""
from conftest import reset_db, client


def test_limits_on_paging_parameters():
    reset_db()
    cl = client()
    assert cl.get("/api/search?offset=-1").status_code == 422
    assert cl.get("/api/search?limit=0").status_code == 422
    assert cl.get("/api/search?limit=5000").status_code == 422
    assert cl.get("/api/moves?limit=100000").status_code == 422
    assert cl.get("/api/duplicates?offset=-5").status_code == 422
    assert cl.get("/api/deadlines?days=-1").status_code == 422
    assert cl.get("/api/folders?depth=99").status_code == 422
    assert cl.get("/api/search?limit=10&offset=0").status_code == 200
    assert cl.get("/api/moves").status_code == 200


def test_rule_patterns_that_could_hang_are_refused():
    reset_db()
    cl = client()
    base = {"name": "x", "field": "text", "match_type": "regex", "target_folder": ""}
    for pat in ("(a+)+$", "(.*)*x", "([a-z]+)*@", "a" * 201):
        r = cl.post("/api/rules", json=dict(base, pattern=pat))
        assert r.status_code == 400, pat
    assert cl.post("/api/rules/test", json=dict(base, pattern="(a+)+$")).status_code == 400
    ok = cl.post("/api/rules", json=dict(base, pattern=r"invoice\s+#?\d+"))
    assert ok.status_code == 200
    assert cl.post(f"/api/rules/{ok.json()['id']}/apply").status_code == 200


def test_app_starts_through_lifespan_and_errors_stay_vague():
    from fastapi.testclient import TestClient
    from onenas import api, config
    with TestClient(api.app) as tc:                # runs the lifespan (creates the schema)
        assert tc.get("/api/health").json()["ok"] is True
    cl = client()
    old = config.IMMICH_URL
    config.IMMICH_URL = "http://10.255.255.1:1"     # nothing there
    try:
        r = cl.get("/api/photos?q=beach").json()
        assert r["error"].startswith("Couldn't search Immich") and "10.255" not in r["error"]
    finally:
        config.IMMICH_URL = old
