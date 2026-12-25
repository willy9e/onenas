"""The new look (0.23.18): a color somebody picks is used exactly as it is for what's filled with it (--fill), and what's
written on that is chosen for it (--accent-ink). Words and icons take a shade of it that can be read (--accent)."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_nothing_is_filled_with_the_shade_for_words():
    """A chosen tag among Search's filters still was. With a color of one's own that's another one than --accent-ink is
    for: with yellow, black on dark olive."""
    files = [f for at in ("app/web/src/*.ts", "addons/*/web/*.ts", "app/onenas/static/*.css", "app/onenas/static/*.html") for f in glob.glob(os.path.join(ROOT, at))]
    assert len(files) > 60
    wrong = []
    for f in files:
        with open(f, encoding="utf-8") as h:
            wrong += [f"{os.path.relpath(f, ROOT)}: {m[0]}" for m in re.finditer(r"background(-color)?:\s*var\(--accent\)", h.read())]
    assert wrong == []
    # and how many files have it is written in the same ink as its name, not in gray
    with open(os.path.join(ROOT, "app", "web", "src", "search.ts"), encoding="utf-8") as h:
        assert """${esc(r.v)} <span${has("tag", r.v) ? "" : ' class="muted"'}>${r.n}</span></span>""" in h.read()


def test_reviews_buttons_dont_push_the_page_wider_than_a_phone():
    """The new look's buttons are wider. Side by side in Review's list of groups they were wider than what a phone has
    left beside a folder's name, and the whole page could be pushed sideways, in part off the screen. (Browse's
    buttons had been put right the same way: test_fixes_x14.)"""
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8") as h:
        css = h.read()
    side, under = css.index("\n.rvgroups td .row{gap:6px}\n"), css.index("\n@media (max-width:520px){.rvgroups td .row{flex-wrap:wrap}}")
    assert side < under


def test_every_color_and_size_a_page_asks_for_by_name_is_set():
    """What isn't set anywhere takes the whole line of style with it: the line above "Net" in a property's year asked for
    --text, which has never been there, and so it had no line at all, not even the thin one above the other sums."""
    text = ""
    for at in ("app/web/src/*.ts", "addons/*/web/*.ts", "app/onenas/static/*.css", "app/onenas/static/*.html"):
        for f in sorted(glob.glob(os.path.join(ROOT, at))):
            with open(f, encoding="utf-8") as h:
                text += h.read()
    here = set(re.findall(r"(--[\w-]+)\s*:", text)) | set(re.findall(r"""setProperty\(["'](--[\w-]+)""", text))
    assert {"--fill", "--accent", "--accent-ink", "--ink", "--line"} <= here
    asked = set(re.findall(r"var\((--[\w-]+)\s*\)", text))             # those with something to fall back on are named with a comma
    assert asked - here == set()
