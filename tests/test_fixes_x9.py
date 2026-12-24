"""Fixes to the web app's menu, settings, home, options and add-on pages. The web app has no tests of its own, so
what only a browser runs is pinned here by reading its source (as test_fixes_w2.py does), and whatever it leans on
at the NAS is run for real."""
import os

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"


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


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _people(cl):
    """An account of each kind that isn't the owner's: one that looks, one that files, and each of the two kept to a folder."""
    kinds = {"Vera": ("viewer", ""), "Ed": ("editor", ""), "Lim": ("viewer", "Docs"), "Edlim": ("editor", "Docs")}
    for name, (role, folders) in kinds.items():
        assert cl.post("/api/accounts", json={"name": name, "role": role, "folders": folders, "password": OTHER}).status_code == 200
    return {name: _signin(name) for name in kinds}


def _file(rel, body=b"x", **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status = 'done' RETURNING id", vals).fetchone()["id"]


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


# ---------------------------------------------------------------- the add-ons' buttons in a file's details
def test_an_account_kept_to_folders_only_reads_in_the_document_editor(tmp_path, monkeypatch):
    """Such an account can only search, browse and open files. An editor kept to folders was given an editing session
    all the same, and "Open in editor" stood in the details of its files though the page behind it sent it to Browse."""
    reset_db()
    monkeypatch.setenv("STATE_DIR", str(tmp_path))           # the add-on keeps its secret there
    who = _people(client(addons=("docedit",)))
    doc, elsewhere = _file("Docs/plan.docx", b"PK"), _file("Other/plan.docx", b"PK")

    def opened(name):
        o = who[name].get(f"/api/docedit/config/{doc}").json()
        assert o["config"]["document"]["permissions"]["edit"] == o["editable"]
        return o["editable"], o["config"]["editorConfig"]["mode"]
    assert opened("Edlim") == (False, "view")
    assert opened("Lim") == opened("Vera") == (False, "view")
    assert opened("Ed") == (True, "edit")                    # an editor of the whole NAS edits, as before
    assert who["Edlim"].get(f"/api/docedit/config/{elsewhere}").status_code == 404
    assert who["Edlim"].post(f"/api/docedit/convert/{doc}").status_code == 403
    # The web: an add-on's buttons are for whoever can open its pages, which nobody kept to folders can (mayOpen)
    drawer = _part(_src("addons.ts"), "export const addonDrawer = ", ".join(\"\");")
    assert 'role === "owner" || (role !== "limited" && x.roles?.[role]?.length)' in drawer
    assert "${addonDrawer(it, meRole())}" in _src("preview.ts")


# ---------------------------------------------------------------- Settings → Menu and Settings → Pages
def test_a_save_from_the_menu_page_leaves_the_pages_page_alone():
    """A change on Settings → Menu that is still being saved when Pages is opened drew that page again as well:
    without its box for locking sensitive photos, and over whatever was being typed there."""
    form = _src("menu-settings.ts")
    redraw = _part(form, "async function redraw() {", "\n}")
    assert "ws-pages" not in redraw and "menuHTML()" in redraw and "wireDrag();" in redraw
    # everything that draws it again is on the Menu page, so nothing on Pages waits for it
    assert 'el.dataset.pref && el.closest("#ws-menu")' in form
    assert "pages: () => pagesWrapHTML(pagesHTML() + lockSensitiveHTML())" in _src("settings.ts")
