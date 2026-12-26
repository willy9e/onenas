"""Home's greeting ("Good evening" and the date) stands in the bar at the top, in the middle, as it does in the iPhone app."""
import os
import re

WEB = os.path.join(os.path.dirname(__file__), "..", "app")


def _read(path):
    with open(os.path.join(WEB, path), encoding="utf-8") as f:
        return f.read()


def test_the_greeting_is_in_the_top_bar_and_only_on_home():
    page, router, home = _read("onenas/static/index.html"), _read("web/src/router.ts"), _read("web/src/home.ts")
    # between the search box and the buttons
    bar = page[page.index('<div class="top">'):page.index('<div class="mergetabs')]
    assert bar.index('id="qform"') < bar.index('id="hello"') < bar.index('class="top-actions"')
    hello = router[router.index("function renderHello("):]
    hello = hello[:hello.index("\n}\n")]
    assert 'route === "home" && pref("home.greeting")' in hello       # and nowhere for somebody who hid it (Options, Greeting)
    assert "Good morning" in hello and "Good evening" in hello and "Good" not in re.sub(r"“Good morning”", "", home)
    assert "renderHello(route);" in router[router.index("export function renderNav("):router.index("function renderHello(")]
    # the squid beside it on a phone is a second drawing: the first one's colors can't be had while the side menu isn't shown
    assert 'class="logo"' in page and re.search(r"replace\(/\\barm\(\?=", hello)


def test_the_greeting_is_in_the_middle_at_every_width():
    css = _read("onenas/static/app.css")
    assert ".top.greets{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(max-content,1fr)" in css      # the same room on both sides
    phone = css[css.index("/* phone */"):css.index("@media (min-width:821px){.tabbar")]
    # no room for a search box there: it's a round button until it's tapped or something is typed in it
    assert ".top.greets .q:has(input:placeholder-shown):not(:focus-within){width:36px" in phone
    assert ".top.greets:has(.q:focus-within,.q input:not(:placeholder-shown)) .hello{display:none}" in phone


def test_homes_options_are_at_its_foot_and_open_above_their_button():
    home, prefs = _read("web/src/home.ts"), _read("web/src/prefs.ts")
    foot = home[home.index('<div class="hfoot">'):]
    assert 'class="sm ghost optbtn" data-act="pageOpts" data-route="home"' in foot and "Customize Home" in foot
    opens = prefs[prefs.index("pageOpts: el =>"):prefs.index("pageOptsClose: ()")]
    assert "r.top - pop.offsetHeight - 6" in opens and "innerWidth - pop.offsetWidth - 8" in opens
