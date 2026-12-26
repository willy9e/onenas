"""Settings, Security: how one signs in is in one place, on one's card in Accounts."""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _src(name):
    with open(os.path.join(ROOT, "app/web/src", name), encoding="utf-8") as f:
        return f.read()


def test_the_menu_has_security_as_a_heading_and_connections_under_system():
    s = _src("settings.ts")
    menu = s[s.index("export const SET_GROUPS"):s.index("const OLD_GROUPS")]
    under: dict[str, list[str]] = {}
    for label, heading in re.findall(r'\["\w+", "([^"]+)", \[[^\]]*\], "([^"]+)"\]', menu):
        under.setdefault(heading, []).append(label)
    assert list(under) == ["You", "Files", "Security", "System"]
    assert under["Security"] == ["Accounts", "Sharing", "Activity"] and under["System"] == ["Connections", "Backups", "Updates"]


def test_each_way_to_sign_in_is_set_in_one_place_and_old_addresses_lead_there():
    s, card = _src("settings.ts"), _src("accounts-page.ts")
    menu, old = s[s.index("export const SET_GROUPS"):s.index("const OLD_GROUPS")], s[s.index("const OLD_GROUPS"):].split("\n")[0]
    for part in ("password", "twofa", "passkeys"):
        assert f'"{part}"' not in menu and f'{part}: "accounts"' in old
    assert '["security", "Activity", ["sessions", "activity"]' in menu           # where alerts sent before lead
    for act in ("mePw", "me2fa", "me2faCodes", "me2faOff", "meKeys", "meSignins"):
        assert f'data-act="{act}"' in card and f"  {act}: " in card
    assert 'href="#/settings/reset"' in card and '"accounts", "reset", "homes"' in menu
    assert not re.search(r"\b(pwChange|tfStart|tfOff|tfRecovery)\b", s + _src("security.ts"))


def test_what_only_the_owner_may_open_stays_the_owners():
    s = _src("settings.ts")
    assert 'const OWNER_PARTS = ["reset", "sessions", "offsite", "move"];' in s
    assert 'if (parts.includes("sessions")) loads.push(api<SecurityState>("/api/security")' in s


def test_searching_settings_finds_what_is_on_the_card_by_name():
    s = _src("settings-search.ts")
    card = s[s.index("const CARD"):s.index("let index")]
    for label in ("Change your password", "Two-step sign-in", "Passkeys", "Where you're signed in"):
        assert f'["{label}", ' in card
    assert "2fa" in card and "face id" in card and "out: Hit[] = CARD.map(" in s
