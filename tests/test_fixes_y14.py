"""Fixes to the add-ons' own pages: addons/<id>/web/*.ts, and the web.js built from them, which is the file a NAS
downloads. Only a browser runs them, so what they do is pinned here by reading the source and the built file (as
test_fixes_x7.py does for the Business page). When the fixes were made, the built files were also run for real, with
the clock set and with answers from the NAS that came late."""
import os
import re

from conftest import ROOT

ADDONS = os.path.join(ROOT, "addons")
IDS = sorted(x for x in os.listdir(ADDONS) if os.path.isdir(os.path.join(ADDONS, x, "web")))


def _page(xid, name):
    """An add-on's page as it's written: addons/<id>/web/<name>.ts"""
    with open(os.path.join(ADDONS, xid, "web", name + ".ts"), encoding="utf-8") as f:
        return f.read()


def _pages(xid):
    """All of an add-on's own files: {name: text}"""
    return {n[:-3]: _page(xid, n[:-3]) for n in sorted(os.listdir(os.path.join(ADDONS, xid, "web"))) if n.endswith(".ts")}


def _built(xid):
    """The file browsers load: addons/<id>/web.js"""
    with open(os.path.join(ADDONS, xid, "web.js"), encoding="utf-8") as f:
        return f.read()


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def test_there_are_fourteen_addons_with_pages():
    assert len(IDS) == 14 and all(os.path.isfile(os.path.join(ADDONS, x, "web.js")) for x in IDS)


# ---------------------------------------------------------------- today's date in a date box
def test_an_addons_date_box_is_filled_in_with_the_day_it_is_here():
    """An invoice's, a trip's and "Paid on" in Business, "Done on" in Household, "Applied on" in Resumes and a service
    entry's in Vehicles were filled in with toISOString(): the day it is in London. In the Americas in the evening that is
    tomorrow, in Asia and the Pacific in the morning yesterday, and it was saved like that when nobody noticed. The Meal
    plan in Recipes started its week on a Tuesday or a Sunday then, and in New Zealand its arrows went six days on and eight back."""
    # the app's own way to say today (dom.ts), which add-ons get as "@core/dom": an add-on is only ever added to the
    # OneNAS it was made for (addons.py's load() and _download() refuse another version's), so its page can count on it
    assert "export const localDay = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;" in _src("dom.ts")
    assert "mods: { browse, deadlines, dom," in _src("main.ts")
    with open(os.path.join(ROOT, "app", "onenas", "addons.py"), encoding="utf-8") as f:
        assert f.read().count('.get("version") != __version__') >= 4
    # no page of any add-on makes a day out of the clock in London, as written and as built
    for xid in IDS:
        for name, text in _pages(xid).items():
            assert "toISOString" not in text, f"{xid}/web/{name}.ts"
        assert "toISOString" not in _built(xid), f"{xid}/web.js"
    # the boxes that are filled in with today
    boxes = {
        ("business", "business"): ['id="ivIssued" type="date" value="${pre.issued || localDay()}"', 'prompt("Paid on (YYYY-MM-DD):", localDay())',
                                   'id="tpDay" type="date" value="${localDay()}"'],
        ("household", "upkeep"): ['id="udOn${id}" type="date" value="${localDay()}"'],
        ("resumes", "resumes"): ['id="jaOn" type="date" value="${x.applied_on ?? (x.id ? "" : localDay())}"'],
        ("vehicles", "vehicles"): ['id="svDay" type="date" value="${localDay()}"'],
        # the Monday of this week, and the weeks before and after the one that's shown: days here too, at whatever hour
        ("recipes", "recipes"): ["x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return localDay(x); };",
                                 'const x = new Date(start + "T12:00:00"); x.setDate(x.getDate() + n); return localDay(x); };'],
    }
    for (xid, name), lines in boxes.items():
        text = _page(xid, name)
        assert re.search(r'^import \{[^}]*\blocalDay\b[^}]*\} from "@core/dom";$', text, re.M), f"{xid}/web/{name}.ts"
        for line in lines:
            assert line in text, f"{xid}/web/{name}.ts: {line}"
        # and in the file that's downloaded: the app's localDay is called, once for each of them
        assert len(re.findall(r"\(0,\w+\.localDay\)\(", _built(xid))) == len(lines), f"{xid}/web.js"
