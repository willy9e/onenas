"""Fixes to the web app's menu, settings, home, options and add-on pages. The web app has no tests of its own, so
what only a browser runs is pinned here by reading its source (as test_fixes_w2.py does), and whatever it leans on
at the NAS is run for real."""
import pathlib
import json
import os
import re

import pytest

from conftest import ROOT, TEST_PASSWORD, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _pages():
    """Every .ts and .svelte file of the app's page, also in folders below src, by the name _src() takes. A sweep that finds
    few of them is looking in the wrong place, and would find nothing wrong."""
    web = pathlib.Path(ROOT, "app", "web", "src")
    names = sorted(p.relative_to(web).as_posix() for x in ("*.ts", "*.svelte") for p in web.rglob(x))
    assert len(names) >= 75, f"only {len(names)} files under {web}"
    return names


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


def _signin(name):
    from fastapi.testclient import TestClient
    from nasby import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _people(cl):
    """An account of each kind that isn't the owner's: one that looks, one that files, and each of the two kept to a folder."""
    kinds = {"Vera": ("viewer", ""), "Ed": ("editor", ""), "Lim": ("viewer", "Docs"), "Edlim": ("editor", "Docs")}
    for name, (role, folders) in kinds.items():
        assert cl.post("/api/accounts", json={"name": name, "role": role, "folders": folders, "password": OTHER}).status_code == 200
    return {name: _signin(name) for name in kinds}


def _file(rel, body=b"x", **cols):
    from nasby import config, db
    full = os.path.join(config.DATA_ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(body)
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", len(body), *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) "
                         "ON CONFLICT (path) DO UPDATE SET status = 'done' RETURNING id", vals).fetchone()["id"]


# ---------------------------------------------------------------- the phone's tab bar, and More
def test_mores_menu_has_every_page_the_tab_bar_leaves_out(cl):
    """On a phone the menu is four tabs and More. More went by a list of its own without Search, Ask, Browse, Scan
    and Review: Scan was nowhere to be found, nor was any of the others once it was taken out of the bar."""
    # the usual four leave Scan out, and a choice of tabs may leave out any of the rest
    assert cl.get("/api/prefs").json()["prefs"]["menu.tabs"] == ["search", "ask", "browse", "review"]
    assert cl.put("/api/prefs", json={"menu.tabs": ["home", "photos", "music", "deadlines"]}).status_code == 200
    web = _src("router.ts")
    assert "CORE_MORE" not in web
    # More is what is left of the account's own menu (navItems: nothing hidden, locked off or not for this account), and
    # Search, which the menu itself doesn't list
    more = _part(web, "export function moreGroups() {", "\n}\n")
    assert 'n[0] === "search" && mayOpen("search")' in more and "menuGroups([...find, ...navItems()].filter(i => !tabs.has(i[0])))" in more
    assert "tabs = new Set(barTabs().map(t => t[0]))" in more                    # the bar as it is drawn, with its free places given out
    assert "href: hrefOf(r)" in more                                            # Browse opens in its start folder from here too
    nav = _part(web, "export function renderNav(", "\n}\n")
    # one tab is lit: the page's own, or the item it shares, and More for all else but what the gear opens
    assert "const mine = barTabs()," in nav
    assert '[route, cur].find(r => mine.some(t => t[0] === r)) ?? (["settings", "setup", "me", ...SETUP_PAGES].includes(route) ? "" : "more")' in nav
    menu = _part(_src("events.ts"), "  moreMenu: () => {", "\n  },")
    assert "moreGroups().map(g =>" in menu and '<a href="${esc(i.href)}">' in menu


# ---------------------------------------------------------------- the add-ons' buttons in a file's details
def test_an_account_kept_to_folders_only_reads_in_the_document_editor(tmp_path, monkeypatch):
    """Such an account can only search, browse and open files. An editor kept to folders was given an editing session
    all the same, and "Open in editor" stood in the details of its files though the page behind it sent it to Browse."""
    from nasby import config
    reset_db()
    monkeypatch.setenv("STATE_DIR", str(tmp_path))           # the add-on keeps its secret there
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path / "nas"))      # or the two files below stay where the next tests look
    who = _people(client(addons=("docedit",)))
    doc, elsewhere = _file("Docs/plan.docx", b"PK"), _file("Other/plan.docx", b"PK")

    def opened(name):
        o = who[name].get(f"/api/docedit/config/{doc}").json()
        assert o["config"]["document"]["permissions"]["edit"] == o["editable"]
        return o["editable"], o["config"]["editorConfig"]["mode"]
    assert opened("Edlim") == (False, "view")
    assert opened("Lim") == opened("Vera") == (False, "view")
    assert opened("Ed") == (True, "edit")                    # an editor of the whole NAS edits, as before
    assert who["Edlim"].get(f"/api/docedit/config/{elsewhere}").status_code == 404
    assert who["Edlim"].post(f"/api/docedit/convert/{doc}").status_code == 403
    # The web: an add-on's buttons are for whoever can open its pages, which nobody kept to folders can (mayOpen)
    drawer = _part(_src("addons.ts"), "export const addonDrawer = ", ".join(\"\");")
    assert 'role === "owner" || (role && x.roles?.[role]?.length)' in drawer
    assert "${addonDrawer(it, addonRole())}" in _src("preview.ts")


# ---------------------------------------------------------------- Settings → Menu and Settings → Pages
def test_a_save_from_the_menu_page_leaves_the_pages_page_alone():
    """A change on Settings → Menu that is still being saved when Pages is opened drew that page again as well:
    without its box for locking sensitive photos, and over whatever was being typed there."""
    form = _src("menu-settings.ts")
    redraw = _part(form, "async function redraw() {", "\n}")
    assert "ws-pages" not in redraw and 'drawPart("menu", menuHTML);' in redraw and "wireDrag();" in redraw
    # everything that draws it again is on the Menu page, so nothing on Pages waits for it
    assert 'el.dataset.pref && el.closest("#ws-menu")' in form
    assert "pages: () => pagesWrapHTML(pagesHTML() + lockSensitiveHTML())" in _src("settings.ts")


def test_an_option_that_couldnt_be_saved_isnt_left_on_the_page(cl):
    """An owner's lock that couldn't be saved goes back to what holds. The option beside it didn't: "Hide them everywhere" stayed chosen
    for someone's sensitive photos though nothing was saved, and Settings -> Menu showed the old headings while the new ones were being saved."""
    kid = cl.post("/api/accounts", json={"name": "Kid", "role": "viewer", "password": OTHER}).json()["id"]
    # of what changed in one moment, nothing is saved when one of it is refused: all of those boxes have to show what holds
    for url, body in (("/api/prefs", lambda p: p), (f"/api/accounts/{kid}/prefs", lambda p: {"prefs": p})):
        assert cl.put(url, json=body({"photos.sensitive": "hide", "ui.currency": "dollars"})).status_code == 400
        assert cl.get(url).json()["prefs"]["photos.sensitive"] == "blur"
    web, form = _src("prefs.ts"), _src("menu-settings.ts")
    save, back = _part(web, 'document.addEventListener("change", e => {', "\n});"), _part(web, "function putBack(", "\n}\n")
    assert 'catch (e) { boxes.forEach(b => putBack(b, patch[b.dataset.pref ?? ""], whose)); throw e; }' in save
    assert "if (JSON.stringify(valueOf(box)) !== JSON.stringify(refused)) return;" in back        # another choice made since is saved next, and stays
    assert "v = t ? t.prefs[k] ?? PREF_DEFAULTS[k] : pref(k);" in back
    # tick lists, a tick box on its own, a choice; what was typed stays, to be put right
    assert "c.checked = (v as string[]).includes(" in back and "box.checked = v === true;" in back and 'box.tagName === "SELECT") box.value = String(v);' in back
    # one save after the other: the form is drawn again once the change is through, not 0.4 s after it was made, and "Back to
    # the defaults" comes after a change that is still being saved, for the account it was pressed for
    assert "await inTurn(async () => {" in save and "setTimeout(() => guard(() => inTurn(redraw)), 400);" in form
    again = _part(web, "  prefReset: el => guard(async () => {", "\n  }),")
    assert again.index("t = S.prefTarget ?? null;") < again.index("await inTurn(async () => { await setPrefs(patch as Partial<PrefValues>, t); });")


# ---------------------------------------------------------------- a page that's left while it loads
def _views():
    """Every function that draws a page, or a part of one, once the NAS has answered: its file and its lines."""
    found = {}
    for name in _pages():
        for m in re.finditer(r"^(?:export )?async function (view\w+|load(?:Results|Facets|PhotoStrip|PictureStrip))\(.*?^}",
                             _src(name), re.S | re.M):
            found[m[1]] = (name, m[0].splitlines())
    return found


def test_a_page_left_while_it_loads_isnt_drawn_over_the_next_one():
    """Going on to another page before the first one's answers were in, the first was drawn all the same, over the one
    opened since, and stayed there: Home under the Map's address, one folder under another's name (where files dropped
    on it then went), an earlier search's files under the words of the next. Hardly any page asked whether it was still the one open."""
    draws, late = re.compile(r'(?:view\(\)|\$\("#\w+"\))\.innerHTML =|^\s+draw\(\)'), []
    asks = re.compile(r'if \(!here\(\)\) return|if \(here\(\)\)|if \(!await addFile\(id\)\) return|parseHash\(\)\.route !== "tasks"\) return')
    views = _views()
    assert len(views) >= 40, len(views)     # 48 today: a page that moves to Svelte leaves this and gets its own test in a browser
    for name, (file, lines) in views.items():
        asked = True
        for line in lines:
            if draws.search(line) and not asks.search(line) and (not asked or "await " in line):
                late.append(f"{file} {name}")
                break
            asked = bool(asks.search(line)) or (asked and "await " not in line)
    assert late == []
    assert "if (!here()) return false;" in _part(_src("pdf.ts"), "async function addFile(", "\n}")     # one PDF's pages aren't put with another's


def test_a_page_asks_under_the_name_the_menu_opens_it_by():
    """A page that asked under another name than its own would never be drawn at all."""
    web = _src("router.ts")
    table, routes, asks = _part(web, "const pages:", "\n"), {}, {}
    for route, fn in re.findall(r"(\w+): (?:\(p: Params\) => )?(view\w+)", table):
        routes.setdefault(fn, set()).add(route)
    parts = {"viewAlbum": "viewAlbums", "viewPerson": "viewPeople", "viewOne": "viewLibrary", "viewLocked": "viewBrowse",
             "viewReviewHistory": "viewReview", "viewSettingsGroup": "viewSettings", "loadResults": "viewSearch",
             "loadFacets": "viewSearch", "loadPhotoStrip": "viewSearch", "loadPictureStrip": "viewSearch"}
    for name, (_, lines) in _views().items():
        for names in re.findall(r"onPage\(([^)]*)\)", "\n".join(lines)):
            asks.setdefault(parts.get(name, name), set()).update(re.findall(r'"(\w+)"', names))
    assert len(asks) > 30
    assert asks == {fn: routes[fn] for fn in asks}
    # render() says which page it opens before that page starts to load, and does nothing more for one that was left
    draw = _part(web, "export async function render() {", "\n}\n")
    at = [draw.index(x) for x in ("opening(name);", "await guard(() => fn(params, rest));", "if (!here())", "addOptsButton(route);", "openPreview(")]
    assert at == sorted(at)


def test_a_film_or_a_book_from_the_library_doesnt_open_over_the_page_opened_since():
    """The Library asks the NAS where a film or a book was left before it opens it. Where two groups' work met, that first wait
    wasn't watched: leave the page during it, and the film or the book opened over the next one. (A recording plays on below
    every page, so listening needs nothing.)"""
    lib = _src("library.ts")

    def in_turn(part, *lines):               # noted before the wait, and asked after it, before anything is opened
        at = [part.index(x) for x in lines]
        assert at == sorted(at), lines
    in_turn(_part(lib, "export async function playVideo(", "\n}\n"), 'here = sameAddress("over");', 'await ask("movies")', "if (!here()) return;", "await openPlayer(")
    in_turn(_part(lib, "async function read(", "\n}\n"), 'here = sameAddress("over"),', "await api", "if (!here()) return;", "return openReader(")
    assert "sameAddress" in _part(lib, "import { onPage,", "\n")


def test_what_a_button_brings_late_isnt_put_over_the_page_opened_since():
    """A page drew itself again once what it had been asked to save was saved, and a film or a book opened once it had been read
    in, whatever page was open by then: Scan under the Trash's address, one album or PDF form over another, a film that started
    to play a page further on. (Tried in a browser, with an answer that took a second.) The page's name isn't enough to go by
    there: another album is a page of the same name."""
    assert 'export const sameAddress = (over?: "over") => { const at = !over && before && stillBefore() ? before.address : location.hash; return () => location.hash === at; };' in _src("state.ts")

    def in_turn(part, *lines):               # noted before the wait, and asked after it, before anything is drawn
        at = [part.index(x) for x in lines]
        assert at == sorted(at), lines
    in_turn(_part(_src("form.ts"), "  formSave:", "\n} satisfies"), "here = sameAddress();", '"/api/pdf/fill"', "if (D === d && here()) draw();",
            "if (!here()) return;", "await viewForm({}", "draw(); }", "if (here()) openPreview(r.id);")
    pdf = _src("pdf.ts")
    in_turn(_part(pdf, "  pdSave:", "  pdReplace:"), 'here = onPage("pdf")', "await saved(", "if (here()) { changed = false; redraw(); }")
    in_turn(_part(pdf, "  pdReplace:", "  pdSplit:"), "here = sameAddress()", "await saved(", "if (here()) { changed = false; await viewPdf({}, String(id)); }")
    # the pages just saved are gone from Scan, also when it was left and opened again meanwhile
    in_turn(_part(_src("scan.ts"), "async function saveScan(", "\n}\n"), '"/api/capture/save"', "S.scan = null;", 'if (onPage("scan")()) viewScan();')
    browse = _src("browse.ts")
    in_turn(_part(browse, "export async function uploadFiles(", "\n}\n"), "here = sameAddress();", "await fetch(", "if (here()) render();")
    in_turn(_part(browse, "export async function viewLocked(", "\n}\n"), 'here = onPage("browse");', '"/api/locked/open"', "if (here()) viewLocked(path);")
    in_turn(_part(_src("player.ts"), "export async function openPlayer(", "\n}\n"), 'here = sameAddress("over"), info = await api', "if (!here()) return;", "draw();")
    reader = _src("reader.ts")
    for kind in ("epub", "pages"):
        in_turn(_part(reader, f"async function {kind}(", "\n}\n"), 'here = sameAddress("over"),', "await api", "if (!here()) return;", "shell(title")
    in_turn(_part(reader, "export async function openReader(", "\n}\n"), "await pages(", "if (!R) return;", '$("#rdx").onclick')
    for file, view, acts in (("albums.ts", "viewAlbum", ("albumRemove", "albumRename", "albumShare")), ("people.ts", "viewPerson", ("personName", "personHide"))):
        src = _src(file)
        still = 'const at = parseHash(); if (at.route === "albums" && at.rest === String(id))' if view == "viewAlbum" else "if (parseHash().rest === String(id))"
        assert f"const again = (id: number) => {{ {still} {view}(id); }};" in src
        for act in acts:
            assert re.search(rf"^  {act}: el => guard\(async \(\) => {{(?:(?!^  \w+: ).)*?; again\((?:id|Number\(el\.dataset\.id\))\);", src, re.S | re.M), act


def test_a_button_doesnt_take_you_off_the_page_opened_since():
    """A new album or playlist opens once it's made, and the list once one is deleted, or two people are put together. With another page
    opened before the NAS had done it, that one was left again for Albums, Music or People. (Tried in a browser.)"""
    goes, found = re.compile(r"location\.hash = |(?<![\w.])go\("), []
    for name in _pages():
        acts = _src(name).partition("export const actions")[2]
        parts = re.findall(r"^  \w+: .*?(?=^  \w+: |^})", acts, re.S | re.M)
        for act in parts + ([_part(_src(name), "export async function saveSmart(", "\n}\n")] if name == "albums.ts" else []):
            after = act.partition("await api")[2]
            for m in goes.finditer(after):
                found.append(name)
                assert after[:m.start()].endswith("if (here()) "), (name, act[:60])
    assert set(found) >= {"albums.ts", "music.ts", "people.ts", "security.ts"} and len(found) >= 10


def test_pages_turned_in_a_pdf_stay_when_the_page_is_drawn_again():
    """A folder was being moved, which can take minutes, and pages of a PDF were turned meanwhile. When the move was done the page that
    was open was drawn again, from the file: what had been done to its pages was gone. (Tried in a browser.)"""
    pdf = _src("pdf.ts")
    part = _part(pdf, "export async function viewPdf(", "\n}\n")
    at = [part.index(x) for x in ('if (changed && opened === rest && $maybe(".pdgrid")) { redraw(); return; }', 'opened = ""; files = []; pages = [];',
                                  "if (!await addFile(id)) return;", 'opened = rest ?? ""; draw();')]       # never with a list that's only half read
    assert at == sorted(at)
    assert "from \"./router\"" in _src("browse.ts") and "render(); })," in _part(_src("browse.ts"), "  fsMoveFolder:", "  fsMoveSel:")
    # from the file itself it's read anew: that's how it's opened again when the NAS won't save it because it has changed
    assert 'pdOpen: el => { closePreview(); opened = ""; go("pdf", {}, el.dataset.id ?? ""); },' in pdf


def test_whats_typed_in_a_files_details_is_saved_to_that_file():
    """With one file's category still being saved, another file was opened. The late answer to the save made the first one the
    open file again, under the details of the second, and the summary typed there went to the first. (Tried in a browser.)"""
    web = _src("preview.ts")
    save = _part(web, "export async function saveItem(", "\n}\n")
    assert "if (S.current?.id === it.id) S.current = it;" in save and "if (reopen && stillOpen(it.id)) {" in save
    # a file's details don't open over a page, or another file, that was opened while they were on their way
    opened = _part(web, "export async function openPreview(", "\n}\n")
    assert "const n = ++asked, it = await api" in opened and opened.index("if (n !== asked) return;") < opened.index("S.current = it;")
    assert web.count("S.current = ") == 2
    assert "export function closePreview() { asked++;" in web                 # they're closed when a page is left (main.ts)
    # nor do they open again by themselves, once something was done to the file, when they were closed meanwhile
    assert 'export const stillOpen = (id: number) => $("#pv").classList.contains("open") && S.current?.id === id && (coming ?? id) === id;' in web
    for part in (_part(web, "async function openLocked(", "\n}\n"), _part(web, "  pdfSkip:", "\n"), _part(web, "  searchable:", "\n"),
                 _part(web, "  restoreOrig:", "  markSensitive:"), _part(_src("safety.ts"), "  verRestore:", "  intgRestore:")):
        assert "if (stillOpen(id)) await openPreview(id);" in part and part.count("openPreview(") == 1


def test_what_comes_late_for_one_file_isnt_shown_in_another_ones_details():
    """A file's earlier versions, and a reminder just added or taken off, came into the details of the file opened since. Put back,
    there, put back the first file's version. (Tried in a browser.)"""
    show = _part(_src("safety.ts"), "  verShow:", "\n  }),")
    at = [show.index(x) for x in ("await api<FileVersion[]>", "if (!stillOpen(id)) return;", '$("#pvver").innerHTML = ')]
    assert at == sorted(at)
    assert 'const b = stillOpen(id) ? $maybe("#pvrem") : null; if (b) b.innerHTML = await remindersHTML(id, ends);' in _src("automations.ts")
    # what the details ask for by themselves goes in the place that was drawn for it, if that's still on the page
    opened = _part(_src("preview.ts"), "export async function openPreview(", "\n}\n")
    assert all(f"{place}.isConnected" in opened for place in ("rem", "pf", "fw"))
    # one that's renamed or put in the Trash closes its own details, not those of the file opened meanwhile
    for button, after in (("fsRenameItem", "fsRenameFolder"), ("fsTrashItem", "fsTrashSel")):
        part = _part(_src("browse.ts"), f"  {button}:", f"  {after}:")
        assert "if (stillOpen(id)) closePreview();" in part and part.count("closePreview(") == 1


def test_what_lies_over_a_page_goes_when_another_one_opens():
    """Back is how a box is closed on a phone. It opened the page before and left the box lying on top of that one: Add a
    phone, a folder to pick, the photo on the screen, a page's own options. (Tried in a browser: thirteen of thirteen stayed.)"""
    main = _src("main.ts")
    opened = _part(main, 'window.addEventListener("hashchange"', "\n")
    assert "closeBoxes();" in opened and opened.index("closeBoxes();") < opened.index("render();")
    boxes = _part(main, "function closeBoxes()", "\n}\n")
    # Pressed before it's taken away: a question gets its answer that way, the palette's search ends, and what the box
    # itself listened to on the page (Escape, the arrows) goes with it
    assert '$$(".modal-bg:not([data-once])").forEach(b => { b.click(); b.remove(); });' in boxes
    ask, photo = _part(_src("security.ts"), "export function askPassword", "\n}\n"), _src("viewer.ts")
    assert "bg.onclick = e => { if (e.target === bg ||" in ask and 'document.removeEventListener("keydown", key, true); bg.remove(); res(pw);' in ask
    # The photo on the screen takes itself away (viewer.ts), with what it listened to
    assert "const onHash = () => teardown(false);" in photo and 'addEventListener("hashchange", onHash);' in photo
    assert 'removeEventListener("keydown", keys, true);' in photo and "box.remove();" in photo
    for other in (".optpop", "#vtip", ".themepop"):          # a page's options, a chart's number under the finger, the colors
        assert f'$maybe("{other}")' in boxes
    # What is shown only now isn't lost by it: the recovery codes, and the key a phone sends with
    codes, phone = _part(_src("security.ts"), "export function showCodes", "\n}\n"), _part(_src("phone.ts"), "  phNew:", "  phDel:")
    assert "They won't be shown again" in codes and 'bg.dataset.once = "";' in codes
    assert "The key is shown only now." in _src("phone.ts") and 'bg.dataset.once = ""; $(".modal", bg).innerHTML = stepsHTML(r.url, r.key);' in phone


def test_a_box_thats_still_on_its_way_doesnt_open_over_the_next_page():
    """Some boxes ask the NAS something first: the folders to pick from, the albums, the accounts. Left before the answer was in,
    the page took nothing away, and the box opened over the next one. (Tried in a browser: the folders, the albums, the playlists
    and the calendar's link.)"""
    for file, start, end, asks, box in (
            ("browse.ts", "export async function pickFolder(", "\n}\n", 'await api<FolderEntry[] | { folders?: FolderEntry[] }>("/api/folders', "if (!here()) return null;"),
            ("albums.ts", "function pickUsers(", "\n}\n", "return users().then(us => ", "!here() ? null : new Promise("),
            ("albums.ts", "export async function addToAlbum(", "\n}\n", '"/api/albums"', "if (!here()) return;"),
            ("music.ts", "export function pickPlaylist(", "\n}\n", '"/api/music/playlists"', "if (!here()) return;"),
            ("connections.ts", "  calSub:", "\n  }),\n", '"/api/connections"', "if (!here()) return;"),
            ("accounts-page.ts", "  me2fa:", "\n  }),\n", '"/api/me/2fa/start"', "if (!here()) return;")):
        part = _part(_src(file), start, end)
        at = [part.index(x) for x in ('const here = sameAddress("over")', asks, box, 'ask(' if start == "  me2fa:" else 'bg.className = "modal-bg"')]
        assert at == sorted(at), start
    # The other way round for the key a phone sends with: made once it's asked for, and never shown again, so its box is brought back
    phone = _part(_src("phone.ts"), "  phNew:", "  phDel:")
    assert "stepsHTML(r.url, r.key); document.body.appendChild(bg);" in phone


# ---------------------------------------------------------------- options changed in two places
def test_two_devices_that_save_in_one_moment_both_keep_their_change(cl, monkeypatch):
    """An account's options are one row: read, changed and written back. Of two saves in the same moment, from the phone
    and the desk, the second wrote back what it had read before the first was in, and the first was gone."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from conftest import TEST_PASSWORD
    from nasby import api, auth, prefs
    kid = cl.post("/api/accounts", json={"name": "Kid", "role": "viewer", "password": OTHER}).json()["id"]
    url, k = f"/api/accounts/{kid}/prefs", _signin("Kid")
    auth.reset_limits()
    phone = TestClient(api.app)                                  # the owner, in another browser
    assert phone.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    load, row = prefs._load, []

    def slowly(c, who):
        got = load(c, who)
        if who in row:
            time.sleep(0.15)                                     # so that the other save has read the same by now
        return got
    monkeypatch.setattr(prefs, "_load", slowly)

    def at_once(who, *saves):
        row[:] = [who]
        with ThreadPoolExecutor(len(saves)) as ex:
            assert [f.result().status_code for f in [ex.submit(s) for s in saves]] == [200] * len(saves)
    # one's own: the first options this account ever saves, and then over some that are there
    at_once("owner", lambda: cl.put("/api/prefs", json={"menu.hidden": ["map"]}), lambda: phone.put("/api/prefs", json={"ui.text": "large"}))
    got = cl.get("/api/prefs").json()["prefs"]
    assert (got["menu.hidden"], got["ui.text"]) == (["map"], "large")
    # a section put back to the defaults, while something else is changed
    at_once("owner", lambda: cl.delete("/api/prefs?section=ui"), lambda: phone.put("/api/prefs", json={"search.sort": "newest"}))
    got = cl.get("/api/prefs").json()["prefs"]
    assert (got["menu.hidden"], got["ui.text"], got["search.sort"]) == (["map"], "normal", "newest")
    # an account's, by itself and by the owner
    at_once(f"user:{kid}", lambda: k.put("/api/prefs", json={"ui.text": "small"}), lambda: cl.put(url, json={"prefs": {"menu.start": "photos"}}))
    got = k.get("/api/prefs").json()["prefs"]
    assert (got["ui.text"], got["menu.start"]) == ("small", "photos")
    # and the owner's locks on it, which are a row of their own
    at_once(f"lock:user:{kid}", lambda: cl.put(url, json={"locked": {"menu.hidden": ["map"]}}),
            lambda: phone.put(url, json={"locked": {"photos.sensitive": "hide"}}))
    assert cl.get(url).json()["locked"] == {"menu.hidden": ["map"], "photos.sensitive": "hide"}


def test_a_change_to_the_menu_starts_from_the_list_as_it_is_now():
    """Hidden pages, groups, the order, the phone's tabs and the folded headings are each one list, saved whole. It was
    made from what this page had read when it was opened, so with the menu open in two places the later change undid
    the earlier one, and of two quick ones in the same place only the second was kept."""
    form = _src("menu-settings.ts")
    change = _part(form, "function changeList<", "\n}\n")
    # read again just before, one after the other, and only what was touched is changed in it
    assert "return inTurn(async () => {" in change
    assert change.index("await api<PrefsReply>(") < change.index("await setPrefs({ [k]: change(r.prefs[k], r.locked) }")
    # drawn again when it doesn't show what is there: something else had changed too, or it couldn't be saved
    assert "let stale = true;" in change and "finally { if (stale) await redraw(); }" in change
    assert change.index("await setPrefs(") < change.index("stale = again || JSON.stringify(r.prefs) !== shown;")
    for k in ("menu.hidden", "menu.group_of", "menu.tabs", "menu.order"):
        assert f'changeList("{k}", ' in form, k
        assert f'await setPrefs({{ "{k}":' not in form, k
    # Back to the usual menu waits for a tick made just before it, and is about the account whose form it was pressed in: that
    # one may have been left by the time it's saved, and the owner's own menu was put back to the usual one in its stead
    usual = _part(form, "  menuDefaults: () => guard(async () => {", "\n  }),")
    assert usual.index("if (!confirm(") < usual.index("const t = S.prefTarget ?? null;") < usual.index('await inTurn(() => setPrefs({ "menu.order": [], ')
    assert '"addons.group": true }, t));' in usual
    assert "function lockSave(save: () => Promise<void>) { guard(() => inTurn(save)); }" in form           # the owner's locks wait in the same line
    turn = _part(_src("prefs.ts"), "export const inTurn = ", "\n")
    assert "saves.then(save)" in turn and "saves = p.catch(() => {})" in turn       # one that fails doesn't hold up the next
    fold = _part(_src("main.ts"), "  navGroup: el => guard(async () => {", "\n  }),")
    assert "inTurn(async () => {" in fold and '(await api<{ prefs: PrefValues }>("/api/prefs")).prefs["menu.collapsed"]' in fold
    # Coming up's reminder times are one list as well: of two set one right after the other only the second was kept, though the page showed both
    leads = _part(_src("deadlines.ts"), 'document.addEventListener("change", e => {', "\n});")
    at = [leads.index(x) for x in ("const days = ", "await inTurn(async () => {", '(await api<{ prefs: PrefValues }>("/api/prefs")).prefs["due.leads"]', 'await setPrefs({ "due.leads": leads }, null);')]
    assert at == sorted(at) and 'pref("due.leads")' not in leads


# ---------------------------------------------------------------- another account's menu, set up by the owner
def test_someone_elses_menu_offers_only_what_their_account_can_open(cl):
    """The owner setting up a viewer's menu was offered every page there is: Review or Settings' own pages as a phone tab,
    Status as the page to start on. The tab then didn't show for that account, and the start page landed it on Home."""
    people = _people(cl)
    # what the form goes by: each account's switches, and the folders one is kept to, as the list of accounts says
    kinds = {a["name"]: (a["level"], "organize" in a["rights"], a["folders"]) for a in cl.get("/api/accounts").json()}
    assert kinds == {"Vera": ("viewer", False, []), "Ed": ("editor", True, []), "Lim": ("viewer", False, ["Docs"]), "Edlim": ("viewer", False, ["Docs"])}
    assert people["Vera"].get("/api/tasks").status_code == 403 and people["Lim"].get("/api/deadlines").status_code == 403
    web, form = _src("router.ts"), _src("menu-settings.ts")
    # one rule for what a kind of account can open, asked for whoever is signed in and for the account being set up
    rule = _part(web, "export const opens = ", "\n};")
    assert "if (SWITCHED[r]) return SWITCHED[r].every(x => who.rights.includes(x))" in rule and "(limited(who) ? PAGES : FULL_PAGES).includes(r)" in rule
    assert "export const mayOpen = (r: string) => opens(S.cfg.me ?? EVERYTHING, r);" in web
    # nor a page that's the owner's alone (Assistants), which an Admin can't open either
    assert "if (OWNER_PAGES.includes(r)) return !!who.owner;" in rule and rule.index("OWNER_PAGES") < rule.index("who.admin")
    kind = _part(form, "const formWho = (): Who => {", "\n};")
    assert 'owner: "owner" in a && !!a.owner' in kind
    assert "(S.accts ?? []).find(x => x.id === t.id) : S.cfg.me;" in kind and "rights: a.rights, folders: a.folders" in kind
    assert "navAll().filter(n => opens(who, n[0]))" in _part(form, "const pages = () =>", "\n")
    assert "S.prefTarget ? navAll()" not in form
    # and what means nothing to such an account is left out of the form, whoever looks at it
    menu = _part(form, "export function menuHTML() {", "\n}\n")
    assert "less = !formWho().admin" in menu and "runsIt()" not in menu
    # a tab or a start page that's already saved and isn't theirs is still shown for what it is, until another is picked
    assert "(has(a[0]) || a[0] === start)" in menu and '"not for this account"' in menu


# ---------------------------------------------------------------- saved searches, for whoever can't save one
def test_saving_a_search_is_offered_only_to_whoever_the_nas_lets(cl):
    """A viewer saw Save on the results, typed a name, and was told "Your account can't do that". The bell and the ×
    beside the saved searches were shown to them too and refused the same way, and an account kept to folders was told to
    save a search though it can't even read them."""
    who = _people(cl)
    s = who["Ed"].post("/api/saved", json={"name": "Leases", "params": {"q": "lease"}})
    assert s.status_code == 200
    one = f"/api/saved/{s.json()['id']}"
    assert [x["name"] for x in who["Vera"].get("/api/saved").json()] == ["Leases"]          # a viewer runs what the others saved
    for name in ("Vera", "Lim", "Edlim"):
        assert who[name].post("/api/saved", json={"name": "Mine", "params": {"q": "x"}}).status_code == 403
        assert who[name].put(one + "/watch", json={"on": True}).status_code == 403 and who[name].delete(one).status_code == 403
    assert who["Lim"].get("/api/saved").status_code == who["Edlim"].get("/api/saved").status_code == 403
    assert "export const canAll = (right: Right) => can(right) && !limited();" in _src("router.ts")
    # the results page's Save
    assert '${canAll("organize") ? pageRow("saveSearch",' in _src("search.ts")
    # the menu's list: run by everyone who can read it, changed by who may
    saved = _part(_src("router.ts"), "export function renderSaved() {", "\n}\n")
    assert 'off = where === "hide" || limited()' in saved and saved.count('classList.toggle("hidden", off)') == 2
    row = next(x for x in saved.splitlines() if 'data-act="runSaved"' in x)
    assert row.index('${can("organize") ? `<button') < row.index('data-act="watchSaved"') < row.index('data-act="delSaved"')
    assert 'where = S.saved.length ? pref("menu.saved") : "hide"' in saved       # with none there's no heading over nothing
    # and More on a phone, which isn't there for an account with nothing in it (all its pages have a tab, and it has no saved searches)
    assert '${S.saved.length ? `<h3>Saved searches</h3>' in _part(_src("events.ts"), "  moreMenu: () => {", "\n  },")
    assert 'moreGroups().length || S.saved.length ? [["more", "More", "more"]] : []' in _part(_src("router.ts"), "export function renderNav(", "\n}\n")


def test_commands_and_buttons_are_only_offered_to_whom_the_nas_lets(cl):
    """The list of commands (Cmd+K) offered every account the owner's: Back up now, Check for updates, each page of Settings. A
    viewer chose one and read "Your account can't do that", or stood on Home. Coming up's calendar link and Music's "Find where
    music belongs" were there for everybody too, and the buttons that change a playlist for whoever can only look."""
    who = _people(cl)
    for name, t in who.items():
        for method, path in (("GET", "connections"), ("POST", "music/organize"), ("POST", "scan"), ("POST", "backups/run"), ("POST", "updates/check"), ("GET", "settings")):
            assert t.request(method, f"/api/{path}").status_code == 403, (name, path)
        assert t.post("/api/music/playlists", json={"name": "Mine"}).status_code == (200 if name == "Ed" else 403)
    pal = _src("palette.ts")
    acts = _part(pal, "export const ACTIONS: ", "\n];")
    owner = "() => runsIt()"
    for start, when in (('["Back up Nasby now"', owner), ('["Look for new files now"', owner), ('["Drives & folders"', owner), ('["Rename files in bulk', '() => can("organize")'),
                        ('["Review decisions (undo)"', '() => mayOpen("review")'), ('["Clean up old files"', '() => mayOpen("cleanup")'), ('["Import from ', '() => mayOpen("import")'),
                        ('["Apps: ', '() => mayOpen("apps")'), ('["What changed', '() => mayOpen("changes")')):
        line = next(x.strip() for x in acts.splitlines() if x.strip().startswith(start))
        assert line.endswith(f", {when}],"), line
    assert _part(acts, '["Check for updates"', '["Look for').strip().endswith(f", {owner}],")
    items = _part(pal, "export function paletteItems(", "\n}\n")
    assert "if (runsIt()) groups().forEach(" in items and 'if (["owner", "editor"].includes(addonRole() ?? "")) addonPalette().forEach(' in items      # an add-on's commands all make something
    assert 'if (hasAddon("ai") && mayOpen("ask"))' in items
    due, music = _src("deadlines.ts"), _src("music.ts")
    assert '${runsIt() ? `<button class="sm" data-act="calSub">' in due and due.count('data-act="calSub"') == 1
    assert 'runsIt() ? pageRow("muOrganize",' in music and music.count('"muOrganize"') == 1
    for a, asks in (("plRename", '${canAll("organize") ? `'), ("plDelete", '${canAll("organize") ? `'), ("plNew", '${canAll("organize") ? `'),
                    ("plMove", '${!canAll("organize") ? "" : inPl ? `'), ("plRemove", '${!canAll("organize") ? "" : inPl ? `'), ("plAdd", '${!canAll("organize") ? "" : inPl ? `')):
        at = music.index(f'data-act="{a}"')
        assert 0 < at - music.rindex(asks, 0, at) < 700 and "` : \"\"}" not in music[music.rindex(asks, 0, at):at], a


def test_a_rule_is_only_offered_to_the_owner(cl):
    """Review had "Make a rule" beside every suggestion, and asked for one after a file was sent to another folder, also with
    an editor signed in. Rules are the owner's: an editor who wanted one read "Your account can't do that"."""
    who = _people(cl)
    assert who["Ed"].get("/api/suggestions").status_code == 200                     # the page is an editor's all the same
    for t in who.values():
        assert t.post("/api/suggestions/1/rule", json={}).status_code == 403
    review, tips = _src("review.ts"), _src("tips.ts")
    assert '${runsIt() && !s.folder ? `<button class="sm ghost" data-act="rvRule"' in review and review.count('data-act="rvRule"') == 1
    assert 'if (v === "approve" && runsIt() && !row?.dataset.found && dir(went) !== dir(to.dataset.orig ?? ""))' in review
    # and the line on top of the page, the first time, only tells the owner of it
    assert "make a rule" not in _part(tips, "const TIPS: ", "\n};") and "Nasby offers to make a rule" in _part(tips, "const OWNER_TIPS: ", " };\n")


# ---------------------------------------------------------------- today's date
def test_the_app_has_one_way_to_say_today():
    """Date boxes were filled in with toISOString(), which is the day in London: in the Americas in the evening that is
    tomorrow. Add-ons can take the day from the app (their "@core/dom") once it has it; the scan's name does already."""
    dom = _src("dom.ts")
    day = next(x for x in dom.splitlines() if x.startswith("export const localDay = "))
    assert "`${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`" in day
    assert "d = new Date()" in day and "ISOString" not in day
    assert 'p.replace("{date}", localDay())' in next(x for x in _src("prefs.ts").splitlines() if x.startswith("export const scanName"))
    assert "mods: { browse, deadlines, dom," in _src("main.ts")                     # what an add-on imports as "@core/dom"


# ---------------------------------------------------------------- Duplicates' options
def test_the_largest_copy_isnt_offered_and_reads_as_the_oldest(cl):
    """Copies are the same file, so they're all one size: with "The largest" chosen Nasby kept the oldest, and the button
    on the page said so. It isn't offered any more. Where it was chosen, or is by an iPhone app that still has it, it says
    what it does: the oldest."""
    from nasby import db
    vera = _people(cl)["Vera"]
    r = cl.put("/api/prefs", json={"dupes.keep": "largest"})
    assert r.status_code == 200 and r.json()["prefs"]["dupes.keep"] == "oldest"          # still accepted
    assert cl.get("/api/prefs").json()["prefs"]["dupes.keep"] == cl.get("/api/config").json()["ui"]["dupes.keep"] == "oldest"
    # one chosen before this: another account's, seen by the owner and by that account, and kept with the next change
    vid = next(a["id"] for a in cl.get("/api/accounts").json() if a["name"] == "Vera")
    with db.connect() as c:
        c.execute("INSERT INTO ui_prefs (who, prefs) VALUES (%s, %s)", (f"user:{vid}", json.dumps({"dupes.keep": "largest", "dupes.strict": "loose"})))
    assert cl.get(f"/api/accounts/{vid}/prefs").json()["prefs"]["dupes.keep"] == vera.get("/api/prefs").json()["prefs"]["dupes.keep"] == "oldest"
    r = cl.put(f"/api/accounts/{vid}/prefs", json={"prefs": {"dupes.strict": "strict"}}).json()["prefs"]
    assert r["dupes.keep"] == "oldest" and r["dupes.strict"] == "strict"
    assert vera.put("/api/prefs", json={"dupes.keep": "newest"}).json()["prefs"]["dupes.keep"] == "newest"
    # the other choices are as they were, and "the largest" is nowhere in the web app's words
    assert 'opts: [["organized", "The copy in a tidy folder"], ["oldest", "The oldest"], ["newest", "The newest"]] }' in _src("prefs.ts")
    label = next(x for x in _src("review.ts").splitlines() if x.startswith("const KEEP_LABEL"))
    assert "largest" not in label and all(f"{k}: " in label for k in ("organized", "oldest", "newest"))


# ---------------------------------------------------------------- the Trash, by its name
def test_the_trash_is_called_the_trash(cl, tmp_path, monkeypatch):
    """Duplicates' own page says where copies go. The activity log's line about it, and the question before an original
    PDF is put back, still gave the name of the folder on the disk: "_to_delete"."""
    from nasby import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    keep, extra = _file("Docs/deed.pdf", b"deed", hash="d" * 64), _file("Downloads/deed (1).pdf", b"deed", hash="d" * 64)
    assert cl.post("/api/duplicates/resolve", json={"keep_id": keep, "remove_ids": [extra]}).json() == {"moved": ["_to_delete/Downloads/deed (1).pdf"], "failed": []}
    assert cl.get("/api/activity").json()["rows"][0]["detail"] == "Moved 1 duplicate copy to the Trash"
    assert [n for n in _pages() if "_to_delete" in _src(n)] == ["trash.ts"]
    # where a file came from or went to is a path on the disk: the two pages that list those say it as the Trash's own page does
    assert cl.get("/api/moves").json()[0]["to_path"] == "_to_delete/Downloads/deed (1).pdf"
    assert 'export const pathText = (p: string) => p.replace(/^_to_delete(?=\\/|$)/, "Trash");' in _src("trash.ts")
    assert "for (const m of rows) { m.from_path = pathText(m.from_path); m.to_path = pathText(m.to_path); }" in _part(_src("status.ts"), "export async function viewHistory() {", "\n}\n")
    page = _part(_src("changes.ts"), "export async function viewChanges(", "\n}\n")
    for shown in ("folder", "x.folder", "e.path", "e.to_path"):
        assert f"esc(pathText({shown}))" in page, shown
    assert 'data-v="${esc(x.folder === "(top level)" ? "" : x.folder)}"' in page      # what is asked for is the folder's real name
    assert "The searchable copy goes to the Trash." in _src("preview.ts")


# ---------------------------------------------------------------- a file's details, for whoever can't change them
def test_a_files_details_are_boxes_only_for_whoever_may_change_them(cl, tmp_path, monkeypatch):
    """A viewer had a box for everything Nasby knows about a file, with Read with AI vision and Make searchable above
    them, and was refused whatever they typed or pressed. So was anyone kept to folders. An editor was refused the two
    buttons too, and Restore original: the NAS does those for the owner."""
    from nasby import config
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    who = _people(cl)
    fid = _file("Docs/policy.pdf", title="Policy")
    for name, t in who.items():
        assert t.get(f"/api/items/{fid}").json()["title"] == "Policy"                # all of them may look
        may = 200 if name == "Ed" else 403
        assert t.patch(f"/api/items/{fid}", json={"title": "Policy"}).status_code == may
        assert t.post("/api/items/bulk", json={"ids": [fid], "add_tags": ["home"]}).status_code == may
        row = t.post("/api/rename/preview", json={"ids": [fid], "pattern": "{title} x"}).json()["rows"][0]      # nothing is renamed by looking
        assert bool(row["error"]) == (name != "Ed")
        assert (t.post(f"/api/items/{fid}/versions/1/restore").status_code == 403) == (name != "Ed")
        for path in (f"items/{fid}/vision", f"items/{fid}/searchable", "conversions/1/restore"):
            assert t.post("/api/" + path).status_code == 403
    pv = _part(_src("preview.ts"), "export async function openPreview(", "\n}\n")
    assert 'const edit = can("organize", it.path);' in pv
    boxes = _part(pv, '${edit ? `<div class="details">', '` : it.summary ? `<p class="small">${esc(it.summary)}</p>` : ""}')
    for box in ('data-d="title"', 'data-d="doc_type"', 'data-d="correspondent"', 'data-d="amount"', 'data-d="doc_date"', 'data-d="expires"',
                'id="pvrem"', 'id="pvsum"', 'id="pvcat"', 'id="pvtag"', 'data-act="rmTag"'):
        assert box in boxes and pv.count(box) == 1, box
    assert '<div class="kv">\n        ${edit ? "" : knownRows(it)}' in pv      # everyone else reads the same things
    assert pv.index("if (!edit) return;") < min(pv.index(x) for x in ('$("#pvcat").onchange', '$("#pvsum")', '$("#pvtag").onkeydown'))
    known = _part(_src("preview.ts"), "const knownRows = ", '.join("");')
    assert all(f"it.{k}" in known for k in ("title", "doc_type", "correspondent", "amount", "doc_date", "expires", "category", "tags"))
    # the two in the file's menu are lines of it only where they run
    assert "vision: runsIt() && " in pv and "const searchable = runsIt() && " in pv
    line = next(x for x in pv.splitlines() if 'data-act="restoreOrig"' in x)
    assert "${runsIt() " in line[:line.index('data-act="restoreOrig"')]
    # and the bar over files that were ticked, and an earlier version's Put back
    bar = _part(_src("items.ts"), "export function updateBulk() {", "\n}\n")
    assert bar.index("...(edit ? [") < min(bar.index(f'data-act="{a}"') for a in ("bulkAddTag", "bulkRmTag", "bulkCat", "bulkRename"))
    assert '${can("organize", S.current?.path) ? `<button class="sm" data-act="verRestore"' in _src("safety.ts")
    # what is read there now can be a long title: it goes on at a word, and only what has no spaces is cut where the line ends
    css = open(os.path.join(ROOT, "app", "nasby", "static", "app.css")).read()
    assert "\n.kv div{overflow-wrap:anywhere}\n" in css and ".kv div{word-break" not in css


# ---------------------------------------------------------------- Settings, Security
def test_passkeys_are_said_to_be_missing_only_where_they_are(cl):
    """Settings said that passkeys aren't offered on this address, on every address: also on an https one, right above
    the button that adds a passkey there. It's said in one place now, instead of that button."""
    from fastapi.testclient import TestClient
    from nasby import api
    assert cl.get("/api/passkeys").json()["usable"] is False                       # http, or a number for an address
    https = TestClient(api.app, base_url="https://nas.tail1234.ts.net", cookies={"nasby_session": cl.cookies.get("nasby_session")})
    assert https.get("/api/passkeys").json()["usable"] is True
    keys = _part(_src("security.ts"), "export function passkeysHTML", "\n}\n")
    assert keys.index("p.usable ?") < keys.index("Add a passkey on this device") < keys.index("Passkeys need Nasby on an <b>https</b>")
    assert '<section class="wsec"' in _src("settings.ts")          # Settings is still drawn there: without it the next line says nothing
    assert "Passkeys need" not in _src("settings.ts") and 'api<PasskeyState>("/api/passkeys")' in _part(_src("accounts-page.ts"), "export async function loadMine", "\n}\n")


# ---------------------------------------------------------------- Scan's options
def test_a_scan_has_the_look_the_options_say_now(cl):
    """The look was taken from Scan's options when a scan is started, which is as soon as the one before is saved, or the
    page is opened. Changed after that, it only counted for the scan after the next."""
    assert cl.put("/api/prefs", json={"scan.color": "bw"}).json()["prefs"]["scan.color"] == "bw"
    scan = _src("scan.ts")
    start = next(x for x in scan.splitlines() if x.startswith("export const scanState"))
    assert start.endswith("S.scan ??= { pages: [], cur: -1, color: false };")
    assert 'const look = (sc: ScanState) => sc.look ?? pref("scan.color");' in scan           # one chosen by hand stays, until the scan is saved
    assert '${look(sc) === v ? "selected" : ""}' in scan and '("#scanColor")?.value ?? look(sc),' in scan
    assert 'if (el.id === "scanColor" && S.scan) S.scan.look = el.value;' in _src("events.ts")


# ---------------------------------------------------------------- "in Settings", said to whom
def test_only_the_owner_is_sent_to_settings(cl):
    """The Trash and Duplicates told an editor to "change it in Settings", which only the owner can open. So did
    Photos and People, the first-time tip on Coming up, a saved search's alerts, and the boxes that make a link."""
    who = _people(cl)
    for name in ("Vera", "Ed", "Lim"):
        assert who[name].get("/api/settings").status_code == 403
    assert who["Ed"].get("/api/trash").status_code == who["Ed"].get("/api/duplicates").status_code == 200          # the pages are theirs all the same
    # Settings itself, and the pages that are only in the owner's menu
    owners = {"analytics.ts", "apps.ts", "changes.ts", "connections.ts", "menu-settings.ts", "movein.ts", "offfiles.ts", "palette.ts", "recycle.ts",
              "safety.ts", "settings.ts", "settings-search.ts", "status.ts", "storage.ts", "updates.ts"}
    asks = re.compile(r'runsIt\(\)|isOwner\(\)|accounts_owner\(\)|\.owner\b|ownerHelp: |OWNER_TIPS|The owner')
    said = []
    for name in _pages():
        if name in owners:
            continue
        for n, line in enumerate(_src(name).splitlines(), 1):
            if line.strip().startswith(("//", "/*", "*")):
                continue
            said += [f"{name}:{n}" for m in re.finditer("Settings → ", line) if not asks.search(line[:m.start()])]
    assert said == []
    # a damaged file's "See Status" is a link for whoever can open Status, and a tip is about what the account can do
    assert """${mayOpen("status") ? ' <a href="#/status">See Status</a>.' : ""}""" in _src("safety.ts")
    assert '!can("organize") && ["ask", "browse", "people"].includes(route)' in _src("tips.ts")
    # links there, too: in the pop-up with the colors, which every account can open, and in the words about passkeys on "Your account"
    assert """${runsIt() ? '<a href="#/settings/appearance">More in Settings</a>' : '<a href="#/me">More in your account</a>'}""" in _src("appearance.ts")
    keys = next(x for x in _src("security.ts").splitlines() if "Passkeys need Nasby on an <b>https</b> address" in x)
    assert keys.index("""${runsIt() ? '""") < keys.index('<a href="#/addons">') < keys.index(''' : "The owner can give it one ''')


def test_a_drive_is_said_to_be_the_owners_to_change(cl, tmp_path, monkeypatch):
    """An editor who renamed, moved or deleted a drive's folder in Browse was told to change it in Settings, which an editor can't open."""
    from nasby import config, db
    monkeypatch.setattr(config, "DATA_ROOT", str(tmp_path))
    (tmp_path / "USB").mkdir(), (tmp_path / "Docs").mkdir()
    ed = _people(cl)["Ed"]
    with db.connect() as c:
        db.set_state(c, "drives", json.dumps([{"path": "/mnt/usb", "name": "USB"}]))
    said = "That's a drive of its own. The owner can change or remove it in Settings → Drives & folders"
    for t in (ed, cl):
        r = t.post("/api/fs/rename", json={"path": "USB", "name": "Stick"})
        assert (r.status_code, r.json()["detail"]) == (400, said)
        for r in (t.post("/api/fs/move", json={"folders": ["USB"], "to": "Docs"}), t.post("/api/fs/trash", json={"folders": ["USB"]})):
            assert r.status_code == 200 and said in r.json()["errors"][0], r.text
    assert (tmp_path / "USB").is_dir() and not (tmp_path / "Docs" / "USB").exists()


# ---------------------------------------------------------------- the second step, on a phone
def test_a_recovery_code_can_be_typed_on_a_phone(cl):
    """The box for the second step asks a phone for its number pad, which has no letters, and a recovery code does. The one
    that turns two-step sign-in on held six characters: a code pasted as "123 456" lost its last digit. And what the NAS
    says to a wrong one, two sentences, was gone after four seconds."""
    import time

    from nasby import twofa
    secret = cl.post("/api/security/2fa/start", json={"password": TEST_PASSWORD}).json()["secret"]
    now = twofa.code_at(secret, int(time.time() // twofa.STEP))
    spaced = f"{now[:3]} {now[3:]}"                                                 # as an authenticator shows it, and some copy it
    codes = cl.post("/api/security/2fa/confirm", json={"code": spaced}).json()["recovery_codes"]
    assert cl.post("/api/security/2fa/disable", json={"password": TEST_PASSWORD}).status_code == 200     # or the next file's tests need a code too
    assert any(ch.isalpha() for ch in "".join(codes)) and re.fullmatch(r"[0-9a-f]{4}(-[0-9a-f]{4}){2}", codes[0])
    box = re.search(r'name="code"[^>]*maxlength="(\d+)"', _src("accounts-page.ts"))
    assert int(box[1]) >= len(spaced)
    with open(os.path.join(ROOT, "app", "nasby", "static", "login.html")) as f:
        page = f.read()
    tag = lambda i: re.search(rf'<input id="{i}"[^>]*>', page)[0]
    # signing in: the pad stays for the code of every day, and the line below the box brings the letters
    assert 'inputmode="numeric"' in tag("code") and '<a href="javascript:void 0" id="letters">Type one of your recovery codes</a>' in page
    js = _src("login.ts")
    letters = _part(js, 'el("letters").onclick = ', "};")
    # in a box of its own: a phone may keep the keyboard it has for one that's left and entered again at once
    order = [letters.index(x) for x in ("old.cloneNode()", 'c.inputMode = "text"', "old.replaceWith(c)", "c.focus()")]
    assert order == sorted(order) and "blur()" not in letters
    # a forgotten password is seldom enough: all keys from the start
    assert "inputmode" not in tag("r2") and 'inputmode="numeric"' in tag("rc")       # rc is the code from the email: digits
    assert all('autocapitalize="off" autocorrect="off"' in tag(i) and int(re.search(r'maxlength="(\d+)"', tag(i))[1]) >= len(codes[0]) for i in ("code", "r2"))
    # As long as it takes to read, and never shorter than other messages stay. So does whatever else is given a time of its own: what
    # the NAS says to a test that failed, or to a file that can't be uploaded, isn't an error for guard
    dom = _src("dom.ts")
    assert "toast(errText(e) || String(e), Math.max(4000, UI.toast));" in _part(dom, "export async function guard<T>", "\n}")
    assert "ms === undefined ? UI.toast : Math.max(ms, msg.length * 60)" in _part(dom, "export function toast(", "\n}")


# ---------------------------------------------------------------- offline mode, installed while nobody is signed in
def test_the_sign_in_page_isnt_kept_as_the_app(cl):
    """What opens Nasby without a connection (sw.js) keeps the app's page as it is installed, and a new version of it
    installs by itself. With nobody signed in the NAS answers "go to the sign-in page" there; the browser did, and that
    page was kept as the app: without a connection there was nothing else until Nasby had been opened with one again."""
    from fastapi.testclient import TestClient
    from nasby import api
    assert cl.get("/", follow_redirects=False).status_code == 200
    out = TestClient(api.app).get("/", follow_redirects=False)
    assert out.status_code == 307 and out.headers["location"] == "/login"           # what is asked for by hand (redirect: "manual") isn't ok, and isn't kept
    sw = cl.get("/sw.js").text
    install = _part(sw, 'self.addEventListener("install", ', "\n});")
    assert "addAll" not in sw and 'fetch(new Request("/", { redirect: "manual" }))' in install
    assert install.index("if (r.ok)") < install.index('.put("/", r)') < install.index("self.skipWaiting()")


# ---------------------------------------------------------------- a sign-in that ran out, where the NAS is asked by hand
def test_a_sign_in_that_ran_out_isnt_an_error_for_every_file(cl):
    """Uploading, scanning, keeping files offline and downloading the settings file ask the NAS with fetch, not with the
    page's own api(). With the sign-in run out each file was called one that couldn't be uploaded, read or kept, and
    nobody was sent to the sign-in page, which comes back to where they were."""
    from fastapi.testclient import TestClient
    from nasby import api
    out = TestClient(api.app)
    for method, url in (("POST", "/api/fs/upload?path=&name=a.txt"), ("POST", "/api/capture/page"), ("GET", "/api/file/1"), ("GET", "/api/thumb/1"),
                        ("POST", "/api/items/1/archive/file"), ("POST", "/api/config-backup/export")):
        r = out.request(method, url, content=b"{}" if method == "POST" else None)
        assert r.status_code == 401 and r.json()["needs_password"] is False, url       # what toSignIn (signed-out.ts) goes by
    # a wrong password for the settings file is another thing: that is said on the page
    r = cl.post("/api/config-backup/export", json={"browser": {}, "passphrase": "eight or more", "password": "wrong"})
    assert r.status_code == 403
    # Every place that looks at what a fetch of its own brought: turned away, it goes to the sign-in page and stops there.
    # (login.ts is that page. /api/health answers everybody. The players only write down how far you are, and don't look.)
    asks = {}
    for name in (n for n in _pages() if n != "login.ts"):
        for m in re.finditer(r"const (\w+) = await (?:fetch|get)\(.*\n(.*\n)", _src(name)):
            asks.setdefault(name, []).append(m[2].strip())
    assert set(asks) == {"archive.ts", "ask.ts", "browse.ts", "dom.ts", "offline.ts", "player-strip.ts", "scan.ts", "security.ts"}, asks
    for name, lines in asks.items():
        assert lines[0].startswith("if (r.status === 401) { ") and "toSignIn(r)" in lines[0], (name, lines[0])
    # The backup file of a move is sent the older way, which can say how far it is
    assert out.put("/api/move/upload", content=b"x").status_code == 401
    assert [n for n in _pages() if "new XMLHttpRequest" in _src(n)] == ["movein.ts"]
    send = _part(_src("movein.ts"), "function send(f: File) {", "\n}")
    assert send.index("if (x.status === 401) { void toSignIn(new Response(x.responseText)); return; }") < send.index("if (x.status >= 300)")


# ---------------------------------------------------------------- small ones on Settings and in the setup
def test_a_part_of_settings_is_drawn_again_only_where_it_is():
    """A new private link, a cloud drive taken off, "Copy now" and "Check now" draw their part of Settings again when the NAS
    has answered. With another Settings page open by then, that part took the place of everything on it, and in its own place
    it lost its heading. The box about moving from another NAS, on the setup's first page, came to stand on the next one."""
    st, up = _src("settings.ts"), _src("updates.ts")
    draw = _part(st, "export function drawPart(", "\n}")
    # its section on a Settings page, or the setup's card while that step is the open one. Anywhere else nothing is drawn.
    assert '$maybe(`#ws-${k}`) ?? (parseHash().route === "setup" && S.step === k ? $maybe("#wz") : null)' in draw
    assert draw.index("if (!box) return;") < draw.index(":scope > .wsech, :scope > .wsecsub") < draw.index("box.innerHTML = head + html();")
    assert '<section class="wsec" id="ws-${p}">${multi ? `<h3 class="wsech">' in st and '<p class="muted small wsecsub">' in st
    acts = st[st.index("export const actions = {"):]
    for act, part in (("rotate", "connect"), ("cloudRemove", "cloud"), ("cloudSync", "cloud")):
        assert f'drawPart("{part}", ' in _part(acts, f"  {act}: ", "\n"), act
    assert 'if (conn) drawPart("cloud", cloudHTML);' in _part(acts, "  cloudAdd: ", "\n  cloudRemove: ")
    # Updates: the select in it that says when the NAS's tools are refreshed only saves once it's watched again
    assert 'const redraw = () => { drawPart("updates", updatesHTML); watchSystem(); };' in up
    for start, end in (("  updCheck: ", "\n"), ("  updApply: ", "\n  }),"), ("export async function pollUpdate()", "\n}")):
        assert "redraw();" in _part(up, start, end), start
    assert "sel.onchange = " in _part(up, "export function watchSystem()", "\n}")
    # and nothing goes round it
    for name in _pages():
        assert "wzPart" not in _src(name) and not re.search(r'(?<!\$)\$\("#wz"\)', _src(name)), name
    assert 'loadMove().then(() => { if (here()) $maybe("#wz")?.insertAdjacentHTML(' in _part(st, "export async function viewSettings(", "\n}")


def test_an_answer_that_comes_once_its_page_was_left_isnt_an_error():
    """A new password, a recovery address, the settings file, a test alert and the weekly summary's preview had all gone through. But
    with another page open by the time the NAS had answered, the message said "Cannot set properties of null". (Tried in a browser.)"""
    sets = re.compile(r'\$(?:<\w+>)?\((?:"[^"]+"|\w+)\)\.(?:(?:innerHTML|textContent|value|hidden) = |focus\(\))')
    seen, late = 0, []
    for name in ("security.ts", "connections.ts", "accounts-page.ts"):
        src = _src(name)
        for act, body in re.findall(r"^  (\w+): (.*?)(?=^  \w+: |^} satisfies)", src[src.index("export const actions = {"):], re.S | re.M):
            seen += 1
            after = body.split("document.body.appendChild(bg);")[0].partition("await ")[2]       # what a box put there just now has in it is there
            late += [f"{name} {act}: {m[0]}" for m in sets.finditer(after)]
    assert seen > 40 and late == []
    web = _src("security.ts")
    assert "const i = $maybe<HTMLInputElement>(b); if (i) i.value = \"\";" in _part(web, "const emptied = ", "\n")
    # a link that was made is said to be there, also when its box was closed before it was
    make = _part(web, "  shMake: ", "\n  }),")
    at = [make.index(x) for x in ('"/api/shares"', "if (!out) { toast(`The link was made. ", "out.innerHTML = ", "navigator.share(")]
    assert at == sorted(at)


def test_the_setup_goes_on_only_from_the_step_that_was_saved():
    """Save & continue, and another page opened before the NAS had saved it: the setup's next step was put behind that page's name.
    In Browse that was a folder "inbox" that isn't there, where files dropped on it would have gone. (Tried in a browser.)"""
    acts = _src("security.ts")
    for act, waits, goes in (("wzSave", "await saveDrivesIfChanged();", "else if (here()) go(parseHash().route, {}, el.dataset.next);"),
                             ("wzLater", '"/api/setup/complete"', 'if (here()) go("home");'), ("wzFinish", '"/api/setup/complete"', 'if (here()) go("status");')):
        part = re.search(rf"^  {act}: .*?(?=^  \w+: )", acts, re.S | re.M)[0]
        at = [part.index(x) for x in ("const here = sameAddress()", waits, goes)]
        assert at == sorted(at) and part.count(" go(") == 1, act


def test_a_feature_thats_turned_off_isnt_called_on(cl, monkeypatch):
    """The setup's last page said "Search by meaning: on" as soon as what it needs was on the NAS, also with the feature turned
    off. And Drives & folders, when it couldn't load the drives, said "The main folder is ." and named none."""
    from nasby import meaning
    monkeypatch.setattr(meaning, "ready", lambda: True)
    assert cl.put("/api/settings", json={"meaning_search": False}).status_code == 200
    try:
        r = cl.get("/api/meaning").json()
        assert r["ready"] is True and r["on"] is False
    finally:                                    # the test files after this one count on it, as it is on a new NAS
        assert cl.put("/api/settings", json={"meaning_search": True}).status_code == 200
    assert 'm?.ready && m.on ? "on"' in _part(_src("settings.ts"), "export async function doneChecks()", "\n}")
    none = _part(_src("storage.ts"), "if (!st || !st.available) return ", "const sys = ")
    assert '${st?.main ? `<p class="small">The main folder is <code>${esc(st.main)}</code>.</p>` : ""}' in none
