"""Late fixes to the web app: an album that can't be read, Settings' sections, Drives & folders, the menu's options.
The web app has no tests of its own, so what only a browser runs is pinned here by reading its source (as
test_fixes_x9.py does), and whatever it leans on at the NAS is run for real."""
import os
import re

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"
T7 = "/mnt/@usb/sdc1"


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _static(name):
    """A file the web app is served with as it is (its styles)."""
    with open(os.path.join(ROOT, "app", "onenas", "static", name), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    """Signed in as the owner of a NAS with folders of its own (as in test_fixes_v5.py). Its main folder is on /volume1."""
    reset_db()
    from onenas import config, storage
    (tmp_path / "files").mkdir()
    (tmp_path / "state" / "storage").mkdir(parents=True)
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "files"))
    monkeypatch.setattr(config, "EXCLUDE_FOLDERS", [])
    monkeypatch.setattr(storage, "STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NAS_ROOT", "/volume1/homes/me")
    (tmp_path / "state" / "storage" / "checked").write_text("2026-12-24T09:00:00Z")
    _mounted()
    return client(addons=())


def _mounted(*paths):
    """What the NAS has mounted right now besides /volume1, as health.sh writes it down: a drive at each of these."""
    from onenas import storage
    lines = ["22 1 179:1 / / rw,relatime - ext4 /dev/mmcblk0p1 rw", "40 22 0:37 / /volume1 rw,relatime - btrfs /dev/mapper/vg1-volume_1 rw"]
    lines += [f"{50 + n} 22 8:{33 + 16 * n} / {p} rw,relatime - exfat /dev/disk/by-id/usb-{n} rw" for n, p in enumerate(paths)]
    with open(os.path.join(storage.STATE_DIR, "storage", "mountinfo"), "w") as f:
        f.write("\n".join(lines) + "\n")


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


# ---------------------------------------------------------------- albums
def test_a_smart_album_that_cant_be_read_still_has_a_page_to_delete_it_from(cl):
    """A smart album kept with a day that doesn't exist (from before the NAS refused those) answers every opening with
    the reason. The web app showed that as a line over the list of albums and drew no page: Rename and Delete album
    are only on that page, so the album could neither be put right nor got rid of."""
    from psycopg.types.json import Jsonb
    from onenas import db
    with db.connect() as c:
        aid = c.execute("INSERT INTO albums (name, owner, smart) VALUES ('Old receipts', 'owner', %s) RETURNING id",
                        (Jsonb({"q": "receipt", "date_from": "2026-13-40"}),)).fetchone()["id"]
    r = cl.get(f"/api/albums/{aid}?offset=0&limit=200")
    assert r.status_code == 400 and r.json()["detail"] == "date_from isn't a date (YYYY-MM-DD)"
    # the list doesn't run the search: the album is on it, with all the page below needs
    card = next(a for a in cl.get("/api/albums").json() if a["id"] == aid)
    assert (card["name"], card["smart"], card["mine"], card["shared_by"]) == ("Old receipts", True, True, None)

    web = _src("albums.ts")
    page = _part(web, "async function viewAlbum(", "\n}\n")
    # an album whose search can't be read is looked for on the list, and drawn from there; anything else is said as before
    assert "try { d = await api<AlbumPage>(`/api/albums/${id}?offset=${off}&limit=200`); }" in page
    assert 'const why = more ? "" : cantRead(e), a = why ? (await api<AlbumCard[]>("/api/albums").catch(() => [])).find(x => x.id === id && x.smart) : undefined;' in page
    assert page.index("if (!a) throw e;") < page.index("if (here()) unread(a, why);")
    unread = _part(web, "function unread(", "\n}\n")
    assert "${esc(a.name)}" in unread and "${esc(why)}" in unread
    # its two buttons, for whose album it is; and the name Rename offers is this album's, not the last one opened
    assert '${a.mine ? `<span class="right row"><button class="sm" data-act="albumRename" data-id="${a.id}">Rename</button>' in unread
    assert '<button class="sm ghost" data-act="albumDelete" data-id="${a.id}">Delete album</button>' in unread
    assert unread.index("A.page = {") < unread.index("view().innerHTML")
    assert 'prompt("New name:", A.page?.album.name ?? "")' in web

    # and both do their work on an album like this
    assert cl.put(f"/api/albums/{aid}", json={"name": "Receipts"}).status_code == 200
    assert next(a for a in cl.get("/api/albums").json() if a["id"] == aid)["name"] == "Receipts"
    assert cl.delete(f"/api/albums/{aid}").status_code == 200
    assert all(a["id"] != aid for a in cl.get("/api/albums").json())


def test_only_an_album_whose_search_cant_be_read_is_said_to_be_one_to_delete(cl):
    """The page for such an album came up whatever went wrong. A healthy smart album that was opened while the NAS was
    restarting, or that hit a mistake of the NAS's, got "Delete it and make it again" too. Only the NAS's own refusal of
    the search it was kept with brings that page now, with the filter in words."""
    from psycopg.types.json import Jsonb
    from onenas import db
    web = _src("albums.ts")
    words = dict(re.findall(r'(\w+): "([^"]+)"', _part(web, "const UNREAD: Record<string, string> = {", "};")))
    assert "const cantRead = (e: unknown) => { const m = /^(\\w+) (isn't .+)$/.exec(errText(e)); return m && UNREAD[m[1]] ? `${UNREAD[m[1]]} ${m[2]}` : \"\"; };" in web
    said = {}
    for k, bad in (("date_from", "2026-13-40"), ("date_to", "soon"), ("size_min", "big"), ("size_max", "nan")):
        with db.connect() as c:
            aid = c.execute("INSERT INTO albums (name, owner, smart) VALUES (%s, 'owner', %s) RETURNING id", (k, Jsonb({"q": "receipt", k: bad}))).fetchone()["id"]
        r = cl.get(f"/api/albums/{aid}")
        assert r.status_code == 400
        # the name of the filter and what is wrong with it: what the web app goes by, and what it makes of it
        m = re.fullmatch(r"(\w+) (isn't .+)", r.json()["detail"])
        assert m and m[1] == k
        said[k] = f"{words[m[1]]} {m[2]}"
    assert said == {"date_from": "its first day isn't a date (YYYY-MM-DD)", "date_to": "its last day isn't a date (YYYY-MM-DD)",
                    "size_min": "its smallest size isn't a number of megabytes (like 0.5)", "size_max": "its largest size isn't a number of megabytes (like 0.5)"}
    # an album that isn't there any more is refused in other words, and what never got to the NAS is said in others too (noAnswer in dom.ts)
    for other in (cl.get("/api/albums/987654").json()["detail"], "The NAS didn't answer. Check the connection and try again."):
        assert not re.fullmatch(r"(\w+) (isn't .+)", other)


# ---------------------------------------------------------------- Drives & folders
def test_a_volume_on_the_list_thats_inside_the_main_folder_now_has_a_tick_of_its_own(nas, monkeypatch):
    """The main folder was moved (NAS_ROOT), and a volume that's on the list lies inside it now. Its row had a plain
    tick and no box: Save reads the list from the boxes, so it was never in it, and every Save of the page asked
    whether to stop indexing it. It has a box now, ticked, and its row says what it is: left alone, Save asks
    nothing; unticked, the question comes once."""
    _mounted(T7)
    assert nas.post("/api/storage/drives", json={"drives": [{"path": T7, "name": "T7"}]}).status_code == 200
    monkeypatch.setenv("NAS_ROOT", "/mnt/@usb")
    d = nas.get("/api/storage").json()
    vol = next(v for v in d["volumes"] if v["path"] == T7)
    # still on the NAS's list, under its name, and no longer a volume that can be chosen
    assert d["drives"] == [{"path": T7, "name": "T7"}] and (vol["indexed"], vol["name"], vol["rel"]) == ("inside", "T7", "sdc1")

    s = _src("storage.ts")
    html = _part(s, "export function drivesHTML()", "\n}\n")
    assert "const stuck = !can && st.drives.some(d => d.path === v.path);" in html
    assert '${can || stuck ? `<input type="checkbox" data-drv="${esc(v.path)}" aria-label="Index ${esc(v.path)}" ${v.indexed === "added" || stuck ? "checked" : ""}>`' in html
    assert "${stuck ? `<div class=\"small\">On the list as the folder “${esc(v.name)}”" in html and "untick it to take it off the list" in html
    # it has no box for its name, which can't be changed: the list keeps the one the NAS has
    ticked = _part(s, "function chosen()", "\n}\n")
    assert "name: (n?.value ?? drawn.find(d => d.path === c.dataset.drv)?.name ?? \"\").trim()" in ticked
    assert "!same(want, drawn)" in _part(s, "export async function saveDrivesIfChanged()", "\n}\n")

    # The NAS takes no list with it: pressed with it still ticked, the button says so in the page's own words
    r = nas.post("/api/storage/drives", json={"drives": [{"path": T7, "name": "T7"}]})
    assert r.status_code == 400 and r.json()["detail"].startswith(f"{T7} is inside the main folder already, as sdc1, so its files are indexed there.")
    send = _part(s, "async function applyDrives(", "\n}\n")
    assert 'const stuck = want.find(d => S.stor?.volumes.some(v => v.path === d.path && v.indexed !== "no" && v.indexed !== "added"));' in send
    assert "Untick it, then press the button again." in send
    assert send.index("if (stuck) throw new Error(") < send.index("forgets(want)") < send.index('api("/api/storage/drives"')
    # and taking it off, which the page asks about as for any other volume, is what the NAS does take
    assert nas.post("/api/storage/drives", json={"drives": []}).status_code == 200
    assert nas.get("/api/storage").json()["drives"] == []


# ---------------------------------------------------------------- a toolbar's buttons
def test_a_toolbars_buttons_go_on_to_a_second_line_when_they_dont_fit():
    """Browse has up to ten buttons on the right of its toolbar. In a window some 1,000 px wide, and on a phone, they stayed on
    one line that ran off the page's right edge, and the whole page could be pushed sideways. System check had the answer,
    for itself alone."""
    css = _static("app.css")
    assert ".row{display:flex;gap:8px;align-items:center}" in css                 # a row is one line, wherever else it's used
    # a toolbar's own buttons on the right go on to the next line, and stay on the right there
    assert "\n.toolbar>.right.row{flex-wrap:wrap;justify-content:flex-end}\n" in css
    assert css.index("\n.toolbar{display:flex;") < css.index("\n.toolbar>.right.row{")
    # that's where Browse has them, and the other pages with buttons on the right of their toolbar
    bar = _part(_src("browse.ts"), '<div class="toolbar">', "\n    ${dfold.length")
    assert '\n      <span class="right row">${layoutButtons()}' in bar and bar.count("<div") == 1
    for name in ("albums.ts", "search.ts", "trash.ts", "pdf.ts", "status.ts", "people.ts"):
        assert '<span class="right row">' in _src(name), name


# ---------------------------------------------------------------- Home
def test_home_has_a_card_only_for_whoever_can_open_its_page(cl):
    """On Home every account got the owner's cards. "Storage & backups" leads to Status, the owner's page, and "Review"
    is not for an account that only looks: pressed, they led straight back to Home. What they are made of was asked
    for all the same, and the drives and the bit-rot check were refused each time Home opened."""
    for name, role in (("Vera", "viewer"), ("Ed", "editor")):
        assert cl.post("/api/accounts", json={"name": name, "role": role, "folders": "", "password": OTHER}).status_code == 200
    vera, ed = _signin("Vera"), _signin("Ed")
    for who in (vera, ed):
        assert who.get("/api/drives").status_code == who.get("/api/integrity").status_code == 403
    assert cl.get("/api/drives").status_code == cl.get("/api/integrity").status_code == 200

    # which page each card leads to, and who has it (router.ts)
    prefs, router = _src("prefs.ts"), _src("router.ts")
    assert 'export const HOME_LEADS: Record<string, string> = { review: "review", due: "deadlines", storage: "status" };' in prefs
    full = re.findall(r'"(\w+)"', _part(router, "const FULL_PAGES = [", "];"))
    assert "deadlines" in full and "status" not in full and "review" not in full and "status" not in _part(router, "const PAGES = [", "];")
    assert 'review: ["organize"]' in _part(router, "const SWITCHED: ", "};") and "status" not in _part(router, "const SWITCHED: ", "};")

    home = _part(_src("home.ts"), "export async function viewHome()", "\n}\n")
    assert "const mine = (c: string) => !HOME_LEADS[c] || mayOpen(HOME_LEADS[c]);" in home
    # nothing is asked for a card that isn't drawn
    for card, asked in (("review", 'api<SuggestionGroups>("/api/suggestions/groups?by=to")'), ("due", "api<Due[]>(`/api/deadlines?days=${dueDays}&past=0`)"),
                        ("storage", 'api<DriveHealth>("/api/drives")'), ("storage", 'api<Integrity>("/api/integrity")')):
        assert f'mine("{card}") ? {asked}' in home, asked
    assert home.count('api<') == home.count('.catch(')                         # and each still has its answer for when the NAS says no
    assert ".filter(c => mine(c) && !hide.has(c) && " in home
    assert 'if (mine("review") && !lost.review) S.pending = g.total;' in home                  # the menu's count of what waits in Review is theirs who have it

    # Options: the boxes that hide a card are the cards that account has, whoever's form it is (its own, or the owner's for it)
    assert "choices: () => HOME_CARDS.filter(([c]) => !HOME_LEADS[c] || formOpens(HOME_LEADS[c]))" in prefs
    assert "export const setFormOpens = (fn: typeof formOpens) => { formOpens = fn; };" in prefs
    assert "setFormOpens(page => opens(formWho(), page));" in _src("menu-settings.ts")


def test_an_addons_card_isnt_asked_for_by_an_account_that_cant_use_the_addon():
    """The same on Home for the add-ons' cards: one whose pages are the owner's alone was asked for by every account
    each time Home opened, and refused."""
    reset_db()
    owner = client(addons=("subscriptions",))
    assert owner.post("/api/accounts", json={"name": "Vera", "role": "viewer", "folders": "", "password": OTHER}).status_code == 200
    assert owner.get("/api/subscriptions").status_code == 200
    assert _signin("Vera").get("/api/subscriptions").status_code == 403
    with open(os.path.join(ROOT, "addons", "subscriptions", "web", "index.ts")) as f:
        index = f.read()
    assert "home: subscriptionsHome," in index and "roles:" not in index       # a card, and no page for anyone but the owner
    # the cards go by the rule the add-ons' buttons in a file's details go by: for whoever can open the add-on's pages
    assert "addonHome(pref(\"addons.home_hidden\"), addonRole())" in _part(_src("home.ts"), "export async function viewHome()", "\n}\n")
    cards = _part(_src("addons.ts"), "export async function addonHome(", "\n}\n")
    assert "ADDONS.filter(x => !hidden.includes(x.id) && (role === \"owner\" || (role && x.roles?.[role]?.length)))" in cards


# ---------------------------------------------------------------- the owner's locks on an account's pages
def test_two_devices_that_each_lock_a_page_off_in_one_moment_both_keep_theirs(cl, monkeypatch):
    """The pages the owner locks off for an account are one list. Settings read it, added the page that was ticked and
    sent the whole list back. From the desk and the phone in the same moment, both had read the same list, and the
    later of the two took the other's page off again, though the NAS lets only one of them in at a time."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from conftest import TEST_PASSWORD
    from onenas import api, auth, prefs
    kid = cl.post("/api/accounts", json={"name": "Kid", "role": "viewer", "password": OTHER}).json()["id"]
    url, k = f"/api/accounts/{kid}/prefs", _signin("Kid")
    auth.reset_limits()
    phone = TestClient(api.app)                                  # the owner, on another device
    assert phone.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    locked = lambda: cl.get(url).json()["locked"]

    # The whole list, as the page sent it and the iPhone app still does: what one device read is what it sends back
    seen = [locked().get("menu.hidden", []), locked().get("menu.hidden", [])]
    assert cl.put(url, json={"locked": {"menu.hidden": [*seen[0], "map"]}}).json()["locked"] == {"menu.hidden": ["map"]}
    assert phone.put(url, json={"locked": {"menu.hidden": [*seen[1], "music"]}}).json()["locked"] == {"menu.hidden": ["music"]}      # Map's is gone
    assert cl.put(url, json={"locked": {"menu.hidden": [], "photos.sensitive": "blur"}}).json()["locked"] == {"photos.sensitive": "blur"}

    # Only the page is named now, and the NAS changes its own list, one device after the other
    load = prefs._load

    def slowly(c, who):
        got = load(c, who)
        if who == f"lock:user:{kid}":
            time.sleep(0.15)                                     # so that the other one is there by now, and waits
        return got
    monkeypatch.setattr(prefs, "_load", slowly)

    def at_once(*saves):
        with ThreadPoolExecutor(len(saves)) as ex:
            assert [f.result().status_code for f in [ex.submit(s) for s in saves]] == [200] * len(saves)
    at_once(lambda: cl.put(url, json={"lock_pages": ["map"]}), lambda: phone.put(url, json={"lock_pages": ["music"]}))
    assert sorted(locked()["menu.hidden"]) == ["map", "music"] and locked()["photos.sensitive"] == "blur"       # the other lock is as it was
    assert {"map", "music"} <= set(k.get("/api/prefs").json()["prefs"]["menu.hidden"])
    at_once(lambda: cl.put(url, json={"unlock_pages": ["map"]}), lambda: phone.put(url, json={"lock_pages": ["people"]}))
    assert sorted(locked()["menu.hidden"]) == ["music", "people"]
    monkeypatch.setattr(prefs, "_load", load)

    # the answer is the one it always was, with the list as it holds now
    r = cl.put(url, json={"lock_pages": ["people", "trash"]})                 # one that's locked already is there once
    assert r.status_code == 200 and sorted(r.json()) == ["defaults", "locked", "name", "prefs"]
    assert r.json()["locked"] == {"menu.hidden": ["music", "people", "trash"], "photos.sensitive": "blur"}
    assert cl.put(url, json={"unlock_pages": ["map"]}).json()["locked"]["menu.hidden"] == ["music", "people", "trash"]       # one that isn't locked: nothing to do
    # with the account's own options in the same save, and with the whole list, which comes first
    r = cl.put(url, json={"prefs": {"menu.start": "photos"}, "unlock_pages": ["trash"]}).json()
    assert (r["prefs"]["menu.start"], r["locked"]["menu.hidden"]) == ("photos", ["music", "people"])
    assert cl.put(url, json={"locked": {"menu.hidden": ["albums"]}, "lock_pages": ["map"], "unlock_pages": ["albums"]}).json()["locked"]["menu.hidden"] == ["map"]
    # the last one let go of leaves no empty list behind, and the account has its page back
    assert cl.put(url, json={"unlock_pages": ["map"]}).json()["locked"] == {"photos.sensitive": "blur"}
    assert "map" not in k.get("/api/prefs").json()["prefs"]["menu.hidden"]
    # what isn't a list of pages is refused in words, and changes nothing, the options sent with it neither
    for bad in ("map", {"map": True}, 7):
        r = cl.put(url, json={"prefs": {"menu.start": "browse"}, "lock_pages": bad})
        assert r.status_code == 400 and r.json()["detail"] == "“lock_pages” is a list of pages", r.text
        assert cl.put(url, json={"unlock_pages": bad}).json()["detail"] == "“unlock_pages” is a list of pages"
    assert cl.get(url).json()["locked"] == {"photos.sensitive": "blur"} and cl.get(url).json()["prefs"]["menu.start"] == "photos"
    assert k.put(url, json={"lock_pages": ["map"]}).status_code == 403            # the owner's to say, as before

    # Settings, Menu: a tick names its page, and the list is no longer read first to be sent back whole
    tick = _part(_src("menu-settings.ts"), "  } else if (el.dataset.menulock && S.prefTarget) {", "\n  } else if")
    assert 'body: on ? { lock_pages: [page] } : { unlock_pages: [page] } });' in tick
    assert '"menu.hidden"' not in tick and tick.count("api<PrefsReply>(") == 1
    assert "lockSave(async () => {" in tick and "t.locked = r.locked;" in tick and "finally { await redraw(); }" in tick


# ---------------------------------------------------------------- Settings, Menu
def test_a_start_page_the_account_cant_open_is_marked_as_a_tab_is(cl):
    """Every account comes with Home as the page OneNAS opens on. One kept to some folders has no Home and always
    lands on Browse, yet its own account page, and the owner's form for it, said "Open OneNAS on: Home". A phone tab
    it can't open is marked "(not for this account)"; the start page was not."""
    assert cl.post("/api/accounts", json={"name": "Kid", "role": "viewer", "folders": "Audiobooks", "password": OTHER}).status_code == 200
    kid = next(a for a in cl.get("/api/accounts").json() if a["name"] == "Kid")
    assert kid["folders"] == ["Audiobooks"]
    assert _signin("Kid").get("/api/prefs").json()["prefs"]["menu.start"] == "home"            # what it comes with, never chosen
    assert cl.get(f"/api/accounts/{kid['id']}/prefs").json()["prefs"]["menu.start"] == "home"   # and what the owner's form is given
    router = _src("router.ts")
    assert "home" not in re.findall(r'"(\w+)"', _part(router, "const PAGES = [", "];")) and '"home"' in _part(router, "const FULL_PAGES = [", "];")
    # where such an account lands, and any other whose start page isn't one of its own
    assert 'if (!["me", "search"].includes(route) && !mayOpen(route)) { location.hash = limited() ? "#/browse" : "#/home"; return; }' in router

    form = _part(_src("menu-settings.ts"), "export function menuHTML() {", "\n}\n")
    # the saved page stays a choice until another is picked (n29), under a name that says it isn't theirs
    assert '(has(a[0]) || a[0] === start)).map((a): [string, string] => [a[0], has(a[0]) ? a[1] : away(a[0])]);' in form
    assert form.index("const away = (r: string) =>") < form.index("const start = cur(\"menu.start\")")
    # and the page it opens on in its place is said beside it, by the router's own rule
    assert 'lands = limited(formWho()) ? "browse" : "home"' in form
    assert 'F({ k: "menu.start", label: "Open OneNAS on", opts: starts, help: has(start) ? "" : `OneNAS opens on ${there.find(n => n[0] === lands)?.[1] ?? lands} instead.` })' in form
    # the owner's own form has every page: nothing is marked there
    assert "export const opens = (who: Who, r: string): boolean => {\n  if (who.admin) return true;" in router


def test_someone_elses_menu_shows_each_item_in_the_group_it_is_in_for_them(cl):
    """The owner's form for another account's menu showed an item that account hasn't moved in the group the owner
    chose for it in the owner's own menu: Photos under System, say, though for that person it is under Media."""
    ed = cl.post("/api/accounts", json={"name": "Ed", "role": "editor", "folders": "", "password": OTHER}).json()["id"]
    assert cl.put("/api/prefs", json={"menu.group_of": {"photos": "System"}, "addons.group": False}).status_code == 200
    theirs = cl.get(f"/api/accounts/{ed}/prefs").json()["prefs"]
    assert (theirs["menu.group_of"], theirs["addons.group"]) == ({}, True)       # the owner's choices are the owner's: the form is given none for Ed
    router, form = _src("router.ts"), _part(_src("menu-settings.ts"), "export function menuHTML() {", "\n}\n")
    # the usual group of an item is one rule, with the account's own "add-ons together" option handed to it
    assert 'export const usualGroup = (r: string, addonsTogether: boolean) => GROUP_OF[r] ?? (addonsTogether ? "Add-ons" : "Organize");' in router
    mine = _part(router, "export const groupOf = ", "\n")
    assert 'const g = pref("menu.group_of")[r]; return g && GROUPS.includes(g) ? g : usualGroup(r, pref("addons.group"));' in mine      # one's own menu, as before
    # the form goes by the options of the account it is about (cur), and no longer asks for the group in the menu of whoever is signed in
    assert '((gof[r] && GROUPS.includes(gof[r])) ? gof[r] : usualGroup(r, cur("addons.group"))) === g ? "selected" : ""' in form
    assert 'gof = cur("menu.group_of")' in form and "groupOf(" not in _src("menu-settings.ts")


# ---------------------------------------------------------------- boxes and buttons
def test_escape_leaves_a_box_thats_shown_only_once():
    """The recovery codes, and a new phone's key, are in a box that says they won't be shown again. Back leaves it
    until its own button is pressed (main.ts); Escape took it away, with keyboard shortcuts on or off."""
    keys = _part(_src("events.ts"), 'document.addEventListener("keydown", e => {', "\n});")
    off, on = (next(l for l in keys.split("\n") if l.lstrip().startswith(start)) for start in ('if (!pref("ui.shortcuts"))', 'if (e.key === "Escape") { const m = '))
    assert '$maybe(".modal-bg:not([data-once])")?.remove();' in off and 'const m = $maybe(".modal-bg:not([data-once])"); if (m) m.remove();' in on
    assert '$maybe(".modal-bg")' not in keys
    # every other box still goes, and the preview and the filters as before
    assert 'if ($("#pv").classList.contains("open")) closePreview(); } return; }' in off
    assert 'else if ($("#pv").classList.contains("open")) closePreview(); else closeFacets(); }' in on
    # the two boxes that are marked, and the rule Back goes by
    assert 'bg.className = "modal-bg"; bg.dataset.once = "";' in _part(_src("security.ts"), "export function showCodes", "\n}\n")
    assert 'bg.dataset.once = ""; $(".modal", bg).innerHTML = stepsHTML(r.url, r.key);' in _src("phone.ts")
    assert '$$(".modal-bg:not([data-once]), .lightbox")' in _part(_src("main.ts"), "function closeBoxes() {", "\n}\n")


def test_a_heading_of_the_menu_says_folded_when_it_is_folded():
    """Folding a heading of the menu hid its pages and turned its arrow. What a screen reader is told (aria-expanded)
    was written only when the menu is drawn, so the heading went on saying "expanded" until then."""
    fold = _part(_src("main.ts"), "  navGroup: el => guard(async () => {", "\n  }),")
    assert 'el.classList.toggle("shut", shut); el.setAttribute("aria-expanded", String(!shut));' in fold
    assert fold.index("aria-expanded") < fold.index("await inTurn(")                     # at once, as the pages go, not when the NAS has answered
    # as the menu itself says it when it is drawn: whether the pages under the heading are there. Those of a folded group are, while one of them is
    # open, and the heading said "collapsed" over them
    nav = _part(_src("router.ts"), "export function renderNav(", "\n}\n")
    assert "const away = collapsed.has(id) && !its.some(i => i[0] === cur);" in nav
    assert 'aria-expanded="${away ? "false" : "true"}"' in nav and '<div class="navgrp" ${away ? "hidden" : ""}>' in nav


def test_testing_stays_on_the_button_until_the_offsite_test_has_answered(cl):
    """Off-site backups, "Test it": the word "Testing…" went after a second and a half. The test writes a file there,
    reads it back and takes it away again, up to two minutes each when the storage is slow: meanwhile nothing showed
    that it was still going, and the button could be pressed again."""
    r = cl.post("/api/offsite/test")                           # nothing set up: the NAS's own words, which the page shows as they are
    assert r.status_code == 400 and r.json()["detail"]
    assert 'toast("Testing…", 1500)' not in _src("security.ts")            # the word that went while the test was still going
    test = _part(_src("security.ts"), "  offTest: el => guard(async () => {", "\n  }),")
    assert 'const label = el.textContent; el.disabled = true; el.textContent = "Testing…";' in test
    assert 'try { await api("/api/offsite/test", { method: "POST" }); }' in test and "finally { el.disabled = false; el.textContent = label; }" in test
    # the answer's words are the ones they were: this when it works, the NAS's own when it doesn't (guard)
    assert test.index("finally {") < test.index('toast("It works: OneNAS wrote, read back and deleted a test file there, encrypted.");')
    # the same way as the button that asks the storage which nights it has
    assert 'el.disabled = true; el.textContent = "Asking the storage…";' in _part(_src("offfiles.ts"), "  offfNights: el => guard(async () => {", "\n  }),")


# ---------------------------------------------------------------- when the NAS can't be reached
def test_a_request_that_gets_no_answer_is_said_in_onenas_words(cl):
    """While the NAS restarts, or with the Wi-Fi gone, a request gets no answer at all, and the browser says so in
    its own words: "Failed to fetch" in Chrome, "Load failed" in Safari. Those were what the pages showed."""
    dom = _src("dom.ts")
    assert 'export const noAnswer = (): never => { throw new Error("The NAS didn\'t answer. Check the connection and try again."); };' in dom
    api = _part(dom, "export async function api<T>(", "\n}\n")
    assert re.search(r"const r = await fetch\(path, \{[^\n]*\}\)\.catch\(noAnswer\);\n", api)
    # an answer is taken as before: a sign-in that ran out goes to the sign-in page, and the NAS's refusals keep their words
    assert 'if (r.status === 401) { await toSignIn(r); throw new Error("Please sign in"); }' in api
    assert "m = refusal(((await r.json()) as { detail?: unknown }).detail, m);" in api and "throw new Error(m); }" in api
    r = cl.get("/api/albums/987654")
    assert r.status_code == 404 and r.json() == {"detail": "not found"}          # such words, in "detail"
    # the pages that ask by themselves, where the browser's words went into a line on the page or into the chat
    for page, asks in (("ask.ts", "/api/ask"), ("scan.ts", "/api/capture/page"), ("security.ts", "/api/config-backup/export")):
        src = _src(page)
        assert re.search(r'const r = await fetch\("%s", \{[^\n]*\}\)\.catch\(noAnswer\);\n' % asks, src), page
        assert re.search(r'^import \{[^}]*\bnoAnswer\b[^}]*\} from "\./dom";$', src, re.M), page
    chat = _part(_src("ask.ts"), '    const r = await fetch("/api/ask", {', "\n}\n")
    assert "} catch (e) { a.error = errText(e); }" in chat                           # it is the answer's own line there
    # and it can break off halfway, which the browser said as "network error"
    assert "const { value, done } = await rd.read().catch(noAnswer); if (done) break;" in chat
    # Keeping files offline stops there as well, and as when the sign-in has run out: with what was kept so far on the list. Also when a file
    # breaks off halfway: "Cache.put() encountered a network error", and the files kept before it were on no list, to be removed from
    keep = _part(_src("offline.ts"), "export async function keep(", "\n}\n")
    assert "const stopped = async (e: unknown): Promise<never> => { await listed(); if (e instanceof Error && /^(Type|Network|Abort)Error$/.test(e.name)) noAnswer(); throw e; };" in keep
    asked, put = "const r = await get(`/api/file/${it.id}`).catch(stopped);", "await c.put(`/api/file/${it.id}`, r).catch(stopped);"
    assert keep.index(asked) < keep.index("if (r.status === 401) { await listed(); await toSignIn(r); return; }") < keep.index(put) < keep.index("done.push(")
    # (Browse's upload says the same sentence since test_fixes_y6.py, in its own way: a file that got no answer wasn't uploaded)


# ---------------------------------------------------------------- Settings: a part that is drawn again
def test_what_was_typed_in_a_part_of_settings_stays_when_the_part_is_drawn_again(cl):
    """A part of Settings is drawn from what is saved. "New link", "Copy now", a cloud drive taken off and "Check now"
    draw theirs again, and so emptied what had been typed there and not saved yet: the speech-to-text boxes, a cloud
    drive half filled in, a GitHub token typed just before the check."""
    # what the boxes are drawn from: the settings as they are saved, which only Save changes
    saved = cl.get("/api/settings").json()["values"]
    assert saved["transcribe_url"] == "" and saved["github_token"] == {"set": False}
    st = _src("settings.ts")
    draw = _part(st, "export function drawPart(", "\n}\n")
    # the boxes that hold something else than they were drawn with are looked up before, and filled in again after
    assert draw.index("const typed = new Map(") < draw.index("box.innerHTML = head + html();") < draw.index("const was = typed.get(nameOf(now));")
    assert "const typedIn = (b: Box) => b instanceof HTMLInputElement && b.type === \"checkbox\" ? b.checked !== b.defaultChecked : b.value !== drawnWith(b);" in st
    assert ".filter(typedIn)" in draw
    assert "if (now instanceof HTMLInputElement && was instanceof HTMLInputElement && now.type === \"checkbox\") now.checked = was.checked; else now.value = was.value;" in draw
    # a box is known by the setting it is for, or by its id; one that picks a file can't be filled in by a page
    assert 'const BOXES = "input[data-k]:not([type=file]), select[data-k], textarea[data-k], input[id]:not([type=file]), select[id], textarea[id]";' in st
    assert "const nameOf = (b: Box) => b.dataset.k ? `setting ${b.dataset.k}` : `id ${b.id}`;" in st
    # what a list was drawn with is the choice marked in it, or its first
    assert "b instanceof HTMLSelectElement ? ([...b.options].find(o => o.defaultSelected) ?? b.options[0])?.value ?? \"\" : b.defaultValue" in st
    # the heading stays and a late answer draws nothing over another page, as before (test_fixes_x9.py)
    assert draw.index("if (!box) return;") < draw.index(":scope > .wsech, :scope > .wsecsub") < draw.index("box.innerHTML = head + html();")
    # the boxes in the three parts are such boxes
    conn, up = _src("connections.ts"), _src("updates.ts")
    for box in ('<input data-k="transcribe_url" value="', '<input data-k="transcribe_model" value="', '<input type="password" data-k="transcribe_key" ',
                '<select data-k="transcribe_scope">', '<input id="cdName" ', '<select id="cdType">', '<input id="cdFolder" ', '<input id="cdDest" ', '<textarea id="cdTok" ',
                'data-k="cloud_interval_hours" data-num="1" value="'):
        assert box in conn, box
    assert '<input type="password" data-k="github_token" autocomplete="off"' in up and '<select data-k="update_check">' in up
    # A cloud drive that was added is on the list: what was typed for it is done with, and its boxes are empty again
    acts = st[st.index("export const actions = {"):]
    add = _part(acts, "  cloudAdd: ", "\n  cloudRemove: ")
    assert 'if (conn && $<HTMLInputElement>("#cdName").value.trim() === name) settle("#cdName, #cdType, #cdFolder, #cdDest, #cdTok");' in add
    assert add.index("settle(") < add.index('if (conn) drawPart("cloud", cloudHTML);')
    assert "const settle = (boxes: string) => $$<Box>(boxes).forEach(b => { b.value = drawnWith(b); });" in st


def test_what_was_typed_stays_when_a_code_is_sent_or_another_place_is_chosen(cl):
    """Two more redraws emptied what was typed and not saved yet: "Send a confirmation code" (with Confirm and Turn off) the
    boxes for sending email, and another choice under "Send backups to" the passphrase and how many copies to keep. And one
    box that has to be drawn as it is saved wasn't any more: the monthly refresh is saved the moment it's chosen, and a
    choice the NAS refused stayed in its box after "Check now"."""
    # what those boxes are drawn from is what is saved, whatever is typed
    saved = cl.get("/api/settings").json()["values"]
    assert (saved["smtp_host"], saved["smtp_password"], saved["offsite_kind"], saved["offsite_passphrase"]) == ("", {"set": False}, "", {"set": False})
    sec, up, ev = _src("security.ts"), _src("updates.ts"), _src("events.ts")
    again = _part(sec, "export async function rsReload() {", "\n")
    # the address and the code are with the NAS by now; what is typed for sending email isn't
    assert 'S.rs = await api<ResetSetup>("/api/reset/setup"); settle("#rsEmail, #rsCode"); drawPart("reset", resetHTML);' in again
    reset = _part(sec, "export function resetHTML() {", "\n}\n")
    for box in ('data-k="smtp_host"', 'data-k="smtp_password"', 'id="rsEmail"', 'id="rsCode"'):
        assert box in reset, box
    # the key for S3 isn't carried over into the box for the SFTP password
    assert """settle('[data-k="offsite_secret"]'); drawPart("offsite", offsiteHTML);""" in next(l for l in ev.split("\n") if 'act === "offKind"' in l)
    assert "reset: () => resetHTML()," in _src("settings.ts") and "offsite: () => offsiteHTML()," in _src("settings.ts")      # the parts drawn are those two, whole
    # the monthly refresh is no box to type in: whatever became of a choice, the box is as if it was drawn with what the NAS has
    watch = _part(up, "export function watchSystem() {", "\n}\n")
    has, all_ = 'const auto = S.upd?.system?.auto ? "1" : "";', 'for (const o of $maybe<HTMLSelectElement>("#sysAuto")?.options ?? []) o.defaultSelected = o.selected = o.value === auto;'
    assert watch.index("finally {") < watch.index(has) < watch.index(all_) < watch.index('toast("Saved", 1200);')
    assert cl.post("/api/updates/system", json={"auto": False}).json()["auto"] is False
    assert cl.get("/api/updates").json()["system"]["auto"] is False
    assert cl.post("/api/updates/system", json={"auto": True}).json()["auto"] is True


def test_what_was_typed_stays_when_the_whole_page_of_settings_would_be_drawn_again(cl):
    """A whole page of Settings was drawn again as well, and all that was typed on it was gone: by the links under its title,
    which only lead further down the same page; by "Save", for what Save doesn't send, a new cloud drive filled in and not
    added yet ("Saved", and the drive was nowhere); and a while after "Back up now", under the hands of whoever was typing
    where the copies go by then."""
    st, find, stat = _src("settings.ts"), _src("settings-search.ts"), _src("status.ts")
    page = _part(st, "export async function viewSettingsGroup(", "\n}\n")
    # another address of the page that's open, with something typed on it: that part is brought into view, and nothing is asked for or drawn
    # (under Personalize nothing is typed that waits for a Save, and the owner can turn to another account's options there)
    assert "const at = part ?? parts[0], moved = location.hash !== shown; shown = location.hash;" in page
    stays = 'if (moved && gk !== "personalize" && $maybe(`.wsec#ws-${at}`) && $$<Box>("#wz input, #wz select, #wz textarea").some(typedIn)) {'
    into = "closeFound(); if (part && params.f) showField(part, params.f); else if (part) $(`#ws-${part}`).scrollIntoView({ block: \"start\" });"
    assert page.index('S.step = reset ? "reset" : gk;') < page.index(stays) < page.index(into) < page.index('const here = onPage("settings");') < page.index("await Promise.all(loads);")
    assert '<section class="wsec" id="ws-${p}">' in page and '<a href="#/settings/${p}${params.account ? ' in page
    # the results of "Find a setting" lie over the page: they go, or what was found on it wouldn't be seen
    assert 'if (q?.value) { q.value = ""; q.dispatchEvent(new Event("input")); }' in _part(find, "export const closeFound = ", "\n")
    # after Save the page is drawn with what's saved, and the forms that have a button of their own keep what that hasn't sent
    assert 'const OWN = "#cdName, #cdType, #cdFolder, #cdDest, #cdTok, #rsEmail, #rsCode";' in st
    kept, back = "const own = $$<Box>(OWN).filter(typedIn);", "for (const was of own) { const now = $maybe<Box>(`#${was.id}`); if (now) now.value = was.value; }"
    assert page.index("if (!here()) return;") < page.index(kept) < page.index("view().innerHTML = `", page.index(kept)) < page.index(back)
    save = _part(_src("security.ts"), "  wzSave: el => guard(async () => {", "\n  }),")
    assert "if (!el.dataset.next) viewSettings({}, S.step);" in save                     # the same address: drawn again
    assert not cl.get("/api/connections").json()["cloud"]                               # none of those boxes is a setting: Save has never added a drive
    # a backup, a try of one and a look at the drives only change what's said of them
    again = _part(st, "export async function backupsReload() {", "\n}\n")
    assert 'drawPart("backups", WZ.backups); followOffsite(true);' in again
    for act in ("verifyNow", "healthNow", "backupNow"):
        assert 'else if (location.hash.startsWith("#/settings/")) backupsReload();' in next(x for x in stat.split("\n") if x.startswith(f"  {act}: ")), act
    assert "viewSettingsGroup" not in stat


# ---------------------------------------------------------------- options that are a list of ticks
def test_a_tick_is_saved_into_the_list_as_the_nas_has_it_now(cl):
    """An option that is a list of ticks (Coming up's kinds to leave out, Home's cards to hide), and the list of tips
    already shown, were saved whole as the tab had them. With OneNAS open in two tabs, or on the phone too, the next
    tick in one took back a tick made in the other since, and a tip closed there came back."""
    from fastapi.testclient import TestClient
    from conftest import TEST_PASSWORD
    from onenas import api, auth
    auth.reset_limits()
    phone = TestClient(api.app)                                  # the same account, on another device
    assert phone.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    now = lambda k: cl.get("/api/prefs").json()["prefs"][k]
    for key, there, here in (("due.hidden_sources", "document", "lease"), ("tips.seen", "albums", "browse")):
        shown = now(key)                                         # what both have on the screen
        assert shown == []
        assert phone.put("/api/prefs", json={key: [*shown, there]}).status_code == 200           # a tick on the phone
        # The whole list, made from what this tab shows, is taken as it comes: the phone's tick is gone
        assert cl.put("/api/prefs", json={key: [*shown, here]}).json()["prefs"][key] == [here]
        assert phone.put("/api/prefs", json={key: [there]}).status_code == 200                   # (the phone's tick once more)
        # So the page asks first, and changes only its own box in what it is told
        asked = now(key)
        assert cl.put("/api/prefs", json={key: [*(x for x in asked if x != here), here]}).json()["prefs"][key] == [there, here]

    web = _src("prefs.ts")
    save = _part(web, 'document.addEventListener("change", e => {', "\n});")
    # each box of such a list that was ticked or unticked is written down, with what it was set to
    assert 'if (el.dataset.listv !== undefined) ticked.set(el, el.checked);' in save
    assert save.index("changed.set(el.dataset.pref as PrefKey, el);") < save.index("ticked.set(el, el.checked);") < save.index("pend = setTimeout(")
    # (not those of a box put back to the defaults meanwhile)
    assert "ticks = [...ticked].filter(([box]) => changed.has(box.dataset.pref as PrefKey));" in save
    assert save.index("ticks = [...ticked]") < save.index("ticked.clear();") < save.index("if (!changed.size) return;") < save.index("await inTurn(async () => {")
    # and what is sent is the NAS's list of now with those boxes changed in it, in line with the other saves
    assert "try { await setPrefs(await withTicks(patch, ticks, whose) as Partial<PrefValues>, whose); }" in save
    ticks = _part(web, "async function withTicks(", "\n}\n")
    assert "if (!ticks.length) return patch;" in ticks
    assert "const now = (await api<PrefsReply>(t ? `/api/accounts/${t.id}/prefs` : \"/api/prefs\")).prefs" in ticks
    assert "const rest = (out[k] as string[]).filter(x => x !== v);" in ticks and "out[k] = on ? [...rest, v] : rest;" in ticks
    # a save that's refused still puts the ticks back: by what the boxes showed, which is what the page goes on comparing with
    assert 'catch (e) { boxes.forEach(b => putBack(b, patch[b.dataset.pref ?? ""], whose)); throw e; }' in save
    assert "if (JSON.stringify(valueOf(box)) !== JSON.stringify(refused)) return;" in _part(web, "function putBack(", "\n}\n")
    again = _part(web, "  prefReset: el => guard(async () => {", "\n  }),")
    assert again.index("changed.delete(f.k)") < again.index("await setPrefs(")

    # the tips: only the page that was opened is added, to the list as the NAS has it now
    tip = _part(_src("tips.ts"), "export function showTip(", "\n}\n")
    assert 'body: { "tips.seen": list }' not in tip
    assert "inTurn(async () => {" in tip and 'const seenNow = (await api<{ prefs: PrefValues }>("/api/prefs")).prefs["tips.seen"];' in tip
    assert 'if (!seenNow.includes(route)) await api("/api/prefs", { method: "PUT", body: { "tips.seen": [...seenNow, route] } });' in tip
    assert tip.rstrip().endswith("}).catch(() => {});")                         # a tip is not worth a line about the connection
    # as folding a heading of the menu is saved (main.ts)
    fold = _part(_src("main.ts"), "  navGroup: el => guard(async () => {", "\n  }),")
    assert "await inTurn(async () => {" in fold and '(await api<{ prefs: PrefValues }>("/api/prefs")).prefs["menu.collapsed"]' in fold


def test_after_a_save_the_boxes_show_the_lists_as_they_are_saved(cl):
    """A tick was saved into the list as the NAS has it now, and the page went on showing the list it had: what was ticked
    on the phone meanwhile was hidden, and its box here said it wasn't. And a tick that got no answer stayed in its box
    when the next one was made at once: that one was saved, the page said "Saved", and the first was on no list."""
    ed = cl.post("/api/accounts", json={"name": "Ed", "role": "editor", "folders": "", "password": OTHER}).json()["id"]
    # what a save answers with is the list as it is saved: one's own, and that of an account the owner is setting up
    kinds = ["document", "lease"]
    assert cl.put("/api/prefs", json={"due.hidden_sources": kinds}).json()["prefs"]["due.hidden_sources"] == kinds
    assert cl.put(f"/api/accounts/{ed}/prefs", json={"prefs": {"due.hidden_sources": kinds}}).json()["prefs"]["due.hidden_sources"] == kinds

    web = _src("prefs.ts")
    keep = _part(web, "export async function setPrefs(", "\n}\n")
    assert "t.prefs = r.prefs;" in keep and "S.cfg.ui = r.prefs;" in keep
    show = _part(web, "const showTicks = (t: typeof S.prefTarget) => ", "\n});\n")
    assert '$$<HTMLInputElement>("input[data-pref][data-listv]").forEach(c => {' in show
    assert 'c.checked = ((t ? t.prefs[k] ?? PREF_DEFAULTS[k] : pref(k)) as string[]).includes(c.dataset.listv ?? "");' in show
    save = _part(web, 'document.addEventListener("change", e => {', "\n});")
    # once the last save in line is through, whichever way it went; not while another tick is waiting, and not in somebody else's form
    assert "finally { if (turn === turns && !ticked.size && (S.prefTarget ?? null) === whose) showTicks(whose); }" in save
    assert save.index("if (!changed.size) return;") < save.index("const turn = ++turns;") < save.index("await inTurn(async () => {") < save.index("finally {")
