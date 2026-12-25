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


def test_there_are_fifteen_addons_with_pages():
    assert len(IDS) == 15 and all(os.path.isfile(os.path.join(ADDONS, x, "web.js")) for x in IDS)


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
        ("household", "upkeep"): ['id="udOn${id}" type="date" value="${localDay()}"', 'new Date(localDay() + "T00:00:00")'],
        ("resumes", "resumes"): ['id="jaOn" type="date" value="${x.applied_on ?? (x.id ? "" : localDay())}"'],
        ("vehicles", "vehicles"): ['id="svDay" type="date" value="${localDay()}"', 'new Date(localDay() + "T00:00:00")'],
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


# ---------------------------------------------------------------- an answer that comes after another page was opened
def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


def _in_turn(part, *lines):
    """Each of these is there, one after the other."""
    at = 0
    for x in lines:
        assert x in part[at:], x
        at = part.index(x, at) + len(x)


def _views(xid):
    """Every function of an add-on that draws its page, or a part of it, once the NAS has answered: its file and its lines."""
    found = {}
    for name, text in _pages(xid).items():
        for m in re.finditer(r"^(?:export )?async function (view\w+|unitsLoad)\(.*?^}", text, re.S | re.M):
            found[m[1]] = (name, m[0].splitlines())
    return found


def _waits(text):
    """What a button, a choice or a form of an add-on's page asks the NAS: every guard(async () => {…}) that waits for an
    answer, as what it does before the first wait, and what after it."""
    out, starts = [], r"guard\(async \(\) => \{"
    for m in re.finditer(starts, text):
        rest = text[m.end():]
        ends = [x.start() for x in (re.search(starts, rest), re.search(r"^  \w+: ", rest, re.M), re.search(r"^\}", rest, re.M)) if x]
        before, wait, after = rest[:min(ends, default=len(rest))].partition("await ")
        if wait:
            out.append((before, after))
    return out


def test_an_addons_page_left_while_it_loads_isnt_drawn_over_the_next_one():
    """An add-on's page drew when its answer came in, whatever page was open by then. The app drew the open page again
    when that happened as a page was opened (router.ts), but not when an add-on's page drew itself again after a Save: left
    during that, Vehicles, Upkeep or the Bank lay over Home, under Home's address. And what the page kept for its buttons
    (which vehicle, which person) was then another's than the one on the screen."""
    draws = re.compile(r'(?:view\(\)|\$\(["`]#[^)]*\)|\bbox)\.innerHTML =')
    asks = re.compile(r'if \(!here\(\)\) return|if \(!location\.hash\.startsWith\("#/(?:ai|remote)"\)\) return|if \(!box\.isConnected\) return')
    seen, late = [], []
    for xid in IDS:
        for name, (file, lines) in _views(xid).items():
            seen.append(name)
            asked = True
            for line in lines:
                if draws.search(line) and not asks.search(line) and (not asked or "await " in line):
                    late.append(f"{xid}/web/{file}.ts {name}")
                    break
                asked = bool(asks.search(line)) or (asked and "await " not in line)
    assert late == [] and len(seen) >= 20
    # the app's own way to ask (state.ts), which add-ons get as "@core/state": an add-on is only ever added to the OneNAS
    # it was made for, so its page can count on it (test_an_addons_date_box_is_filled_in_with_the_day_it_is_here)
    assert "export const onPage = (...names: string[]) => { const n = opened; return () => n === opened && names.includes(page); };" in _src("state.ts")
    assert "home, items, prefs, preview, router, search, state }" in _src("main.ts")
    # A page asks under the name it's opened by (index.ts): under another one it would never be drawn at all. The AI's
    # page and Remote access's ask by the address itself.
    for xid in IDS:
        opened_by = dict((fn, route) for route, fn in re.findall(r"(\w+): (view\w+)", _part(_page(xid, "index"), "pages: {", "}")))
        assert opened_by, xid
        for name, text in _pages(xid).items():
            mine = {route for fn, route in opened_by.items() if re.search(rf"^export async function {fn}\(", text, re.M)}
            assert set(re.findall(r'onPage\("(\w+)"\)', text)) == (set() if xid in ("ai", "remote") else mine), f"{xid}/web/{name}.ts"
    # What a page keeps for its buttons is kept once it's drawn: the vehicle, the person, the trip or the property they act on
    for xid, fn, kept in (("vehicles", "viewVehicle", "V.page = p;"), ("family", "viewPerson", "F.page = p;"), ("travel", "viewTrip", "T.page = p;"),
                          ("business", "viewBusiness", "B = b;"), ("household", "viewUpkeep", "U.d = s;"), ("household", "viewInventory", "S.inv = d;"),
                          ("binder", "viewBinder", "B.d = d;"), ("subscriptions", "viewSubscriptions", "S = s;"), ("resumes", "viewResumes", "R.d = r; R.pick = [];"),
                          ("resumes", "viewApps", "R.apps = a;"), ("recipes", "viewRecipes", "all = d.recipes;"), ("recipes", "viewRecipe", "all = [r];"),
                          ("recipes", "viewPlan", "all = list.recipes;"), ("rentals", "viewBank", "list = d; props = ps;"), ("rentals", "viewProperty", "R.propId = id;"),
                          ("rentals", "unitsLoad", "R.units = d;")):
        part = "\n".join(_views(xid)[fn][1])
        ask = "if (!box.isConnected) return;" if fn == "unitsLoad" else "if (!here()) return;"
        assert part.rindex("await ") < part.rindex(ask) < part.index(kept) and part.count(kept) == 1, fn
    # The editor's page waits three times: for whether the editor runs, for the file, and for the editor's own program.
    # Left during the last, an editor was started in the page opened since.
    _in_turn("\n".join(_views("docedit")["viewEdit"][1]), 'const here = onPage("edit"),', 'await api<Status>("/api/docedit/status")', "if (!here()) return;", "if (!st.running) {",
             "await api<Opened>(", "if (!here()) return;", "view().innerHTML = ", "await loadScript(o.api);", "if (!here()) return;", "editor = new D.DocEditor(")
    # and so it is in the file a NAS downloads
    for xid in IDS:
        assert sorted(re.findall(r'\bonPage\("(\w+)"\)', "\n".join(_pages(xid).values()))) == sorted(re.findall(r'\(0,[\w$]+\.onPage\)\("(\w+)"\)', _built(xid))), xid


def test_the_open_page_isnt_drawn_again_for_an_addons_page_left_before():
    """Before the add-ons' pages asked whether they're still the open one, the app drew the open page again when one of them
    had come late. It went by whether that page still began with what it was drawn with, and a page that has drawn itself again
    since, as an add-on's does after a Save, doesn't. (In a browser: Travel was left while it loaded, an entry saved on a
    vehicle's page and the next one half typed. The trips came in, and the form was gone, and the words in the search box.)"""
    render = _part(_src("router.ts"), "export async function render() {", "\n}")
    _in_turn(render, "await guard(() => fn(params, rest));", "if (!here()) return;", "addOptsButton(route);")
    assert render.count("render()") == 1 and "firstChild" not in _src("router.ts")


def test_what_an_addons_button_brings_late_isnt_put_over_the_page_opened_since():
    """On an add-on's page (Vehicles, Business, Family & pets, Travel and the others), a Save that the NAS answered after
    another page was opened drew the add-on's page over that one, or led off it: to the list after a Delete, to the new
    vehicle after Add, back to Recipes when Look again was done. (Run on the built files, with answers that came late:
    "Car 3" under Home's address; and Car 4's page under Car 3's address, when both had been looked at.)"""
    assert 'export const sameAddress = (over?: "over") => { const at = !over && before && stillBefore() ? before.address : location.hash; return () => location.hash === at; };' in _src("state.ts")
    brings = re.compile(r"(?<![\w.])(?:go\(|reload\(\)|view[A-Z]\w*\(|unitsLoad\(\))|location\.hash = ")
    found = []
    for xid in IDS:
        if xid in ("ai", "remote"):             # their one page asks by itself, by its address, wherever it's drawn again from
            continue
        for name, text in _pages(xid).items():
            for before, after in _waits(text):
                for m in brings.finditer(after):
                    found.append(xid)
                    asked = after[:m.start()]
                    # noted as the button is pressed, and asked once the NAS has answered, right before the page is drawn
                    # or left. A button in a file's details goes by those instead (Add to inventory).
                    assert asked.endswith("if (here()) ") and "here = sameAddress()" in before or "if (!stillOpen(id)) return;" in asked, (xid, name, asked[-90:])
    assert set(found) >= {"vehicles", "business", "family", "travel", "household", "resumes", "recipes", "binder", "subscriptions", "rentals",
                          "docedit"} and len(found) >= 50
    # The page drawn again is the one in the address. What the page kept may be another vehicle's by then: one's entry was
    # saved, another's page was looked at, the first one's opened again, and the second was drawn under the first one's address.
    assert "const reload = () => viewVehicles({}, parseHash().rest);" in _page("vehicles", "vehicles")
    assert "const reload = () => viewFamily({}, parseHash().rest);" in _page("family", "family")
    assert "const reload = () => viewTrips({}, parseHash().rest);" in _page("travel", "travel")
    assert "const reload = () => { const { year } = parseHash().params; viewBusiness(year ? { year } : {}); };" in _page("business", "business")
    # "Add to inventory" is a button in a receipt's details: it leads on only while those are still open
    _in_turn(_part(_page("household", "inventory"), "  invFrom:", "\n"), "const id = Number(el.dataset.id), pre = await api", "if (!stillOpen(id)) return;", "closePreview(); S.invDraft = pre;", 'go("inventory");')
    assert "export const stillOpen = (id: number) =>" in _src("preview.ts")
    # and so it is in the file a NAS downloads
    for xid in IDS:
        assert len(re.findall(r"\bsameAddress\(\)", "\n".join(_pages(xid).values()))) == len(re.findall(r"\(0,[\w$]+\.sameAddress\)\(\)", _built(xid))), xid
    assert len(re.findall(r"\(0,[\w$]+\.sameAddress\)\(\)", "".join(_built(x) for x in IDS))) >= 50


def test_whats_deleted_goes_from_an_addons_list_thats_open_by_then():
    """After Delete on a vehicle's page nothing happens until the NAS has answered, which takes a while when its disk was
    asleep, so one goes back to the list, and the vehicle is still on it. It stayed there once it was deleted. Before, the
    list was drawn again, and with it went what was being typed into its Add form. Only the card goes now."""
    for xid, file, act, route, card in (("vehicles", "vehicles", "vhDel", "vehicles", "card propcard"), ("family", "family", "fmDel", "family", "card propcard"),
                                        ("travel", "travel", "trDel", "trips", "card propcard"), ("recipes", "recipes", "rcDel", "recipes", "it"),
                                        ("rentals", "properties", "propDel", "properties", "card propcard")):
        text = _page(xid, file)
        sel = {"it": "a.it"}.get(card, ".propgrid ")
        goes = f'$maybe(`{sel}[href="#/{route}/${{el.dataset.id}}"]`)?.remove();'
        _in_turn(_part(text, f"  {act}: ", "}),"), "const here = sameAddress(); await api(", '{ method: "DELETE" });', f'if (here()) go("{route}"); else {goes}')
        # the card it looks for is the one the list draws, and a page that isn't the list has none
        assert text.count(f'<a class="{card}" href="#/{route}/${{') == 1 and (card == "it" or '<div class="propgrid">${' in text), xid
        assert re.search(rf'\)\("{route}"\):\(0,[\w$]+\.\$maybe\)\(`{re.escape(sel)}\[href="#/{route}/\$\{{[\w$]+\.dataset\.id\}}"\]`\)\?\.remove\(\)', _built(xid)), f"{xid}/web.js"


def test_a_form_is_saved_by_its_own_addon():
    """A vehicle's form went by a property's class as well, and Rentals takes every form of that class for one of its own. With
    both added, Save on a vehicle also added a property of that name, or gave the property of that number the vehicle's name
    and took its address and folders away. And whichever was answered first led on: to the property, instead of the vehicle."""
    takes = {}
    for xid in IDS:
        for name, text in _pages(xid).items():
            takes.update({cls: (xid, name) for cls in re.findall(r'\.closest<HTMLFormElement>\("\.(\w+)"\)', text)})
            assert text.count('addEventListener("submit"') == len(re.findall(r"\.closest<HTMLFormElement>\(", text)), (xid, name)
    assert takes == {"vhedit": ("vehicles", "vehicles"), "propedit": ("rentals", "properties")}
    for cls, own in takes.items():
        forms = [(xid, name) for xid in IDS for name, text in _pages(xid).items() for c in re.findall(r'<form class="([^"]*)"', text) if cls in c.split()]
        assert forms == [own], cls
        assert [xid for xid in IDS for c in re.findall(r'<form class="([^"]*)"', _built(xid)) if cls in c.split()] == [own[0]], cls


def test_what_an_addon_finds_late_isnt_listed_on_another_page():
    """Find receipts, Find their documents, Find its bookings and Find leases take a while. With another vehicle's page
    opened meanwhile, the first one's receipts were listed there, and Add to log put them in the log of the vehicle that
    was open. (Run on the built files: Car 3's receipt went to /api/vehicles/4/service.) With any other page open, or the
    form closed, the answer ended in "Cannot set properties of null"."""
    for xid, file, act, then, noted, asks, kept in (
            ("vehicles", "vehicles", "vhFind", "vhUse", "const id = V.page.vehicle.id;", 'const box = V.page.vehicle.id === id ? $maybe("#vhfound") : null; if (!box) return;', "V.found = found;"),
            ("family", "family", "fmFind", "fmUse", "const id = F.page.person.id;", 'const box = F.page.person.id === id ? $maybe("#fmsug") : null; if (!box) return;', "F.sug = sug;"),
            ("travel", "travel", "trFind", "trUse", "const id = T.page.trip.id;", 'const box = T.page.trip.id === id ? $maybe("#trfound") : null; if (!box) return;', "T.found = found;"),
            ("rentals", "properties", "unitFind", "unitUse", "const pid = R.propId;", 'const box = R.propId === pid ? $maybe("#unitfound") : null; if (!box) return;', "R.unitSug = r.suggestions;")):
        part = _part(_page(xid, file), f"  {act}: ", f"  {then}: ")
        # which one is asked about is noted first; what was found is kept, and listed, only on that one's page
        _in_turn(part, noted, "await api<", asks, kept, "box.innerHTML = ")
        assert part.count("innerHTML") == 1 and part.count(kept) == 1, act
    # What is written into a place on the page goes into the place it was asked from, if that is still there
    for xid, file, act, then, place in (("binder", "binder", "bdFindGo", "bdPick", 'box = $("#bdHits")'), ("household", "inventory", "ivFindGo", "ivLink", 'box = $("#ivHits")'),
                                        ("household", "upkeep", "upHist", "upLogDel", "box = $(`#uplog${id}`)"), ("resumes", "resumes", "rsCompare", "rsClose", 'out = $("#rsout")'),
                                        ("resumes", "resumes", "rsCheck", "rsMenu", 'res = $("#rsres")'), ("rentals", "bank", "bkMore", "bkFind", 'rows = $("#bkrows")')):
        part, name = _part(_page(xid, file), f"  {act}: ", f"  {then}: "), place.split(" = ")[0]
        _in_turn(part, place, "await api<", f"if (!{name}.isConnected) return;", f"{name}.")
        assert "$(" not in part.partition(".isConnected) return;")[2], act          # nothing is looked up on the page that's open by then
    # the AI's Test of another computer, the way that page asks elsewhere
    _in_turn(_part(_page("ai", "ai"), "  aiTest: ", "  aiPull: "), "await api<", 'const msg = $maybe("#aiMsg"); if (!msg) return;', "msg.innerHTML = ")
    # and a new invoice filled in from a document, which Business asks for once its page is drawn
    assert ("const invoiceFrom = (id: number) => guard(async () => { const here = sameAddress(), pre = await api<Parameters<typeof invForm>[0]>(`/api/business/invoices/from/${id}`); "
            "if (here()) invForm(pre); });") in _page("business", "business")
