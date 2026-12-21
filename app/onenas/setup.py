"""Settings, setup wizard helpers and the optional login."""
import logging
import threading
import time

import requests
from fastapi import APIRouter, Body, HTTPException, Request, Response
from psycopg.types.json import Jsonb

from . import __version__, auth, config, db, mail, scanner, targets

router = APIRouter()
log = logging.getLogger("onenas.setup")
COOKIE = auth.COOKIE


# ---------------------------------------------------------------- password + sessions
def _client(request: Request):
    return request.client.host if request.client else "unknown"


def _secure(request: Request):
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def is_authed(request: Request):
    """True only with a password set and a valid, unexpired session cookie."""
    if not auth.has_password():
        return False
    token = request.cookies.get(COOKIE, "")
    if not token:
        return False
    with db.connect() as c:
        return auth.valid_session(c, token)


def local_host(host):
    """First-run setup is allowed only at addresses that can only be this NAS: an IP, a LAN or
    VPN name, or ONENAS_URL. This stops a web page you visit from setting the password through a
    DNS trick (DNS rebinding) before you do."""
    import ipaddress
    from urllib.parse import urlsplit
    h = (host or "").strip().lower()
    h = h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h
    if not h:
        return False
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    if config.ONENAS_URL and h == (urlsplit(config.ONENAS_URL).hostname or "").lower():
        return True
    return "." not in h or h.endswith((".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain", ".ts.net"))


@router.get("/api/auth/state")
def auth_state(request: Request):
    return {"needs_password": not auth.has_password(), "signed_in": is_authed(request),
            "min_length": auth.MIN_LEN}


@router.post("/api/setup/password")
def create_password(request: Request, response: Response, body: dict = Body(...)):
    """Step 1 of setup on a new install: create the password. Works only while none is set."""
    pw = body.get("password")
    if body.get("confirm") is not None and body.get("confirm") != pw:
        raise HTTPException(400, "The passwords don't match")
    try:
        auth.check_strength(pw)
    except auth.PasswordError as e:
        raise HTTPException(400, str(e))
    if not local_host(request.headers.get("host")):
        raise HTTPException(403, "Open OneNAS at its IP address (for example http://192.168.1.10:8484) to create the password")
    with db.connect() as c:
        # Only the first one wins, even if two browsers try at the same moment
        made = c.execute("INSERT INTO settings (key, value, updated_at) VALUES ('password_hash', %s, now()) "
                         "ON CONFLICT (key) DO NOTHING", (Jsonb(auth.hash_password(pw)),)).rowcount
        _reload(c)
        if not made:
            raise HTTPException(409, "A password is already set. Sign in instead.")
        auth.end_all_sessions(c)
        token = auth.new_session(c)
    auth.set_cookie(response, token, _secure(request))
    return {"ok": True}


@router.post("/api/login")
def login(request: Request, response: Response, body: dict = Body(...)):
    addr = _client(request)
    wait = auth.locked_for(addr)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {max(1, wait // 60)} minute(s).")
    time.sleep(0.3)   # slow down guessing
    pw = body.get("password")
    if not auth.has_password() or not auth.check_password(pw, config.AUTH["hash"]):
        auth.failed(addr)
        raise HTTPException(401, "Wrong password")
    auth.succeeded(addr)
    with db.connect() as c:
        token = auth.new_session(c)
    auth.set_cookie(response, token, _secure(request))
    return {"ok": True}


@router.post("/api/logout")
def logout(request: Request, response: Response):
    with db.connect() as c:
        auth.end_session(c, request.cookies.get(COOKIE, ""))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


# ---------------------------------------------------------------- settings
def _save(conn, key, value):
    conn.execute("INSERT INTO settings (key, value, updated_at) VALUES (%s, %s, now()) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()",
                 (key, Jsonb(value)))


def _reload(conn):
    config.invalidate()
    config.refresh(conn, max_age=0)


def effective():
    out = {}
    for key, (attr, _, secret) in config.SETTINGS.items():
        v = getattr(config, attr)
        out[key] = {"set": bool(v)} if secret else v
    return out


@router.get("/api/settings")
def get_settings():
    with db.connect() as c:
        _reload(c)
    return {
        "values": effective(), "setup_done": config.SETUP_DONE, "has_password": bool(config.AUTH["hash"]),
        "version": __version__, "data_root": config.DATA_ROOT, "embed_dim": config.EMBED_DIM,
        "doc_types": config.DOC_TYPES, "top_folders": scanner.list_folders(depth=1, limit=200),
    }


@router.put("/api/settings")
def put_settings(body: dict = Body(...)):
    with db.connect() as c:
        for key, value in body.items():
            if key not in config.SETTINGS:
                raise HTTPException(400, f"unknown setting {key}")
            attr, conv, secret = config.SETTINGS[key]
            if secret and value in (None, ""):
                continue                      # blank secret = keep the current one
            if secret and value == "__clear__":
                value = ""
            try:
                conv(value)
            except (TypeError, ValueError):
                raise HTTPException(400, f"bad value for {key}")
            _save(c, key, value)
        _reload(c)
    return get_settings()


@router.post("/api/settings/password")
def change_password(request: Request, response: Response, body: dict = Body(...)):
    """Change the password (needs the current one). Signs out every other browser."""
    addr = _client(request)
    wait = auth.locked_for(addr)
    if wait:
        raise HTTPException(429, f"Too many wrong passwords. Try again in {max(1, wait // 60)} minute(s).")
    if not auth.check_password(body.get("current_password"), config.AUTH["hash"]):
        auth.failed(addr)
        raise HTTPException(403, "Your current password isn't right")
    pw = body.get("password")
    if body.get("confirm") is not None and body.get("confirm") != pw:
        raise HTTPException(400, "The new passwords don't match")
    try:
        auth.check_strength(pw)
    except auth.PasswordError as e:
        raise HTTPException(400, str(e))
    with db.connect() as c:
        _save(c, "password_hash", auth.hash_password(pw))
        _reload(c)
        auth.end_all_sessions(c)
        token = auth.new_session(c)
    auth.set_cookie(response, token, _secure(request))   # stay signed in on this browser
    return {"ok": True, "has_password": True}


@router.post("/api/setup/complete")
def complete():
    with db.connect() as c:
        _save(c, "setup_done", True)
        db.set_state(c, "scan_requested", "1")
        _reload(c)
    return {"ok": True}


# ---------------------------------------------------------------- connection tests
def _get(url, **kw):
    return requests.get(url, timeout=kw.pop("timeout", 6), allow_redirects=False, **kw)


@router.post("/api/setup/test")
def test(body: dict = Body(...)):
    svc = body.get("service")
    url = config._url(body.get("url"))
    try:
        targets.check(body.get("host") if svc == "mail" else url)
    except targets.BadTarget as e:
        return {"ok": False, "message": str(e)}
    try:
        if svc == "ollama":
            r = _get(f"{url}/api/tags"); r.raise_for_status()
            models = sorted(m["name"] for m in r.json().get("models", []))
            return {"ok": True, "models": models, "message": f"Connected: {len(models)} models installed"}
        if svc == "immich":
            # The saved key only goes to the saved address; a new address needs its key typed in.
            key = body.get("token") or (config.IMMICH_API_KEY if targets.same(url, config.IMMICH_URL) else None)
            if not key:
                return {"ok": False, "message": "Enter the API key to test this address"}
            r = requests.post(f"{url}/api/search/metadata", json={"page": 1, "size": 1},
                              headers={"x-api-key": key}, timeout=6, allow_redirects=False)
            if r.status_code in (401, 403):
                return {"ok": False, "message": "Immich answered, but the API key was refused"}
            r.raise_for_status()
            return {"ok": True, "message": "Connected to Immich"}
        if svc == "mail":
            # The saved password only goes to the saved server and account
            saved = (str(body.get("host") or "").strip().lower() == config.MAIL_HOST.strip().lower()
                     and str(body.get("user") or "").strip() == config.MAIL_USER.strip())
            pw = body.get("token") or (config.MAIL_PASSWORD if saved else None)
            if not pw:
                return {"ok": False, "message": "Enter the password to test this server or account"}
            try:
                n = mail.test(body.get("host"), body.get("port") or 993, body.get("user"), pw, body.get("folder"))
            except mail.MailError as e:
                return {"ok": False, "message": str(e)}
            return {"ok": True, "message": f"Connected: {n:,} messages in {body.get('folder') or 'INBOX'}"}
    except requests.RequestException as e:
        return {"ok": False, "message": f"Couldn't reach {url or 'that address'}: {type(e).__name__}"}
    raise HTTPException(400, "unknown service")


@router.post("/api/setup/detect")
def detect():
    """Look for Immich on this NAS."""
    found = {}
    host = "http://host.docker.internal"
    for port in (2283, 2284, 3001):
        try:
            r = requests.get(f"{host}:{port}/api/server/ping", timeout=1.5)
            if r.ok and "pong" in r.text:
                found["immich"] = {"url": f"{host}:{port}", "port": port}
                break
        except requests.RequestException:
            pass
    return found


# ---------------------------------------------------------------- model downloads (Ollama /api/pull)
PULLS = {}


def _pull(url, model):
    st = PULLS[model] = {"status": "starting", "pct": 0, "error": None, "done": False}
    try:
        with requests.post(f"{url}/api/pull", json={"model": model, "stream": True}, stream=True, timeout=3600) as r:
            r.raise_for_status()
            import json as _j
            for line in r.iter_lines():
                if not line:
                    continue
                d = _j.loads(line)
                if d.get("error"):
                    raise RuntimeError(d["error"])
                st["status"] = d.get("status", st["status"])
                if d.get("total"):
                    st["pct"] = int(100 * (d.get("completed") or 0) / d["total"])
        st.update(status="ready", pct=100, done=True)
    except Exception as e:
        st.update(error=str(e), done=True)


@router.post("/api/setup/pull")
def pull(body: dict = Body(...)):
    model = (body.get("model") or "").strip()
    url = config._url(body.get("url") or config.OLLAMA_URL)
    if not model:
        raise HTTPException(400, "model required")
    try:
        targets.check(url)
    except targets.BadTarget as e:
        raise HTTPException(400, str(e))
    if model in PULLS and not PULLS[model]["done"]:
        return PULLS[model]
    threading.Thread(target=_pull, args=(url, model), daemon=True).start()
    time.sleep(0.2)
    return PULLS.get(model, {"status": "starting", "pct": 0})


@router.get("/api/setup/pull")
def pull_status():
    return PULLS


@router.post("/api/setup/test-embed")
def test_embed(body: dict = Body(...)):
    """Embedding models must produce EMBED_DIM numbers to fit the index."""
    url = config._url(body.get("url") or config.OLLAMA_URL)
    model = body.get("model") or config.EMBED_MODEL
    try:
        targets.check(url)
    except targets.BadTarget as e:
        return {"ok": False, "message": str(e)}
    try:
        r = requests.post(f"{url}/api/embed", json={"model": model, "input": "test"}, timeout=60)
        r.raise_for_status()
        dim = len(r.json()["embeddings"][0])
    except Exception as e:
        log.info("embedding test failed: %s", e)
        return {"ok": False, "message": f"Embedding test failed ({type(e).__name__}). Is the model installed on Ollama?"}
    if dim != config.EMBED_DIM:
        return {"ok": False, "message": f"{model} makes {dim}-number vectors; the index needs {config.EMBED_DIM}. "
                                        "Use nomic-embed-text."}
    return {"ok": True, "message": f"{model} works"}
