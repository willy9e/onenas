"""A second pair of eyes on the last repairs before 0.27.0: what they had missed, or what 0.27.0 brought that needed the same.
Each test here failed before its repair. The web app has no tests of its own, so what only a browser runs is read from its source."""
import os

from conftest import ROOT
from test_last_look_eyes import _asks, _holds


def test_making_somebody_an_admin_and_turning_off_their_two_step_sign_in_are_asked_first():
    """Accounts asks before somebody gets to see everybody's private folders, and before their password is all it takes to sign in as
    them. Neither question says anything of deleting: as "Ask are you sure?" comes, both were answered yes without being shown."""
    how = {said: way for page, way, said in _asks() if page == "accounts-page.ts"}
    for begins in ("Make … an Admin?", "Turn off their two-step sign-in?"):
        assert [way for said, way in how.items() if said.startswith(begins)] == ["askAnyway"], begins


def test_a_way_in_is_asked_about_before_its_turned_off_also_when_onenas_doesnt_know_that_its_the_one_in_use():
    """Only the way in that the page came by was asked about, going by its address. OneNAS has none for Pangolin when it wasn't given
    (test_remote.py has it connected, step "route", with no address), none for any while it's starting, and one of the two that a
    Cloudflare tunnel can have: away from home, one press on "Turn off" still put OneNAS out of reach, and nobody was asked."""
    [(way, said)] = [(way, said) for page, way, said in _asks() if page == "remote.ts"]
    assert way == "askAnyway" and ": `Turn off ${n}? If you opened this page through it, it stops working as soon as it's off" in said


def test_a_new_version_leaves_room_for_the_search_box_beside_homes_greeting():
    """0.27.0 greets by name, in the middle of the bar. With "Update v0.28.0" beside it, a tablet held upright had 64 px left for the box
    next to "Good afternoon, Willa" and 3 next to "Christopher": it lay over the greeting. A phone has a mark on the round button for it."""
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as f:
        css = f.read()
    mark = ".top.greets .updpill:not(.hidden){position:absolute;"
    for width in (375, 768, 834, 900, 1000):
        assert mark in _holds(css, width), width
    assert mark not in _holds(css, 1280)                                # there's room for its words
