"""The rules the web page keeps while it moves to Svelte (docs/superpowers/plans/2027-01-01-svelte.md). Each rule says how much it
looked at, so that none goes on passing because what it reads has moved elsewhere."""
import glob
import os
import re
from collections import Counter

import pytest
from conftest import ROOT
from web_render import node, render

SWIFT = os.path.join(ROOT, "ios", "Nasby", "Parts", "WebPage.swift")


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def _web():
    """{path from the top of the repository: text} of the page's and the add-ons' source, old and new"""
    paths = [p for top in ("app/web/src", "addons/*/web") for kind in ("ts", "svelte") for p in glob.glob(f"{top}/**/*.{kind}", root_dir=ROOT, recursive=True)]
    return {p: _read(p) for p in sorted(paths)}


def _folder(path):
    return re.match(r"app/web/src|addons/[^/]+/web", path)[0]


WEB = _web()


def test_these_rules_see_the_whole_page():
    """What the rules below read: the page and every add-on that has one. A page that moves to Svelte stays in the count."""
    here = Counter(_folder(p) for p in WEB)
    assert here["app/web/src"] >= 80 and len(here) == 17 and len(WEB) >= 130, here


# ---------------------------------------------------------------- drawn without a browser (web_render.py)
def test_a_component_is_drawn_from_made_up_data():
    html = render("tests/fixtures/Rendered.svelte", {"title": "Bills <b>2026</b>", "files": [{"name": "a&b.pdf", "size": 2_000_000}, {"name": "c.txt", "size": 100}]})
    assert "<h2>Bills &lt;b>2026&lt;/b></h2>" in html                          # what it's given is text, never markup
    assert '<button aria-expanded="true">2 files, 1.9 MB</button>' in html     # worked out by the page's own module (dom.ts)
    assert '<li class="it big">a&amp;b.pdf</li><li class="it">c.txt</li>' in html
    assert "Nothing here" not in html and "<!--" not in html
    assert "Nothing here" in render("tests/fixtures/Rendered.svelte", {"title": "Bills"})


def test_a_component_that_cant_be_drawn_fails_its_test(tmp_path):
    (tmp_path / "Broken.svelte").write_text("<p>{#if}</p>")
    with pytest.raises(AssertionError, match="wasn't drawn"):
        render(str(tmp_path / "Broken.svelte"))
    (tmp_path / "Asks.svelte").write_text('<script lang="ts">const a = await fetch("/api/trash");</script><p>{a.status}</p>')
    with pytest.raises(AssertionError, match="wasn't drawn"):
        render(str(tmp_path / "Asks.svelte"))


def test_without_node_its_a_failure_where_tests_count(monkeypatch):
    import web_render
    monkeypatch.setattr(web_render, "_found", lambda: ([], {}, "no Node"))
    for name in ("CI", "NASBY_TESTS"):
        monkeypatch.delenv("CI", raising=False)
        monkeypatch.delenv("NASBY_TESTS", raising=False)
        with pytest.raises(pytest.skip.Exception):
            node()
        monkeypatch.setenv(name, "1")
        with pytest.raises(pytest.fail.Exception):
            node()


# ---------------------------------------------------------------- what a component may hold
# Everywhere else Svelte writes text as text. These four take markup, each from one place that's known (the plan, "Text into markup")
RAW = {f"app/web/src/ui/{n}.svelte" for n in ("Icon", "Marked", "ServerSvg", "OldHtml")}


def _faults(path, text):
    """What's in a component that may not be"""
    out = []
    if re.search(r"<style\b", text):
        out.append("a <style>: its rules go in static/app.css")
    if re.search(r"\{\s*@html\b", text) and path not in RAW:
        out.append("{@html}: only " + ", ".join(sorted(os.path.basename(p) for p in RAW)) + " may")
    return out


def test_a_component_has_no_style_of_its_own_and_no_raw_markup():
    assert {p: f for p, text in WEB.items() if p.endswith(".svelte") and (f := _faults(p, text))} == {}
    # there were none when this was written, so that it can tell is shown on made-up ones
    assert _faults("app/web/src/pages/A.svelte", "<p>x</p>\n<style>\np { color: red }</style>") and _faults("addons/a/web/A.svelte", "<p>{@html name}</p>")
    assert _faults("app/web/src/ui/Icon.svelte", "<svg>{@html path}</svg>") == [] and _faults("app/web/src/pages/A.svelte", _read("tests/fixtures/Rendered.svelte")) == []


# ---------------------------------------------------------------- markup put together by hand: only ever less of it
KINDS = {
    "markup": r"\b(?:innerHTML|outerHTML|insertAdjacentHTML)\b",
    "inline handler": r"""(?<![\w.-])on[a-z]+=\\?["']""",
    "javascript:": r"javascript:",
    "bindPopup": r"\bbindPopup\(",
    "divIcon": r"\bdivIcon\(\{\s*html\b",
}
# How many lines there are of each, in each folder, at the last stage of the move
LINES = {
    "addons/ai/web": {"markup": 11},
    "addons/assistants/web": {"markup": 4, "inline handler": 1, "javascript:": 2},
    "addons/binder/web": {"markup": 7, "javascript:": 4},
    "addons/business/web": {"markup": 6, "javascript:": 3},
    "addons/docedit/web": {"markup": 2, "inline handler": 1},
    "addons/family/web": {"markup": 9, "javascript:": 2},
    "addons/household/web": {"markup": 12, "javascript:": 4},
    "addons/recipes/web": {"markup": 5},
    "addons/remote/web": {"markup": 1},
    "addons/rentals/web": {"markup": 13, "javascript:": 6},
    "addons/resumes/web": {"markup": 10, "javascript:": 1},
    "addons/shipping/web": {"markup": 3, "javascript:": 1},
    "addons/subscriptions/web": {"markup": 2, "javascript:": 1},
    "addons/taxes/web": {"markup": 1, "javascript:": 1},
    "addons/travel/web": {"markup": 8, "javascript:": 2},
    "addons/vehicles/web": {"markup": 9, "javascript:": 3},
    "app/web/src": {"markup": 295, "inline handler": 17, "javascript:": 60, "bindPopup": 3, "divIcon": 3},
}


def _lines():
    have = {}
    for path, text in WEB.items():
        for kind, sign in KINDS.items():
            if n := sum(1 for line in text.splitlines() if re.search(sign, line)):
                mine = have.setdefault(_folder(path), {})
                mine[kind] = mine.get(kind, 0) + n
    return have


def test_markup_written_by_hand_only_gets_less():
    have = _lines()
    now = {(f, k): have.get(f, {}).get(k, 0) for f in {*have, *LINES} for k in KINDS}
    was = {(f, k): LINES.get(f, {}).get(k, 0) for f, k in now}
    # Less of it passes: each stage of the move writes the lower numbers in. More of it on a page that has moved is built in its
    # component; on a page that hasn't moved yet, raise its number here, so that whoever reads the change sees it
    assert {at: f"{n}, and {was[at]} before" for at, n in now.items() if n > was[at]} == {}, \
        "more markup written by hand than before (the page is moving to Svelte): build it in a component or as elements, or raise the number in LINES"


# ---------------------------------------------------------------- every button does something
# A name that markup gives a button itself, or through one of the small functions that write one
NAMED = [r"""data-act=\{?\\?["']?(\w+)""", r"""data-act="\$\{[^}"]*\?\s*"(\w+)"\s*:\s*"(\w+)"\}""", r'\bpageRow\("(\w+)"', r'\bbutton\([^"]{0,40}"(imm\w+)"', r'\bpick\([^,]+, "(ac\w+)"']
# And where the name comes from a variable: what fills it is read above, or in the test
BY_VARIABLE = {"app/web/src/accounts-page.ts": 2, "app/web/src/check.ts": 1, "app/web/src/dom.ts": 1, "app/web/src/filemenu.ts": 1, "app/web/src/immich-import.ts": 1}
NAMES = 500        # a little under today's 530; it goes down as pages move


def _handled(text):
    """What a file does when a button is pressed or a box changes: the keys of its `actions` (in events.ts, of build()) and of an add-on's
    `change`, and the names that its own listeners look for."""
    out = set(re.findall(r"""\bact === "(\w+)\"""", text)) | set(re.findall(r"^  (?:change|actions): \{ (\w+): ", text, re.M))      # (in register() itself)
    for what in re.finditer(r"^(?:export const (?:actions|change)\b[^\n]*? = |const build = \(\) => \()\{(?:\n(.*?)^\}| ([^\n]*)\};?$)", text, re.S | re.M):
        out |= set(re.findall(r"^  (?:async )?(\w+)(?=[:,(])", what[1], re.M) if what[1] else re.findall(r"^(\w+):", what[2]))
    return out


def _named():
    out = {}
    for path, text in WEB.items():
        for sign in NAMED:
            for m in re.finditer(sign, text):
                for name in filter(None, m.groups()):
                    out.setdefault(name, set()).add(path)
    menu = re.search(r"const acts: Partial<Record<MenuAct, string>> = \{ (share: \"\w+\".*?) \};", WEB["app/web/src/filemenu.ts"])
    for name in re.findall(r': "(\w+)"', menu[1]):                              # a folder's menu
        out.setdefault(name, set()).add("app/web/src/filemenu.ts")
    for name in re.findall(r'"act:(\w+)"', _read("app/nasby/selfcheck.py")):    # the System check's, by the server
        out.setdefault(name, set()).add("app/nasby/selfcheck.py")
    return out


def test_every_button_has_something_that_it_does():
    """A page's old button is pressed by name: where nothing goes by that name any more, it does nothing and says nothing."""
    names, does = _named(), set().union(*map(_handled, WEB.values()))
    assert len(names) >= NAMES and len(does) >= NAMES, (len(names), len(does))
    assert {"trEmpty", "fmKind", "cuPick", "fsTrashFolder", "immCopy", "dbCompact", "acAll", "albumNewSmart"} <= set(names), "a way of naming one isn't seen any more"
    assert {n: sorted(at) for n, at in names.items() if n not in does} == {}
    filled = Counter(p for p, text in WEB.items() for _ in re.finditer(r'(?<!\[)data-act=(?:"\$|\{)(?!\{[^}"]*\?)', text))
    assert filled == BY_VARIABLE, "a name that comes from a variable: see that NAMED finds what fills it"


# ---------------------------------------------------------------- what the apps on people's phones go by
def _apps():
    """What the apps' web view names of the page, out of the Swift that puts it there: {what: the ways one looks for it}"""
    swift = _read(SWIFT)
    styles = re.search(r'var styles: String \{\s*"""\n(.*?)"""', swift, re.S)[1]
    picked = [rule.split("{")[0] for rule in styles.splitlines()] + re.findall(r"querySelector\('([^']+)'\)", swift)
    named = {m[0] for s in picked for m in re.finditer(r"[#.][a-z][\w-]*|\[[^\]]+\]", s)} | {f"#{i}" for i in re.findall(r"getElementById\('([^']+)'\)", swift)}
    kept = set(re.findall(r'Storage\.setItem\("([^"]+)"', swift))
    # the colors: the web's own names, which the app gives its values
    colors = {f"--{n}" for n in re.findall(r'\("([a-z]+)", all\.', swift)} | set(re.findall(r'setProperty\("(--[a-z-]+)"', swift)) | set(re.findall(r"var\((--[a-z]+)\)", styles))
    return named, kept, colors


def test_what_the_apps_name_is_still_there():
    """The iPhone, iPad and Mac apps show the add-ons' pages and some settings in a web view, and hide the page's menu and bars in it by
    these names. An app that's on a phone already can't be changed. tests/browser/ looks for them on the page as it's drawn."""
    named, kept, colors = _apps()
    assert len(named) >= 30 and len(kept) == 4 and len(colors) >= 9, (named, kept, colors)
    assert {"#view", "#youbox", ".acrow", '[data-act="mePw"]', '[data-act="meKeys"]', '[onclick="history.back()"]', ".toolbar", ".toast"} <= named
    css, source = _read("app/nasby/static/app.css"), "\n".join(WEB.values())
    markup = _read("app/nasby/static/index.html") + source

    def there(name):
        if name[0] == "[":                                       # an attribute, as it's written on the element
            return name[1:-1] in markup + css
        word = re.escape(name[1:])
        if name[0] == "#":
            return re.search(rf"""\bid=\\?["']{word}["'\\]|\.id = "{word}\"""", markup)
        # a class: on an element, and not in app.css alone, where a rule can outlive what it was for
        return re.search(rf"""\bclass(?:Name)?\s?=\s?\\?["'`{{][^"'`>]*(?<![\w-]){word}(?![\w-])|classList\.\w+\("{word}"|class:{word}\b|["'`\s]{word}["'`\s]""", markup)
    assert sorted(n for n in named if not there(n)) == []
    assert sorted(c for c in colors if not re.search(rf"{c}\s*:", css)) == []
    early = source + _read("app/web/src/dom.ts")
    assert sorted(k for k in kept if k not in early and not re.search(rf"""\bls\("{k.removeprefix("nasby.")}\"""", early)) == []
