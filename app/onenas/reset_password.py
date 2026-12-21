"""Reset the owner's password on the NAS itself, for when it's forgotten and email reset isn't set up.

    docker compose exec web python -m onenas.reset_password

Being able to run this means you already control the NAS, so it asks nothing else. It signs out
every browser and turns off two-step sign-in (you may have lost that phone too); turn it on again
in Settings → Security."""
import getpass
import sys

from . import auth, config, db


def main():
    print("Reset the OneNAS owner's password. At least 12 characters; a few unrelated words make a good one.")
    for _ in range(3):
        pw = getpass.getpass("New password: ")
        if pw != getpass.getpass("Type it again: "):
            print("They don't match. Try again.")
            continue
        try:
            auth.check_strength(pw)
        except auth.PasswordError as e:
            print(e)
            continue
        break
    else:
        sys.exit(1)
    from .setup import _reload, _save
    with db.connect() as c:
        config.refresh(c, max_age=0)
        _save(c, "password_hash", auth.hash_password(pw))
        had_2fa = bool(config.AUTH.get("totp"))
        _save(c, "totp_secret", "")
        _save(c, "totp_recovery", [])
        _reload(c)
        auth.end_all_sessions(c)
        c.execute("INSERT INTO activity (kind, detail) VALUES ('security', %s)",
                  ("Reset the password on the NAS" + ("; two-step sign-in turned off" if had_2fa else ""),))
    print("Done. Every browser was signed out" + (", and two-step sign-in is off: turn it on again in Settings → Security." if had_2fa else "."))


if __name__ == "__main__":
    main()
