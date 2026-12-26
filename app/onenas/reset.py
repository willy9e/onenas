"""Forgot the password? Reset it with a code sent to a recovery email address.

How it stays safe:
  - The address is one you confirmed with a code first, and changing it needs the password.
  - A code is 8 random digits, kept only as a salted hash, works once, for 15 minutes, and is void
    after 5 wrong tries. Wrong codes count toward the same lockout as wrong passwords.
  - Codes go out at most once a minute and 6 times a day, whoever asks.
  - With two-step sign-in on, a reset also needs the authenticator code or a recovery code, so
    someone who gets into the email account still can't get in.
  - A reset signs out every browser, and sends an email and a phone alert saying it happened.
Only the owner's password resets this way; the owner sets other accounts' passwords.

Without email, reset it on the NAS:  docker compose exec web python -m onenas.reset_password"""
import hashlib
import hmac
import json
import re
import secrets
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response

from . import activity, auth, config, db, mailer, twofa

router = APIRouter()
TTL = 15 * 60
MAX_TRIES = 5
GAP = 60
PER_DAY = 6
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")


def _client(request):
    return request.client.host if request.client else "?"


def _hash(salt, code):
    return hashlib.sha256(f"onenas-reset:{salt}:{code}".encode()).hexdigest()


def _new_code():
    code = f"{secrets.randbelow(10 ** 8):08d}"
    salt = secrets.token_hex(8)
    return code, {"salt": salt, "hash": _hash(salt, code), "exp": time.time() + TTL, "tries": 0}


def _check(rec, code):
    code = twofa.digits(code)
    if not rec or rec["exp"] < time.time() or rec["tries"] >= MAX_TRIES or len(code) != 8:
        return False
    return hmac.compare_digest(rec["hash"], _hash(rec["salt"], code))


def _state(conn, key):
    try:
        return json.loads(db.get_state(conn, key) or "null")
    except ValueError:
        return None


def mask(addr):
    if not addr or "@" not in addr:
        return ""
    name, dom = addr.split("@", 1)
    d, _, tld = dom.rpartition(".")
    return f"{name[0]}•••@{d[0]}•••.{tld}"


def recovery_email(conn):
    return db.get_state(conn, "reset_email") or ""


def _need_password(request, pw):
    addr = _client(request)
    if auth.locked_for(addr):
        raise HTTPException(429, "Too many wrong passwords. Try again later.")
    if not auth.check_password(pw, config.AUTH["hash"]):
        auth.failed(addr)
        raise HTTPException(403, "Your password isn't right")


# ---------------------------------------------------------------- setting it up (signed in, owner)
@router.get("/api/reset/setup")
def setup_state():
    with db.connect() as c:
        pending = _state(c, "reset_pending_email")
        email = recovery_email(c)
    host, port, user, _, sender = mailer.account()
    return {"email": email, "pending": pending["email"] if pending and pending["exp"] > time.time() else None,
            "can_send": mailer.ready(), "smtp": {"host": host, "port": port, "user": user, "from": sender},
            "twofa": twofa.enabled()}


@router.post("/api/reset/email")
def set_email(request: Request, body: dict = Body(...)):
    """Send a confirmation code to the address; it becomes the recovery address once confirmed."""
    _need_password(request, body.get("password"))
    addr = str(body.get("email") or "").strip()
    if not EMAIL.match(addr):
        raise HTTPException(400, "That doesn't look like an email address")
    if not mailer.ready():
        # The iPhone app knows this refusal by its first five words
        raise HTTPException(400, "Set up sending email first: OneNAS has no email account to send the code with (Settings → Accounts → Password reset by email)")
    code, rec = _new_code()
    rec["email"] = addr
    try:
        mailer.send(addr, "Confirm your OneNAS recovery email",
                    f"Your confirmation code is {code[:4]} {code[4:]}\n\nType it in OneNAS (Settings → Accounts → Password reset by email) to use this address "
                    "for password resets. It works for 15 minutes.\n\nIf you didn't ask for this, someone signed in to your OneNAS "
                    "is trying to add this address: you can ignore this email.")
    except mailer.SendError as e:
        raise HTTPException(400, str(e))
    with db.connect() as c:
        db.set_state(c, "reset_pending_email", json.dumps(rec))
    return {"sent_to": addr}


@router.post("/api/reset/email/confirm")
def confirm_email(request: Request, body: dict = Body(...)):
    with db.connect() as c:
        rec = _state(c, "reset_pending_email")
        if not rec:
            raise HTTPException(400, "Send a code first")
        if not _check(rec, body.get("code")):
            rec["tries"] += 1
            db.set_state(c, "reset_pending_email", json.dumps(rec))
            auth.failed(_client(request))
            raise HTTPException(400, "That code isn't right, or it ran out. Send a new one.")
        db.set_state(c, "reset_email", rec["email"])
        db.set_state(c, "reset_pending_email", "")
    activity.log("security", f"Set the recovery email to {mask(rec['email'])}", request)
    return {"email": rec["email"]}


@router.post("/api/reset/email/remove")
def remove_email(request: Request, body: dict = Body(...)):
    _need_password(request, body.get("password"))
    with db.connect() as c:
        db.set_state(c, "reset_email", "")
        db.set_state(c, "reset_code", "")
    activity.log("security", "Turned off password reset by email", request)
    return {"ok": True}


# ---------------------------------------------------------------- resetting (signed out)
@router.post("/api/reset/request")
def request_code(request: Request):
    """Email a reset code. Says the same thing whether or not one was sent."""
    generic = {"ok": True, "message": "If password reset by email is turned on, a code is on its way to the recovery address."}
    if auth.locked_for(_client(request)):
        raise HTTPException(429, "Too many tries. Try again later.")
    with db.connect() as c:
        addr = recovery_email(c)
        if not addr or not mailer.ready() or not auth.has_password():
            return generic
        sent = _state(c, "reset_sent") or {"day": "", "n": 0, "last": 0}
        today = time.strftime("%Y-%m-%d")
        if sent["day"] != today:
            sent = {"day": today, "n": 0, "last": 0}
        if time.time() - sent["last"] < GAP:
            raise HTTPException(429, "A code was just sent. Wait a minute, and check your spam folder.")
        if sent["n"] >= PER_DAY:
            raise HTTPException(429, "That's all the reset codes for today. Try tomorrow, or reset it on the NAS.")
        code, rec = _new_code()
        ip, ag = activity.client(request)
        try:
            mailer.send(addr, "Your OneNAS password reset code",
                        f"Your code is {code[:4]} {code[4:]}\n\nIt works once, for 15 minutes.\n\nAsked for from {ag or 'a browser'} "
                        f"at {ip or 'an unknown address'}. If that wasn't you, ignore this email: your password stays the same, "
                        "and without this code nobody can change it.")
        except mailer.SendError as e:
            activity.log("security", f"Couldn't send a password reset code: {e}", request, conn=c, who="")
            return generic
        sent.update(n=sent["n"] + 1, last=time.time())
        db.set_state(c, "reset_sent", json.dumps(sent))
        db.set_state(c, "reset_code", json.dumps(rec))
        activity.log("security", "A password reset code was emailed", request, conn=c, who="")
    return {**generic, "sent_to": mask(addr), "needs_twofa": twofa.enabled()}


@router.post("/api/reset/finish", dependencies=[Depends(auth.one_try)])
def finish(request: Request, response: Response, body: dict = Body(...)):
    from .setup import _reload, _save, _secure
    addr = _client(request)
    if auth.locked_for(addr):
        raise HTTPException(429, "Too many tries. Try again later.")
    pw = body.get("password")
    if body.get("confirm") is not None and body.get("confirm") != pw:
        raise HTTPException(400, "The new passwords don't match")
    try:
        auth.check_strength(pw)
    except auth.PasswordError as e:
        raise HTTPException(400, str(e))
    with db.connect() as c:
        rec = _state(c, "reset_code")
        if not _check(rec, body.get("code")):
            if rec:
                rec["tries"] += 1
                db.set_state(c, "reset_code", json.dumps(rec))
            auth.failed(addr)
            activity.log("signin_failed", "wrong password reset code", request, conn=c, who="")
            raise HTTPException(400, "That code isn't right, or it ran out. Ask for a new one.")
        how = "an emailed code"
        if twofa.enabled():
            second = str(body.get("second") or "").strip()
            if not second:
                return Response(json.dumps({"detail": "Also enter the code from your authenticator app, or a recovery code",
                                            "needs_twofa": True}), status_code=401, media_type="application/json")
            if twofa.check_code(config.AUTH["totp"], second, c):
                how += " and the authenticator app"
            elif twofa.use_recovery(c, second, _save):
                how += " and a recovery code"
            else:
                auth.failed(addr)
                activity.log("signin_failed", "wrong two-step code during a password reset", request, conn=c, who="")
                return Response(json.dumps({"detail": "That authenticator or recovery code isn't right", "needs_twofa": True}),
                                status_code=401, media_type="application/json")
        db.set_state(c, "reset_code", "")                     # used
        _save(c, "password_hash", auth.hash_password(pw))
        _reload(c)
        auth.end_all_sessions(c)
        auth.succeeded(addr)
        ip, ag = activity.client(request)
        token = auth.new_session(c, ip, ag)
        activity.log("security", f"Reset the password with {how}; every other browser was signed out", request, conn=c, who="")
        to = recovery_email(c)
    auth.set_cookie(response, token, _secure(request))
    _tell(to, ip, ag)
    return {"ok": True}


def _tell(to, ip, ag):
    """Say it happened, everywhere OneNAS can: a reset nobody expected is the thing to notice."""
    msg = (f"The OneNAS password was just reset from {ag or 'a browser'} at {ip or 'an unknown address'}, and every other browser "
           "was signed out.\n\nIf that wasn't you, someone can read your email: change that account's password, then reset "
           "OneNAS's password on the NAS (docker compose exec web python -m onenas.reset_password).")
    try:
        if to:
            mailer.send(to, "Your OneNAS password was reset", msg)
    except mailer.SendError:
        pass
    try:
        from . import notify
        if notify.enabled():
            notify.tell("OneNAS password reset", msg[:300], "#/settings/security", "signin", "high")
    except Exception:
        pass
