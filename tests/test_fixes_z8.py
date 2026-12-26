"""Fixes to the add-ons' own pages, and to what they share with the app's: the names of buttons, search boxes, and what a
button does while another page loads. Only a browser runs the pages, so what they do is pinned here by reading the source
and the built files, as in test_fixes_y14.py. When the fixes were made, each was also tried in a browser on a trial NAS, with
answers that came late or not at all."""
import csv
import glob
import io
import os
import re

from conftest import ROOT, client, reset_db

WEB = os.path.join(ROOT, "app", "web", "src")
ADDONS = os.path.join(ROOT, "addons")
IDS = sorted(x for x in os.listdir(ADDONS) if os.path.isdir(os.path.join(ADDONS, x, "web")))


def _read(*path):
    with open(os.path.join(*path), encoding="utf-8") as f:
        return f.read()


def _page(xid, name):
    return _read(ADDONS, xid, "web", name + ".ts")


def _built(xid):
    """The file a NAS downloads and browsers load."""
    return _read(ADDONS, xid, "web.js")


def _part(src, start, end):
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


def _in_turn(part, *lines):
    at = 0
    for x in lines:
        assert x in part[at:], x
        at = part.index(x, at) + len(x)


# ---------------------------------------------------------------- the names of buttons
def _names(text):
    """What a file's buttons are called: the keys of its `actions` (or, in events.ts, of build())."""
    m = re.search(r"^(?:export const actions(?:: \w+)? = |const build = \(\) => \()\{\n(.*?)^\}", text, re.S | re.M)
    return re.findall(r"^  (\w+)(?=[:,(])", m[1], re.M) if m else []


def test_every_button_has_a_name_of_its_own():
    """The app looks a button's name up among its own first, and then among the add-ons'. Save on the page that fills in PDF
    forms was given the name that Save in Family & pets had, so that one did nothing any more: no person or pet could be
    added or changed, and no message said why."""
    said_by = {}
    for path in sorted(glob.glob(os.path.join(WEB, "*.ts"))):
        for name in _names(_read(path)):
            said_by.setdefault(name, []).append(os.path.basename(path))
    for xid in IDS:
        for path in sorted(glob.glob(os.path.join(ADDONS, xid, "web", "*.ts"))):
            for name in _names(_read(path)):
                said_by.setdefault(name, []).append(f"{xid}/{os.path.basename(path)}")
    assert len(said_by) > 400 and {"closePv", "fmSave", "vhFind", "formSave"} <= set(said_by)
    assert {n: where for n, where in said_by.items() if len(where) > 1} == {}
    # the app's own is the one that was renamed: an add-on that couldn't be brought up to date yet works too
    assert said_by["fmSave"] == ["family/family.ts"] and said_by["formSave"] == ["form.ts"]
    assert 'data-act="fmSave"' in _built("family") and 'data-act="fmSave"' not in _read(WEB, "form.ts")


# ---------------------------------------------------------------- Resumes: an application's own resume
def test_an_applications_form_offers_the_resume_thats_set_on_it():
    """The form offered the resumes on the list. With the one that was sent not among them (marked "not a resume" since, or
    the list not answered just then), the box said None, and the next Save took it off the application without a word."""
    page = _page("resumes", "resumes")
    opts = _part(page, "function docOpts(", "\n}\n")
    _in_turn(opts, "const own = sel && !all.some(([id]) => id === sel) ? `<option value=\"${sel}\" selected>", '<option value="">None</option>${own}${all.map(')
    form = _part(page, "function appForm(", "\n}\n")
    assert "x.resume_id ?? null : cur?.item_id ?? null, x.resume_name)" in form and 'docOpts("covers", x.cover_id ?? null, x.cover_name)' in form
    # a list that didn't come isn't kept as an empty one: it's asked for again the next time, and the form says so
    apps = _part(page, "async function viewApps(", "\n}\n")
    _in_turn(apps, 'const docs = R.d ?? await api<Resumes>("/api/resumes").catch(() => undefined);', "if (!here()) return;", "R.d = docs;")
    assert "people: []" not in page and "R.d ? \"\" : `<div class=\"small muted\">Your resumes couldn't be listed just now." in form
    assert "A file that's in the Trash, or gone" in _built("resumes") and "couldn't be listed just now" in _built("resumes")


def test_none_thats_picked_takes_a_hidden_resume_off_the_application(tmp_path, monkeypatch):
    """For who hides sensitive files, the list leaves out a resume marked as one. A page from before the form offered the one that's
    set sends "none" for it, with each Save, and may have been open since before an update: the NAS keeps the resume then
    (test_fixes_y1.py). The form of today says that it was offered, so that None can be picked for such a one too."""
    reset_db()
    from onenas import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    ad = client(addons=("resumes",))
    resume, cover = _file("CV/Pat resume.pdf", sensitive=True), _file("CV/Pat cover letter.pdf", sensitive=True)
    job = ad.post("/api/job-apps", json={"company": "Acme", "resume_id": resume, "cover_id": cover}).json()["id"]
    assert ad.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert ad.get("/api/resumes").json()["people"] == []
    kept = next(a for a in ad.get("/api/job-apps").json()["apps"] if a["id"] == job)           # what the form offers it by
    assert (kept["resume_name"], kept["cover_name"]) == ("Pat resume.pdf", "Pat cover letter.pdf")

    def save(**what):
        r = ad.put(f"/api/job-apps/{job}", json={"company": "Acme", **what})
        assert r.status_code == 200
        return r.json()["resume_id"], r.json()["cover_id"]
    assert save(status="interview", resume_id=None, cover_id=None) == (resume, cover)          # a page from before
    assert save(status="offer", resume_id=resume, cover_id=cover, offered=True) == (resume, cover)
    assert save(resume_id=resume, cover_id=None, offered=True) == (resume, None)
    assert save(resume_id=None, cover_id=None, offered=True) == (None, None)
    assert "offered: true }" in _part(_page("resumes", "resumes"), "  jaSave: ", "  jaDel: ") and "offered:!0}" in _built("resumes")


def test_a_form_shows_what_is_set_and_its_save_keeps_it():
    """The same with other forms. A job in Upkeep for a house that has another name by now said "Home", a thing that was added
    on the iPhone without a category said "Electronics", and an application whose status was picked in the list had the one from
    before in its form: the next Save made it that, whatever else was changed. Notes of more lines than one ran into each other.
    (Tried in a browser.)"""
    form = _part(_page("household", "upkeep"), "function taskForm(", "\n}\n")
    _in_turn(form, "places = [...(s?.places ?? [])];", "if (t.place && !places.includes(t.place)) places.unshift(t.place);", "${places.length ? ",
             '<option value="">Home</option>${places.map(p => `<option value="${esc(p)}" ${p === t.place ? "selected" : ""}>')
    form = _part(_page("household", "inventory"), "export function invForm(", "\n}\n")
    _in_turn(form, 'own = it.id && !cats.includes(it.category ?? "") ? `<option value="${v("category")}" selected>${v("category") || "(none)"}</option>` : "";',
             '<select id="ivCat">${own}${cats.map(', '<textarea id="ivNotes" rows="2">${v("notes")}</textarea>')
    status = _part(_page("resumes", "resumes"), "  if (el.dataset.jastatus) {", "\n  }\n")
    _in_turn(status, "if (x) x.status = el.value;", '$<HTMLSelectElement>("#jaStatus").value = el.value;', "await api(")
    assert "(none)" in _built("household") and 'id="ivNotes" rows="2"' in _built("household")
    # and the NAS takes what they send back
    reset_db()
    ad = client(addons=("household",))
    job = ad.post("/api/upkeep", json={"name": "Gutters", "place": "12 Oak St"}).json()["id"]
    assert ad.get("/api/upkeep").json()["places"] == []
    assert ad.put(f"/api/upkeep/{job}", json={"name": "Gutters", "every_months": 6, "place": "12 Oak St", "notes": "ladder"}).json()["place"] == "12 Oak St"
    words = "from grandma\ndon't wind it on Sundays"
    clock = ad.post("/api/inventory", json={"name": "Clock", "category": "", "notes": words}).json()["id"]
    kept = ad.put(f"/api/inventory/{clock}", json={"name": "Clock", "category": "", "room": "Hall", "notes": words}).json()
    assert (kept["category"], kept["room"], kept["notes"]) == ("", "Hall", words)


# ---------------------------------------------------------------- Household: receipts that are hidden from an account
def _file(rel, **cols):
    from onenas import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(b"x")
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1], "size": 1, "status": "done", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def test_a_receipt_thats_hidden_from_an_account_is_no_missing_receipt(tmp_path, monkeypatch):
    """A thing in the inventory whose receipt or photo this account isn't shown was marked "no receipt" and counted among
    those without one, and the claim pack went without the file and said nothing of it."""
    reset_db()
    from onenas import config, db
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    ad = client(addons=("household",))
    bill, ring, gone = _file("Papers/tv.pdf"), _file("Papers/ring.jpg", sensitive=True), _file("Papers/gone.pdf")
    for name, files in (("Bike", []), ("Lamp", [gone]), ("Ring", [ring]), ("TV", [bill, ring])):
        assert ad.post("/api/inventory", json={"name": name, "files": files}).status_code == 200
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE id = %s", (gone,))
    told = lambda: {i["name"]: (len(i["file_rows"]), i["hidden_files"]) for i in ad.get("/api/inventory").json()["items"]}
    files = lambda: {r[0]: r[-1] for r in csv.reader(io.StringIO(ad.get("/api/inventory/export.csv").text)) if r and r[0] in ("Bike", "Lamp", "Ring", "TV")}
    assert told() == {"Bike": (0, 0), "Lamp": (0, 0), "Ring": (1, 0), "TV": (2, 0)}
    assert files() == {"Bike": "", "Lamp": "", "Ring": "ring.jpg", "TV": "tv.pdf; ring.jpg"}
    assert ad.get("/api/inventory").json()["missing_receipts"] == 2             # nothing linked, and one that isn't on the NAS any more
    assert ad.put("/api/prefs", json={"photos.sensitive": "hide"}).status_code == 200
    assert told() == {"Bike": (0, 0), "Lamp": (0, 0), "Ring": (0, 1), "TV": (1, 1)}
    assert ad.get("/api/inventory").json()["missing_receipts"] == 2
    left_out = "(1 more not included: hidden from the account that made this list)"
    assert files() == {"Bike": "", "Lamp": "", "Ring": left_out, "TV": f"tv.pdf; {left_out}"}
    # and the page says it beside the thing, above the list where the claim pack is, and in the form
    page = _page("household", "inventory")
    assert ': i.hidden_files ? "" : `<span class="chip due over">no receipt</span>`' in page
    assert page.count("hidden from this account</span>`") == 2 and "with files that are hidden from this account: the claim pack goes without those." in page


# ---------------------------------------------------------------- how many days off a date is
def test_days_are_counted_from_the_start_of_today():
    """In the afternoon, a registration that ends tomorrow was "in 0 days" on the vehicle's page and one that ended
    yesterday "2 days ago", and a job in Upkeep changed its color half a day off: the days were counted from the present hour."""
    day = 'new Date(localDay() + "T00:00:00").getTime()) / 864e5)'
    soon = _part(_page("vehicles", "vehicles"), "const soon = ", "\n};\n")
    assert day in soon and '"yesterday"' in soon and '"today"' in soon and '"tomorrow"' in soon
    assert day in _part(_page("household", "upkeep"), "  const days = ", "\n")
    for xid in IDS:
        for path in glob.glob(os.path.join(ADDONS, xid, "web", "*.ts")):
            # (the one that's left has an hour of its own: when a phone's key to the home network ends)
            assert xid == "remote" or not re.search(r"Date\.now\(\)\) ?/ ?864e5", _read(path)), path


# ---------------------------------------------------------------- what's found, and what's being typed
def test_what_an_addon_finds_doesnt_take_the_place_of_the_form():
    """Find receipts and Add wrote into one place on a vehicle's page, and so it was in Family & pets, in Travel and with
    Find leases, which can take minutes: an answer that came while something was being typed took it away."""
    for xid, file, found, finds, form, types in (
            ("vehicles", "vehicles", "vhfound", ("  vhFind: ", "  vhUse: "), "vhsvcform", ("  vhSvcNew: ", "  vhSvcCancel: ")),
            ("family", "family", "fmsug", ("  fmFind: ", "  fmUse: "), "fmrec", ("  fmRecNew: ", "  fmRecSave: ")),
            ("travel", "travel", "trfound", ("  trFind: ", "  trUse: "), "trbkform", ("  trBkNew: ", "  trBkSave: ")),
            ("rentals", "properties", "unitfound", ("  unitFind: ", "  unitUse: "), "unitform", ("export function unitForm(", "\n}\n"))):
        text = _page(xid, file)
        assert text.count(f'<div id="{found}"></div>') == 1 and text.count(f'<div id="{form}"></div>') == 1, xid
        finds, types = _part(text, *finds), _part(text, *types)
        assert f'$maybe("#{found}")' in finds and form not in finds, xid
        assert f'"#{form}"' in types and found not in types, xid
        assert f'"#{found}"' in _built(xid), xid
    # Adding a receipt that was found draws the vehicle's page again: a form that's open in its log goes along as it is. The one
    # that was saved is gone by then.
    text = _page("vehicles", "vehicles")
    _in_turn(_part(text, "export async function viewVehicle(", "\n}\n"), 'const typing = V.page?.vehicle.id === id ? $maybe("#vhsvcform") : null;', "V.page = p;", "view().innerHTML = ",
             'if (typing?.firstChild) $("#vhsvcform").replaceWith(typing);')
    _in_turn(_part(text, "  vhSvcSave: ", "\n"), 'form = $("#vhsvcform").firstElementChild;', "await api(", "form?.remove();", "if (here()) reload();")
    # The leases that were found stay when the units are drawn again, but not the one that was just added. With the last one the
    # card goes: "Found 1 lease" stayed, with nothing on it and no way to be rid of it
    text = _page("rentals", "properties")
    assert '<div id="unitbox"></div><div id="unitfound"></div>' in text and "unitfound" not in _part(text, "export async function unitsLoad(", "\n}\n")
    _in_turn(_part(text, "  unitSave: ", "  unitDelete: "), "await api(", '$maybe(`#unitfound [data-lease="${el.dataset.lease}"]`)?.remove();',
             'if (!$maybe("#unitfound .it")) $maybe("#unitfound")?.replaceChildren();', "if (here()) unitsLoad();")


def test_a_button_that_waits_can_be_pressed_again_when_no_answer_came():
    """Find receipts, Find their documents, Find its bookings and Look again went grey while they waited, and stayed so when
    the NAS didn't answer. So did Compact in the check-up, and Check now on the AI's page. Add on the Add-ons page came back, but
    went on saying "Adding…" when the add-on couldn't be had."""
    for text, act, ends in ((_page("vehicles", "vehicles"), "vhFind", "  vhUse: "), (_page("family", "family"), "fmFind", "  fmUse: "), (_page("travel", "travel"), "trFind", "  trUse: "),
                            (_page("recipes", "recipes"), "rcScan", "\n} satisfies"), (_page("ai", "ai"), "aiCheck", "  aiRetry: ")):
        part = _part(text, f"  {act}: ", ends)
        _in_turn(part, "el.disabled = true;", "try {", "await api<", "} finally { el.disabled = false;")
        assert part.count("disabled") == 2, act
    compact = _part(_read(WEB, "check.ts"), "  dbCompact: ", "\n  }),")
    _in_turn(compact, "const label = el.textContent; el.disabled = true;", 'try { await api("/api/database/compact"', "catch (e) { el.disabled = false; el.textContent = label; throw e; }")
    add = _part(_read(WEB, "addons-page.ts"), "  xAdd: ", "\n  }),")
    _in_turn(add, "const add = el.innerHTML; el.disabled = true;", "try { S.xs = await api<Addons>(", "catch (e) { el.innerHTML = add; throw e; }", "finally { el.disabled = false; }")


# ---------------------------------------------------------------- a search box, and Back
def test_back_goes_back_with_something_typed_in_a_search_box():
    """A browser reports what's typed in a box as the box is taken off the page. Typed in the Library's, Music's, the Bank's or
    the Recipes' search box, or one of Search's filters, and gone Back without pressing Enter, one landed on that search,
    and had to go Back once more."""
    events = _read(WEB, "events.ts")
    guard = _part(events, 'let typedAt = "";', "}, true);\n\n")
    _in_turn(guard, 'document.addEventListener("input", () => { typedAt = location.hash; }, true);', 'document.addEventListener("change", e => {',
             '(el.type === "search" || el.dataset.act === "fin") && typedAt !== location.hash', "e.stopImmediatePropagation();")
    # heard before anything else hears of it: as the first of the change listeners, and on the way down
    assert events.index(guard) < events.index('  if (act === "muQ")') and events.count('document.addEventListener("change"') == 2
    # every box that leads to another address when it's left is one of those
    boxes = {(os.path.relpath(p, ROOT), n) for p in glob.glob(os.path.join(WEB, "*.ts")) + glob.glob(os.path.join(ADDONS, "*", "web", "*.ts"))
             for n in re.findall(r'<input type="search"[^>`]*?(?:id|data-act)="(\w+)"', _read(p))}
    assert {n for _, n in boxes} >= {"libq", "muQ", "rcQ", "bkFilter", "rvQ", "rvSrc", "rvhQ", "actQ"}
    assert re.search(r'<input type="search" id="rcQ"[^>]* maxlength="100"', _page("recipes", "recipes")) and "rcQ" in _built("recipes")


# ---------------------------------------------------------------- the meal plan
def test_meals_picked_one_after_another_all_show():
    """Each pick drew the whole plan again when the NAS had taken it. With two or three picked quickly, a plan that was asked
    for before the last one came after it, and showed the old meal in its place until the page was opened again.
    A pick on the week before, still on the screen while the next one loads, is saved and holds nothing back: the week that had
    been opened never came. (Tried in a browser.)"""
    text = _page("recipes", "recipes")
    plan = _part(text, "async function viewPlan(", "\n}\n")
    _in_turn(plan, "mine = ++asked;", "await Promise.all([", "if (!here()) return;", "if (mine !== asked) return;", "view().innerHTML = ")
    pick = _part(text, "  mpSet: ", "\n  },\n")
    _in_turn(pick, "here = sameAddress(), at = location.hash, open = here(); if (open) { asked++; saving[at] = (saving[at] ?? 0) + 1; }",
             'await guard(() => api("/api/meal-plan", { method: "PUT"', "if (open && --saving[at]) return;",
             "if (here()) guard(() => viewPlan(")
    assert text.count("viewPlan(") == 3                     # where it's written, where the page opens it, and here


def test_whats_picked_one_after_another_is_kept_and_shows(tmp_path, monkeypatch):
    """The same where a person's record or a trip's booking is put under another kind: the first pick's answer, when it came last,
    showed the second one under its old kind. And a mark on a subscription sent the whole of it, by what the page knew: "To cancel",
    and a new name before the page was drawn again, kept only the name. (Tried in a browser.)"""
    for xid, fn in (("family", "viewPerson"), ("travel", "viewTrip"), ("subscriptions", "viewSubscriptions")):
        _in_turn(_part(_page(xid, xid), f"export async function {fn}(", "\n}\n"), "mine = ++asked, ", " = await api<", "if (!here()) return;", "if (mine !== asked) return;", "view().innerHTML = ")
    page = _page("subscriptions", "subscriptions")
    assert '{ method: "PUT", body: picked });' in page and "await mark(key, { name: n.trim() });" in page and 'await mark(key, { status: v as Sub["status"] });' in page
    # the NAS changes what it's sent, and leaves the rest
    reset_db()
    from datetime import date, timedelta

    from onenas import config, db
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    ad = client(addons=("subscriptions",))
    for i in range(3):
        _file(f"Bills/{i}.pdf", correspondent="Netflix", doc_type="receipt", amount=15, doc_date=date.today() - timedelta(days=30 * i + 2))
    key = ad.get("/api/subscriptions").json()["subscriptions"][0]["key"]

    def mark(**what):
        assert ad.put(f"/api/subscriptions/{key}", json=what).json() == {"ok": True}
        with db.connect() as c:
            m = c.execute("SELECT name, status, trial_ends::text, note FROM subscription_marks WHERE key = %s", (key,)).fetchone()
        return m["name"], m["status"], m["trial_ends"], m["note"]
    assert mark(status="cancel") == ("", "cancel", None, "")
    assert mark(name="Films") == ("Films", "cancel", None, "")
    assert mark(status="keep", trial_ends="2030-01-02", note="shared") == ("Films", "keep", "2030-01-02", "shared")
    assert mark(name="", trial_ends=None) == ("", "keep", None, "shared") and mark() == ("", "keep", None, "shared")
    assert mark(name="Films", status="", trial_ends=None, note="") == ("Films", "", None, "")               # all of it, as a page from before sends it
    assert ad.put(f"/api/subscriptions/{key}", json={"status": "weird"}).status_code == 400
    assert [(x["name"], x["found_as"], x["status"]) for x in ad.get("/api/subscriptions").json()["subscriptions"]] == [("Films", "Netflix", "")]


# ---------------------------------------------------------------- pressed while the next page loads
def test_whats_pressed_while_the_next_page_loads_belongs_to_the_page_before():
    """While a page loads, the one before is still on the screen, and its buttons work. The address in the bar is the next
    one's already: Delete pressed then took that for its own page's, and once the NAS had answered it led away from the page
    that had been opened, to the list of what was deleted."""
    state = _read(WEB, "state.ts")
    _in_turn(state, "const stillBefore = () => before !== null && view().firstElementChild === before.first;", "export const opening = (name: string) => {",
             "before = { address: before && stillBefore() ? before.address : address, first: view().firstElementChild };", "address = location.hash; page = name; opened++;",
             "export const arrived = () => { before = null; };",
             'export const sameAddress = (over?: "over") => { const at = !over && before && stillBefore() ? before.address : location.hash; return () => location.hash === at; };')
    # the page has come once what draws it is done, whether it could be drawn or not, and only when it's still the one that's open
    _in_turn(_part(_read(WEB, "router.ts"), "export async function render(", "\n}\n"), "opening(name);", "await guard(() => fn(params, rest));", "if (!here()) return;", "arrived();")


def test_what_comes_up_over_the_page_comes_also_while_the_next_page_loads():
    """Play, Read or "Add to an album", pressed on the page before, did nothing and said nothing then: by that page's address, it
    had been left. But they lead nowhere, and were asked for last: what comes up over whichever page is open is dropped only when
    another one was opened since it was pressed. (Tried in a browser.)"""
    texts = {os.path.basename(p): _read(p) for p in glob.glob(os.path.join(WEB, "*.ts")) if os.path.basename(p) != "state.ts"}
    over = {name: text.count('sameAddress("over")') for name, text in texts.items() if 'sameAddress("over")' in text}
    assert over == {"albums.ts": 2, "browse.ts": 1, "connections.ts": 1, "library.ts": 2, "music.ts": 1, "player.ts": 1, "reader.ts": 2, "accounts-page.ts": 1}
    # every box that waits for the NAS before it opens is one of those (test_fixes_x9.py), and nothing that leads to another page
    for name, text in texts.items():
        assert not re.search(r'sameAddress\("over"\)[^\n]*\n?[^\n]*if \(here\(\)\) (?:go\(|location\.hash = )', text), name
    assert not any('sameAddress("over")' in _read(p) for p in glob.glob(os.path.join(ADDONS, "*", "web", "*.ts")))


def test_a_deleted_album_goes_from_the_list_thats_open_by_then():
    """Back at the Albums before the NAS had answered Delete, the deleted one was there until the list was opened again. So was
    a playlist, back at Music's."""
    text = _read(WEB, "albums.ts")
    _in_turn(_part(text, "  albumDelete: ", "\n  album"), "const here = sameAddress(); await api(", '{ method: "DELETE" });',
             'if (here()) location.hash = "#/albums"; else $maybe(`a.albumcard[href="#/albums/${el.dataset.id}"]`)?.remove();')
    assert '<a class="albumcard" href="#/albums/${a.id}">' in text
    text = _read(WEB, "music.ts")
    _in_turn(_part(text, "  plDelete: ", "\n  plMove"), 'const { id, name } = need(S.muPl, "The playlist");', "const here = sameAddress(); await api(", '{ method: "DELETE" });',
             'if (here()) location.hash = "#/music?tab=playlists"; else $maybe(`a.mucard[href="#/music?playlist=${id}"]`)?.remove();')
    assert '<a href="#/music?playlist=${p.id}" class="mucard">' in text
