"""Four things seen on the screen: a picture marked as sensitive that stayed sharp where it stood, a switch without its
knob, a shadow with nothing to cast it, and a wrong setting that was refused by a name that's on no page."""
import os
import re

import pytest

from conftest import client, reset_db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as h:
        return h.read()


def _css():
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as h:
        return h.read()


def test_a_picture_marked_as_sensitive_is_covered_where_it_stands():
    """"Mark as sensitive" said "it's blurred now", and the picture stayed sharp on the page behind until that was opened
    again. In an answer of Ask it stayed so for good: a conversation is kept with its photos as they came."""
    pv, ask = _src("preview.ts"), _src("ask.ts")
    marks = pv[pv.index("  markSensitive: el =>"):]
    marks = marks[:marks.index("\n  }),")]
    assert marks.index("/sensitive`, { method: \"POST\"") < marks.index("showMarked(id, on);")            # once the NAS has said yes
    shows = pv[pv.index("function showMarked("):]
    shows = shows[:shows.index("\n}\n")]
    assert shows.index("markInChat(id, on);") < shows.index('if (how === "show") return;')                # kept for when the option is changed
    assert 'a.classList.toggle("sens", on && how === "blur")' in shows and 'if (on && how === "hide") a.remove();' in shows
    keeps = ask[ask.index("export function markInChat("):]
    keeps = keeps[:keeps.index("\n}\n")]
    assert "p.sensitive = on;" in keeps and "keepChat();" in keeps
    # an account that hides such pictures: the browser may still have one from before
    assert """filter(p => !p.sensitive || pref("photos.sensitive") !== "hide")""" in ask and "m.photos.map(nasTile)" not in ask


def test_a_switch_shows_its_knob_with_any_color():
    """The knob is white. On a white of one's own, in the dark look, a switch that's on was a plain white pill."""
    look, css = _src("appearance.ts"), _css()
    assert ".toggle.on{background:var(--track,var(--fill))}" in css
    assert 'd.style.setProperty("--track", use.track);' in look
    assert "contrast(c, [255, 255, 255]) < 1.9" in look
    # the ready-made colors stay exactly as they are
    ready = next(x for x in look.splitlines() if "if (ACCENTS.some(([, h]) => h === pick))" in x)
    assert "{ fill: c, " in ready and "track: c }" in ready


def test_a_panel_thats_closed_casts_no_shadow_on_the_page():
    """A file's details, and Search's filters on a phone, wait just outside the window until they're opened. With the new
    look's wide shadow a band of it lay along the edge of every page."""
    css = _css()
    for panel in (".pv", ".facets"):
        closed = next(m[1] for m in re.finditer(r"%s\{([^}]*)\}" % re.escape(panel), css) if "translateX(" in m[1])
        assert "position:fixed" in closed and "box-shadow:" not in closed, panel
        opened = re.search(r"%s\.open\{([^}]*)\}" % re.escape(panel), css)
        assert opened and "transform:none" in opened[1] and "box-shadow:var(--shadow)" in opened[1], panel


def test_a_wrong_setting_is_refused_by_the_name_on_the_page(cl):
    """"bad value for ntfy_url": that's the setting's inner name, which stands on no page of Settings."""
    r = cl.put("/api/settings", json={"ntfy_url": "my topic", "trash_days": 31})
    assert (r.status_code, r.json()["detail"]) == (400, "bad value for ntfy_url")          # what the page goes by
    assert cl.get("/api/settings").json()["values"]["trash_days"] != 31                    # and nothing of it was saved, as it says
    page = _src("settings.ts")
    saves = page[page.index("export async function saveSettings("):]
    saves = saves[:saves.index("\n}\n")]
    assert "/^bad value for (\\w+)$/" in saves and "bringUp(field)" in saves and "Nothing was saved." in saves
    # both ways to save go by it
    assert _src("security.ts").count("saveSettings(") == 2 and '"/api/settings", {' not in _src("security.ts")
