"""Passkeys: sign in with Face ID, Touch ID, Windows Hello or a security key instead of typing the
password. Browsers only allow them on an https address with a name (for example the one Tailscale
gives OneNAS with `tailscale serve`), so they're offered only there. A passkey belongs to the
address it was made on.

A passkey proves two things at once (the device you have and the face, finger or PIN that unlocks
it), so signing in with one doesn't also ask for the two-step code."""
import base64
import ipaddress
import json
import secrets
import time

from fastapi import APIRouter, Body, HTTPException, Request, Response
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from . import accounts, activity, auth, config, db

router = APIRouter()
TTL = 300


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _host(request):
    """The address the browser used. Behind `tailscale serve` (or another proxy) that's in
    X-Forwarded-Host. A faked header can't hurt: the browser signs the real address, and the check
    against it then fails."""
    h = request.headers.get("x-forwarded-host") if request.headers.get("x-forwarded-proto") else None
    return (h or request.headers.get("host") or "").split(",")[0].strip().lower()


def rp_id(request):
    h = _host(request)
    if h.startswith("["):
        return ""
    return h.rsplit(":", 1)[0] if ":" in h else h


def usable(request):
    """https and a host name (passkeys can't be tied to an IP address)."""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    rid = rp_id(request)
    if proto != "https" or not rid or "." not in rid and rid != "localhost":
        return False
    try:
        ipaddress.ip_address(rid)
        return False
    except ValueError:
        return True


def origin(request):
    return "https://" + _host(request)


def any_for(conn):
    return bool(conn.execute("SELECT 1 FROM passkeys LIMIT 1").fetchone())


def _need(request):
    if not usable(request):
        raise HTTPException(400, "Passkeys need OneNAS on an https address with a name (see Settings → Security)")


def _remember(conn, data):
    handle = secrets.token_urlsafe(18)
    data["exp"] = time.time() + TTL
    conn.execute("INSERT INTO state (key, value) VALUES (%s, %s)", ("pk:" + handle, json.dumps(data)))
    conn.execute("DELETE FROM state WHERE key LIKE 'pk:%%' AND (value::jsonb->>'exp')::float < %s", (time.time(),))
    return handle


def _take(conn, handle, kind):
    if not isinstance(handle, str) or len(handle) > 64:
        raise HTTPException(400, "That passkey request ran out. Try again.")
    row = conn.execute("DELETE FROM state WHERE key = %s RETURNING value", ("pk:" + handle,)).fetchone()
    data = json.loads(row["value"]) if row else None
    if not data or data.get("kind") != kind or data["exp"] < time.time():
        raise HTTPException(400, "That passkey request ran out. Try again.")
    return data


def _user_handle(user):
    return b"owner" if user["id"] is None else f"u{user['id']}".encode()


def _check_password(request, user, pw):
    addr = request.client.host if request.client else "?"
    if auth.locked_for(addr):
        raise HTTPException(429, "Too many wrong passwords. Try again later.")
    if user["id"] is None:
        stored = config.AUTH["hash"]
    else:
        with db.connect() as c:
            stored = (c.execute("SELECT pw_hash FROM users WHERE id = %s", (user["id"],)).fetchone() or {}).get("pw_hash")
    if not auth.check_password(pw, stored):
        auth.failed(addr)
        raise HTTPException(403, "Your password isn't right")


# ---------------------------------------------------------------- your passkeys
@router.get("/api/passkeys")
def mine(request: Request):
    u = accounts.current()
    with db.connect() as c:
        rows = c.execute("SELECT id, name, rp_id, created_at, last_used FROM passkeys WHERE user_id IS NOT DISTINCT FROM %s ORDER BY id",
                         (u["id"],)).fetchall()
    return {"usable": usable(request), "here": rp_id(request), "passkeys": rows}


@router.post("/api/passkeys/register/start")
def register_start(request: Request, body: dict = Body(...)):
    _need(request)
    u = accounts.current()
    _check_password(request, u, body.get("password"))
    with db.connect() as c:
        have = c.execute("SELECT cred_id FROM passkeys WHERE user_id IS NOT DISTINCT FROM %s AND rp_id = %s",
                         (u["id"], rp_id(request))).fetchall()
        opts = generate_registration_options(
            rp_id=rp_id(request), rp_name="OneNAS", user_id=_user_handle(u), user_name=u["name"] or "owner",
            user_display_name=(u["name"] or "OneNAS owner"),
            authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED,
                                                                   user_verification=UserVerificationRequirement.REQUIRED),
            exclude_credentials=[PublicKeyCredentialDescriptor(id=_unb64(r["cred_id"])) for r in have])
        handle = _remember(c, {"kind": "reg", "challenge": _b64(opts.challenge), "user": u["id"], "rp": rp_id(request)})
    return {"handle": handle, "options": json.loads(options_to_json(opts))}


@router.post("/api/passkeys/register/finish")
def register_finish(request: Request, body: dict = Body(...)):
    _need(request)
    u = accounts.current()
    with db.connect() as c:
        d = _take(c, body.get("handle"), "reg")
        if d["user"] != u["id"] or d["rp"] != rp_id(request):
            raise HTTPException(400, "That passkey request ran out. Try again.")
        try:
            v = verify_registration_response(credential=body.get("credential") or {}, expected_challenge=_unb64(d["challenge"]),
                                             expected_rp_id=d["rp"], expected_origin=origin(request), require_user_verification=True)
        except Exception as e:
            raise HTTPException(400, f"The passkey wasn't accepted ({type(e).__name__})")
        name = str(body.get("name") or "").strip()[:60] or activity.agent(request.headers.get("user-agent", ""))
        c.execute("INSERT INTO passkeys (user_id, cred_id, public_key, sign_count, rp_id, name) VALUES (%s, %s, %s, %s, %s, %s)",
                  (u["id"], _b64(v.credential_id), _b64(v.credential_public_key), v.sign_count, d["rp"], name))
    activity.log("security", f"Added a passkey ({name})", request)
    return {"ok": True}


@router.delete("/api/passkeys/{pid}")
def remove(pid: int, request: Request):
    u = accounts.current()
    with db.connect() as c:
        r = c.execute("DELETE FROM passkeys WHERE id = %s AND (user_id IS NOT DISTINCT FROM %s OR %s) RETURNING name",
                      (pid, u["id"], u["role"] == "owner")).fetchone()
    if r:
        activity.log("security", f"Removed a passkey ({r['name']})", request)
    return {"ok": True}


# ---------------------------------------------------------------- signing in with one (no session yet)
@router.post("/api/passkeys/login/start")
def login_start(request: Request):
    _need(request)
    opts = generate_authentication_options(rp_id=rp_id(request), user_verification=UserVerificationRequirement.REQUIRED)
    with db.connect() as c:
        handle = _remember(c, {"kind": "auth", "challenge": _b64(opts.challenge), "rp": rp_id(request)})
    return {"handle": handle, "options": json.loads(options_to_json(opts))}


@router.post("/api/passkeys/login/finish")
def login_finish(request: Request, response: Response, body: dict = Body(...)):
    from .setup import _secure
    _need(request)
    addr = request.client.host if request.client else "?"
    if auth.locked_for(addr):
        raise HTTPException(429, "Too many tries. Try again later.")
    cred = body.get("credential")
    cid = cred.get("id") if isinstance(cred, dict) else None
    with db.connect() as c:
        d = _take(c, body.get("handle"), "auth")
        row = c.execute(f"SELECT p.*, u.name AS uname, u.id IS NOT NULL AND NOT {accounts.live_sql('u')} AS shut FROM passkeys p LEFT JOIN users u ON u.id = p.user_id "
                        "WHERE p.cred_id = %s AND p.rp_id = %s", (str(cid or "")[:400], d["rp"])).fetchone()
        if not row or row["shut"] or (row["user_id"] is None and not auth.has_password()):
            auth.failed(addr)
            activity.log("signin_failed", "unknown passkey", request, conn=c, who="")
            raise HTTPException(401, "OneNAS doesn't know that passkey")
        try:
            v = verify_authentication_response(credential=cred or {}, expected_challenge=_unb64(d["challenge"]), expected_rp_id=d["rp"],
                                               expected_origin=origin(request), credential_public_key=_unb64(row["public_key"]),
                                               credential_current_sign_count=row["sign_count"], require_user_verification=True)
        except Exception as e:
            auth.failed(addr)
            activity.log("signin_failed", "passkey didn't check out", request, conn=c, who=row["uname"] or "")
            raise HTTPException(401, f"The passkey didn't check out ({type(e).__name__})")
        c.execute("UPDATE passkeys SET sign_count = %s, last_used = now() WHERE id = %s", (v.new_sign_count, row["id"]))
        auth.succeeded(addr)
        ip, ag = activity.client(request)
        token = auth.new_session(c, ip, ag, row["user_id"])
        if row["user_id"]:
            c.execute("UPDATE users SET last_login = now() WHERE id = %s", (row["user_id"],))
        activity.log("signin", f"Signed in with a passkey ({row['name']})", request, conn=c, who=row["uname"] or "")
    auth.set_cookie(response, token, _secure(request))
    return {"ok": True}
