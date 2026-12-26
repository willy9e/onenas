"""Sign-in: the password rules, password hashing, server-side sessions and sign-in limits.

OneNAS always needs a password. On a new install the first page is "Create your password";
nothing else works until one is set. Passwords are only ever hashed (scrypt) and compared:
they never go into SQL, a shell command or a log. Every database call here uses query
parameters, so nothing typed into a form can change a query.
"""
import hashlib
import hmac
import re
import secrets
import threading
import time
from collections.abc import Iterator

from fastapi import HTTPException, Request

from . import config

COOKIE = "onenas_session"
SESSION_DAYS = 30
MIN_LEN = 12
MAX_LEN = 128                     # scrypt cost grows with input; nobody needs more than this
FAIL_LIMIT = 5                    # wrong passwords from one address ...
FAIL_WINDOW = 15 * 60             # ... within this many seconds locks that address out for the rest of it

# scrypt: N=2^15, r=8 (32 MiB per hash). New hashes say their N so it can be raised later.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1
_MAXMEM = 128 * 1024 * 1024

# The most common passwords and patterns, checked after lowercasing and dropping digits and
# symbols at the ends ("Password2024!" -> "password"). Short on purpose: length does the rest.
COMMON = set("""
password passw0rd p@ssword p@ssw0rd letmein welcome welcome1 admin administrator root qwerty
qwertyuiop asdfghjkl zxcvbnm iloveyou monkey dragon football baseball basketball soccer hockey
sunshine princess shadow master superman batman trustno1 starwars whatever freedom secret
changeme default login access hello charlie michael jennifer jessica ashley daniel computer
internet samsung google apple synology qnap unraid truenas ugreen nas nasadmin onenas nashub
""".split())
SEQUENCES = ("abcdefghijklmnopqrstuvwxyz", "0123456789012345678901234567890",
             "qwertyuiopasdfghjklzxcvbnm", "1qaz2wsx3edc4rfv5tgb6yhn7ujm")


class PasswordError(ValueError):
    pass


# ---------------------------------------------------------------- password rules
def check_strength(pw):
    """Raise PasswordError with a plain explanation if `pw` is too weak."""
    if not isinstance(pw, str):
        raise PasswordError("Enter a password")
    if len(pw) < MIN_LEN:
        raise PasswordError(f"Use at least {MIN_LEN} characters")
    if len(pw) > MAX_LEN:
        raise PasswordError(f"Use at most {MAX_LEN} characters")
    if any(ord(ch) < 32 for ch in pw):
        raise PasswordError("Don't use control characters (like tabs or line breaks)")
    low = pw.lower()
    core = re.sub(r"^[\W\d_]+|[\W\d_]+$", "", low)
    if core in COMMON or low in COMMON or any(w in low for w in ("password", "onenas", "nashub", "qwerty")):
        raise PasswordError("That password is too common. Try a few unrelated words together")
    if len(set(pw)) < 6:
        raise PasswordError("Use more different characters")
    for seq in SEQUENCES:
        if low in seq or low in seq[::-1]:
            raise PasswordError("Don't use a run of keys like abcdef or 123456")
    kinds = sum(bool(re.search(p, pw)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if len(pw) < 16 and kinds < 3:
        raise PasswordError("Mix upper and lower case, numbers and symbols, or use 16+ characters "
                            "(a few words make a strong, easy password)")


# ---------------------------------------------------------------- hashing
def hash_password(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=_MAXMEM)
    return f"scrypt${SCRYPT_N}${salt.hex()}${h.hex()}"


def check_password(pw, stored):
    """Constant-time check. Also reads the older 'scrypt$salt$hash' format (N=2^14)."""
    if not isinstance(pw, str) or not stored or len(pw) > 1024:
        return False
    try:
        parts = stored.split("$")
        if len(parts) == 4:
            _, n, salt, h = parts
            n = int(n)
        else:
            _, salt, h = parts
            n = 2 ** 14
        if n not in (2 ** 14, 2 ** 15, 2 ** 16, 2 ** 17):
            return False
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=n, r=8, p=1, maxmem=_MAXMEM)
        return hmac.compare_digest(calc.hex(), h)
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------- sessions
def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(conn, ip=None, agent=None, user_id=None):
    """A fresh random session token (stored only as its hash), with where it signed in from and
    whose it is (None = the owner)."""
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token_hash, expires_at, ip, agent, user_id) VALUES (%s, now() + %s * interval '1 day', %s, %s, %s)",
                 (_digest(token), SESSION_DAYS, ip, agent, user_id))
    conn.execute("DELETE FROM sessions WHERE expires_at < now()")
    return token


def session_user(conn, token):
    """Who a session cookie belongs to ({"id", "name", "role", "folders"}), or None."""
    if not token or len(token) > 200:
        return None
    digest = _digest(token)
    row = conn.execute("SELECT user_id, last_seen < now() - interval '5 minutes' AS stale FROM sessions "
                       "WHERE token_hash = %s AND expires_at > now()", (digest,)).fetchone()
    if not row:
        return None
    if row["stale"]:      # a write at most every 5 minutes per session, not on every request
        conn.execute("UPDATE sessions SET last_seen = now(), expires_at = now() + %s * interval '1 day' "
                     "WHERE token_hash = %s", (SESSION_DAYS, digest))
    from . import accounts, scanner
    if row["user_id"] is None:
        return accounts.OWNER
    u = conn.execute("SELECT id, name, role, folders, ARRAY(SELECT path FROM folder_shares WHERE user_id = users.id) AS shared "
                     "FROM users WHERE id = %s AND NOT disabled", (row["user_id"],)).fetchone()
    return {**u, "shut": sorted(scanner.locked_roads(conn))} if u else None


def valid_session(conn, token):
    return session_user(conn, token) is not None


def end_session(conn, token):
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = %s", (_digest(token),))


def end_all_sessions(conn):
    conn.execute("DELETE FROM sessions")


def set_cookie(response, token, secure=False):
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict",
                        secure=secure, path="/")


def has_password():
    return bool(config.AUTH["hash"])


# ---------------------------------------------------------------- sign-in limits
_fails: dict[str, list[float]] = {}
_trying: dict[str, int] = {}                     # being checked right now
_lock = threading.Lock()


def locked_for(addr):
    """Seconds until `addr` may try again (0 = not locked)."""
    now = time.time()
    with _lock:
        recent = [t for t in _fails.get(addr, []) if now - t < FAIL_WINDOW]
        _fails[addr] = recent
        if len(recent) >= FAIL_LIMIT:
            return int(FAIL_WINDOW - (now - recent[0])) + 1
    return 0


def one_try(request: Request) -> Iterator[None]:
    """For anything that checks a password or a code before a session exists: a try counts from when it starts.
    Sent all at once, they'd otherwise all be checked before the first wrong one had counted."""
    addr = request.client.host if request.client else "?"
    wait = locked_for(addr)
    with _lock:
        if wait or len(_fails.get(addr, [])) + _trying.get(addr, 0) >= FAIL_LIMIT:
            raise HTTPException(429, f"Too many tries. Try again in {max(1, wait // 60)} minute(s).")
        _trying[addr] = _trying.get(addr, 0) + 1
    try:
        yield
    finally:
        with _lock:
            _trying[addr] -= 1
            if not _trying[addr]:
                del _trying[addr]


def failed(addr):
    with _lock:
        _fails.setdefault(addr, []).append(time.time())
        if len(_fails) > 10000:                      # don't grow forever under a flood of addresses
            _fails.clear()


def succeeded(addr):
    with _lock:
        _fails.pop(addr, None)


def reset_limits():
    with _lock:
        _fails.clear()
