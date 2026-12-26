"""Sending email: password reset codes, and a notice whenever the password is reset.

Any SMTP account works. Left blank, the user name and password are the email-import account's
(Settings → Connections), and the server is guessed from its IMAP server (imap.gmail.com →
smtp.gmail.com). Gmail, iCloud and Outlook need an app password, not your normal one."""
import base64
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid

from . import config


class SendError(Exception):
    pass


def account():
    host = config.SMTP_HOST
    if not host and config.MAIL_HOST:
        host = {"imap.gmail.com": "smtp.gmail.com", "imap.mail.me.com": "smtp.mail.me.com",
                "outlook.office365.com": "smtp.office365.com", "imap-mail.outlook.com": "smtp-mail.outlook.com",
                "imap.mail.yahoo.com": "smtp.mail.yahoo.com", "imap.fastmail.com": "smtp.fastmail.com"}.get(
                    config.MAIL_HOST.lower(), config.MAIL_HOST.lower().replace("imap.", "smtp.", 1) if config.MAIL_HOST.lower().startswith("imap.") else "")
    user = config.SMTP_USER or config.MAIL_USER
    pw = config.SMTP_PASSWORD or (config.MAIL_PASSWORD if not config.SMTP_USER or config.SMTP_USER == config.MAIL_USER else "")
    pw = pw.replace("\u00a0", " ")                    # the spaces in an app password, as some pages have them
    return host, config.SMTP_PORT or 587, user, pw, config.SMTP_FROM or user


def ready():
    host, _, user, pw, sender = account()
    return bool(host and user and pw and "@" in (sender or ""))


def _login(s, user, pw):
    if (user + pw).isascii():
        s.login(user, pw)
        return
    # smtplib sends plain letters only. A server with PLAIN takes the others too, in UTF-8.
    s.ehlo_or_helo_if_needed()
    if "PLAIN" not in s.esmtp_features.get("auth", "").upper().split():
        raise SendError("The email server doesn't take a user name or password with a letter like ö in it. "
                        "Use an app password, or change yours to plain letters, digits and signs.")
    code, said = s.docmd("AUTH", "PLAIN " + base64.b64encode(f"\0{user}\0{pw}".encode()).decode())
    if code != 235:
        raise smtplib.SMTPAuthenticationError(code, said)


def _connected(then):
    """Sign in to the server and call then(connection), with errors in plain words."""
    host, port, user, pw, _ = account()
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as s:
                _login(s, user, pw)
                then(s)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls(context=ctx)               # never send the password unencrypted
                _login(s, user, pw)
                then(s)
    except smtplib.SMTPAuthenticationError:
        raise SendError("The email server didn't accept the user name or password (Gmail and iCloud need an app password)")
    except (smtplib.SMTPException, OSError, UnicodeError) as e:
        raise SendError(f"Couldn't send email through {host}:{port} ({type(e).__name__})")


def _takes(s, sender, *others):
    """Whether the server takes these addresses: one with a letter like ö in it is news to many of them."""
    odd = next((a for a in (sender, *others) if not a.isascii()), None)
    if odd and not s.has_extn("smtputf8"):
        raise SendError(f"The email server doesn't take an address with a letter like ö in it, like {odd}. Use another one"
                        + (" to send from (Settings → Accounts → Password reset by email → Send as)." if odd == sender else "."))


def sign_in():
    """Check the account works, without sending anything."""
    def then(s):
        _takes(s, account()[4])
        s.noop()
    _connected(then)


def send(to, subject, body):
    host, _, user, pw, sender = account()
    if not (host and user and pw):
        raise SendError("Sending email isn't set up (Settings → Accounts → Password reset by email)")
    msg = EmailMessage()
    msg["From"] = f"OneNAS <{sender}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] if "@" in sender else "onenas.local")
    msg.set_content(body)

    def then(s):
        _takes(s, sender, to)
        s.send_message(msg)
    _connected(then)
