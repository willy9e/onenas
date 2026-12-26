"""Two-step sign-in: a 6-digit code from an authenticator app (TOTP, RFC 6238), with one-time
recovery codes for when the phone is lost. Turned on and off in Settings → Accounts; both need
the password. Codes are checked in constant time and each one works only once."""
import base64
import hashlib
import hmac
import secrets
import string
import struct
import time
import unicodedata

from . import config, db

STEP, DIGITS, WINDOW = 30, 6, 1          # a code is good for its 30 s and the ones either side
ISSUER = "OneNAS"


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret, counter):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def digits(typed):
    """The digits of a code somebody typed, as 0-9. A keyboard set to Japanese or Chinese writes wide ones (１２３),
    an Arabic, Persian or Hindi one its own, and they mean the code that was given out. The rest (spaces, dashes) goes."""
    return "".join(str(int(ch)) for ch in str(typed or "") if ch.isdecimal())


def step_of(secret, code, last, now=None):
    """Which 30 seconds a code is of, when it's a current one from after `last`, the one used last. Else None."""
    code = digits(code)
    if not secret or len(code) != DIGITS:
        return None
    t = int((now or time.time()) // STEP)
    return next((c for c in range(t - WINDOW, t + WINDOW + 1) if c > last and hmac.compare_digest(code_at(secret, c), code)), None)


def check_code(secret, code, conn=None, now=None):
    """True for a current code of the owner's that hasn't been used yet (it's then marked used)."""
    step = step_of(secret, code, int(db.get_state(conn, "totp_last_step") or 0) if conn is not None else 0, now)
    if step is not None and conn is not None:
        db.set_state(conn, "totp_last_step", str(step))
    return step is not None


def uri(secret, label="OneNAS"):
    from urllib.parse import quote
    return f"otpauth://totp/{quote(ISSUER)}:{quote(label)}?secret={secret}&issuer={quote(ISSUER)}&digits={DIGITS}&period={STEP}"


def qr_svg(text):
    try:
        import io

        import segno
        out = io.BytesIO()
        segno.make(text, error="m").save(out, kind="svg", scale=5, border=2, dark="#18181b", light="#ffffff", xmldecl=False, svgns=True, omitsize=True)
        return out.getvalue().decode()
    except Exception:
        return None


def _hash(code):
    return hashlib.sha256(("onenas-recovery:" + code.replace("-", "").replace(" ", "").lower()).encode()).hexdigest()


def new_recovery_codes(n=10):
    codes = ["-".join(secrets.token_hex(2) for _ in range(3)) for _ in range(n)]     # like 3f9a-0c12-b7e4
    return codes, [_hash(c) for c in codes]


def without(hashes, code):
    """The recovery codes that are left once `code` is used, or None when it's none of them."""
    # What it was typed on doesn't matter here either: a wide ａ is an a, and an Arabic 3 is a 3. The rest goes: a dash can
    # be any of a dozen, and what was copied may have marks in it that nobody sees.
    plain = "".join(digits(ch) or ch for ch in unicodedata.normalize("NFKC", str(code or "")))
    h = _hash("".join(ch for ch in plain if ch in string.hexdigits))
    return next(([*hashes[:i], *hashes[i + 1:]] for i, x in enumerate(hashes) if hmac.compare_digest(x, h)), None)


def use_recovery(conn, code, save):
    """True if `code` is an unused recovery code of the owner's (it's then used up)."""
    left = without(list(config.AUTH.get("recovery") or []), code)
    if left is not None:
        save(conn, "totp_recovery", left)
    return left is not None


def enabled():
    return bool(config.AUTH.get("totp"))
