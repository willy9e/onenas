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
