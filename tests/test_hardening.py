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


def test_saved_keys_only_go_to_their_saved_servers(monkeypatch):
    """The Test buttons can reach any machine on the network, but a saved key or password is only
    sent to the address it was saved for, and cloud metadata addresses are refused."""
    reset_db()
    from onenas import config
    cl = client()
    for k, v in {"IMMICH_URL": "http://127.0.0.1:2283", "IMMICH_API_KEY": "saved-key", "MAIL_HOST": "imap.saved",
                 "MAIL_USER": "me", "MAIL_PASSWORD": "saved-pw"}.items():
        monkeypatch.setattr(config, k, v)
    t = lambda **b: cl.post("/api/setup/test", json=b).json()
    assert t(service="immich", url="http://127.0.0.1:2283")["ok"]                       # saved address
    other = t(service="immich", url="http://localhost:2283")
    assert not other["ok"] and "API key" in other["message"]                              # no saved key
    assert t(service="immich", url="http://localhost:2283", token="typed-key")["ok"]       # typed key is fine
    for bad in ("http://169.254.169.254", "http://metadata.google.internal", "file:///etc/passwd",
                "http://user:pw@127.0.0.1:2283"):
        assert not t(service="immich", url=bad, token="k")["ok"], bad
    m = t(service="mail", host="imap.attacker.example", port=993, user="me")
    assert not m["ok"] and "password" in m["message"]
    assert cl.post("/api/ai/test-embed", json={"url": "http://169.254.169.254"}).json()["ok"] is False
    assert cl.post("/api/ai/pull", json={"model": "x", "url": "http://169.254.169.254"}).status_code == 400


def test_example_database_password_is_refused(monkeypatch):
    import pytest
    from onenas import config, db
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://onenas:change-me@db:5432/onenas")
    with pytest.raises(SystemExit, match="example value"):
        db.check_password()
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://onenas:9f8e7d6c5b4a@db:5432/onenas")
    db.check_password()
