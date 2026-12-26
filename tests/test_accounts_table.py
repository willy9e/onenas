"""Which switch every address needs. Closed unless listed, and what's listed is what's kept to."""
import re

import pytest
from conftest import client, reset_db

RIGHTS = ("add", "organize", "delete", "share", "ask", "addons")
# What a page asks for whose path has a name in it, not a number
NAMED = {"{tab}": "movies", "{name}": "abc", "{part}": "x", "{token}": "abc", "{kind}": "tailscale", "{key}": "abc", "{xid}": "taxes",
         "{asset_id}": "ab-12", "{sub}": "s1", "{batch}": "b1"}


def _routes():
    from onenas import api
    for path, methods in api.app.openapi()["paths"].items():
        for m in methods:
            url = path
            for k, v in NAMED.items():
                url = url.replace(k, v)
            yield m.upper(), path, re.sub(r"\{[^}]*\}", "7", url)


@pytest.fixture(scope="module", autouse=True)
def app():
    from test_accounts_apart import ADDONS
    reset_db()
    client((*ADDONS, "remote", "docedit"))


def _who(on=(), folders=(), role="viewer"):
    return {"id": 1, "name": "Bob", "role": role, "level": role, "rights": frozenset(on), "folders": list(folders)}


def test_every_address_is_listed_once():
    from onenas import rights
    wrong = {f"{m} {p}": len(found) for m, p, url in _routes() if url.startswith("/api/") and len(found := rights.entries(m, url)) != 1}
    assert not wrong
    assert rights.need_for("GET", "/api/some-new-thing") is None


def test_what_isnt_listed_is_the_owners():
    from onenas import accounts
    for role in ("viewer", "editor", "admin"):
        assert not accounts.allowed(_who(RIGHTS, role=role), "GET", "/api/some-new-thing")
    assert accounts.allowed(accounts.OWNER, "GET", "/api/some-new-thing")


@pytest.mark.parametrize("folders", [(), ("Shared",)])
@pytest.mark.parametrize("on", [(), RIGHTS, ("organize", "delete"), *((r,) for r in RIGHTS)], ids=lambda on: "+".join(on) or "none")
def test_allowed_is_what_the_table_says(on, folders):
    from onenas import accounts, rights
    u, n = _who(on, folders), 0
    for m, p, url in _routes():
        need = rights.need_for(m, url)
        if not need:
            continue
        n += 1
        want = need.kind in ("everyone", "file", "right") and set(need.rights) <= set(on) and (need.limited or not folders)
        assert accounts.allowed(u, m, url) == want, (m, p, need)
        if need.kind in ("admin", "owner"):
            assert not accounts.allowed(u, m, url), (m, p)
    assert n > 250


# One of each kind by hand, so that a slip in the table is seen
@pytest.mark.parametrize("method, url, opens", [
    ("POST", "/api/ask", {"ask"}), ("GET", "/api/taxes/2025", {"addons"}), ("POST", "/api/vehicles", {"addons", "organize"}),
    ("POST", "/api/shares", {"share"}), ("POST", "/api/upload-links", {"share"}), ("POST", "/api/duplicates/resolve", {"organize", "delete"}),
    ("POST", "/api/similar/keep", {"organize", "delete"}), ("POST", "/api/suggestions/4/approve", {"organize"}), ("PUT", "/api/people/3", {"organize"}),
    ("POST", "/api/music/playlists", {"organize"}), ("POST", "/api/saved", {"organize"})])
def test_a_switch_opens_what_its_name_says(method, url, opens):
    from onenas import accounts
    assert accounts.allowed(_who(opens), method, url)
    for r in opens:
        assert not accounts.allowed(_who(set(RIGHTS) - {r}), method, url), r


@pytest.mark.parametrize("method, url", [("GET", "/api/settings"), ("PUT", "/api/settings"), ("GET", "/api/accounts"), ("POST", "/api/updates/apply"), ("GET", "/api/activity"),
                                         ("GET", "/api/locked"), ("GET", "/api/security"), ("GET", "/api/bank"), ("GET", "/api/family"), ("GET", "/api/subscriptions"),
                                         ("POST", "/api/scan"), ("POST", "/api/trash/delete"), ("GET", "/api/move"), ("POST", "/api/rules")])
def test_no_switch_opens_what_belongs_to_who_runs_it(method, url):
    from onenas import accounts
    assert not accounts.allowed(_who(RIGHTS, role="editor"), method, url)


def test_an_admin_has_all_but_the_owners_own():
    from onenas import accounts, rights
    boss, shut = _who(RIGHTS, role="admin"), set()
    for m, p, url in _routes():
        need = rights.need_for(m, url)
        if need:
            assert accounts.allowed(boss, m, url) == (need.kind != "owner"), (m, p)
            if need.kind == "owner":
                shut.add(re.sub(r"^/api/([\w-]+).*", r"\1", p))
    assert shut == {"move", "locked", "security", "settings", "config-backup", "reset", "offsite", "setup"}


@pytest.mark.parametrize("method, url", [("POST", "/api/suggestions/4/approve"), ("GET", "/api/duplicates"), ("GET", "/api/taxes/2025"), ("PUT", "/api/people/3"), ("GET", "/api/stats"),
                                         ("GET", "/api/analytics"), ("POST", "/api/music/playlists")])
def test_folders_close_what_works_on_files_from_everywhere(method, url):
    from onenas import accounts
    assert accounts.allowed(_who(RIGHTS), method, url) and not accounts.allowed(_who(RIGHTS, ["Shared"]), method, url)


def test_no_coming_up_from_addons_without_the_switch():
    from onenas import accounts, addons
    for on, some in ((RIGHTS, True), (("ask",), False)):
        tok = accounts.CURRENT.set(_who(on))
        try:
            assert bool(addons.hooks("coming_up")) == some
        finally:
            accounts.CURRENT.reset(tok)
