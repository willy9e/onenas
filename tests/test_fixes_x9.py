"""Fixes to the web app's menu, settings, home, options and add-on pages. The web app has no tests of its own, so
what only a browser runs is pinned here by reading its source (as test_fixes_w2.py does), and whatever it leans on
at the NAS is run for real."""
import os

import pytest

from conftest import ROOT, client, reset_db


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


# ---------------------------------------------------------------- the phone's tab bar, and More
def test_mores_menu_has_every_page_the_tab_bar_leaves_out(cl):
    """On a phone the menu is four tabs and More. More went by a list of its own without Search, Ask, Browse, Scan
    and Review: Scan was nowhere to be found, nor was any of the others once it was taken out of the bar."""
    # the usual four leave Scan out, and a choice of tabs may leave out any of the rest
    assert cl.get("/api/prefs").json()["prefs"]["menu.tabs"] == ["search", "ask", "browse", "review"]
    assert cl.put("/api/prefs", json={"menu.tabs": ["home", "photos", "music", "deadlines"]}).status_code == 200
    web = _src("router.ts")
    assert "CORE_MORE" not in web
    # More is what is left of the account's own menu (navItems: nothing hidden, locked off or not for this account)
    assert "export const more = () => navItems().filter(([r]) => !inBar.includes(r));" in web
    nav = _part(web, "export function renderNav(", "\n}\n")
    assert nav.index("mine.push(r); }") < nav.index("inBar = mine;")           # the bar as it is drawn, with its free places given out
    # one tab is lit: the page's own, or the item it shares, and More only for what is found there
    assert '[route, cur].find(r => mine.includes(r)) ?? (all.has(cur) || route === "import" ? "more" : "")' in nav
    menu = _part(_src("events.ts"), "  moreMenu: () => {", "\n  },")
    assert "more().map(([r, l, ic]) => `<a href=\"${hrefOf(r)}\">" in menu       # Browse opens in its start folder from here too
