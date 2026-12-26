"""Fixes to the web app's frame: its router, options, menu settings, security pages, sign-in, DOM helpers and
live events. The web app has no tests of its own, so what only a browser runs is pinned here by reading its
source (as test_lighter.py does), and whatever it leans on at the NAS is run for real."""
import os
import re

import pytest

from conftest import ROOT, client, reset_db

OTHER = "Another-Strong-Pass-88"


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name)) as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


@pytest.fixture()
def cl():
    reset_db()
    return client(addons=())


# ---------------------------------------------------------------- the password, asked for again
def test_the_password_is_asked_for_in_a_password_box():
    """Two-step sign-in, the recovery email, a passkey, the settings file and a locked folder asked for the
    password in the browser's own prompt(): the letters showed, and no password manager could fill it in."""
    sec = _src("security.ts")
    ask = _part(sec, "export function askPassword(", "\nexport ")
    assert "prompt(" not in ask
    assert 'type="password"' in ask and 'autocomplete="current-password"' in ask
    assert "esc(why)" in ask                       # Stop locking puts a folder's name in the question
    assert '"Escape"' in ask                       # or the page's own Escape would take the box away unanswered
    # the answer comes later now: a caller that doesn't wait for it would send no password at all
    calls = [m[1] for f in ("security.ts", "browse.ts", "accounts-page.ts") for m in re.finditer(r"(.{6})\baskPassword\(", _src(f))]
    assert len(calls) == 10 and sorted(set(calls)) == ["await ", "ction "], calls


# ---------------------------------------------------------------- a browser that isn't signed in any more
def _second_browser():
    """The owner, signed in once more: another browser."""
    from fastapi.testclient import TestClient
    from conftest import TEST_PASSWORD
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"password": TEST_PASSWORD}).status_code == 200
    return t


def test_a_browser_signed_out_from_elsewhere_forgets_what_it_kept(cl):
    """Only a browser's own Sign out emptied the files it kept offline and its copy of the binder. One that was
    signed out from somewhere else, or whose sign-in ran out, went on opening them with no connection."""
    # The two ways the NAS itself says "nobody is signed in here", which the web now acts on
    other = _second_browser()
    assert other.get("/api/auth/state").json()["signed_in"] is True and other.get("/api/config").status_code == 200
    there = next(s["id"] for s in cl.get("/api/security").json()["sessions"] if not s["current"])
    assert cl.post(f"/api/security/sessions/{there}/end").json() == {"ended": 1}      # signed out from this one
    r = other.get("/api/config")                    # the app, still open there, asks for anything
    assert r.status_code == 401 and r.json()["needs_password"] is False
    r = other.get("/", follow_redirects=False)      # or it is opened afresh: sent to the sign-in page,
    assert r.status_code == 307 and r.headers["location"] == "/login"
    r = other.get("/api/auth/state")                # which asks who is signed in
    assert r.status_code == 200 and r.json()["signed_in"] is False
    assert cl.get("/api/auth/state").json()["signed_in"] is True

    # Any request that is turned away: forget, then the sign-in page. Only on the NAS's own answer (it says
    # needs_password: false), not on a 401 from something in front of the NAS that wants a sign-in of its own.
    out = _src("signed-out.ts")
    assert not re.search(r"^import\b", out, re.M)            # the sign-in page is a small bundle of its own
    assert '"onenas-offline"' in out and '"onenas-pages-v1"' in out and 'postMessage("signed-out")' in out
    turned = _part(out, "export async function toSignIn(", "\n}")
    assert "if (d?.needs_password === false) await signedOut();" in turned
    assert "if (r.status === 401) { await toSignIn(r);" in _src("dom.ts")
    assert "if (r.status === 401) { await toSignIn(r);" in _src("ask.ts")
    # The sign-in page: only when the NAS answered and said so, never when it couldn't be reached
    login = _src("login.ts")
    assert "else if (r.ok && !creating && st.signed_in === false) await signedOut();" in login
    assert "signedOut" not in login[login.index("} catch { /* shown as a sign-in"):]
    # Sign out itself still does
    press = _part(_src("security.ts"), "  signOut: () => guard(async () => {", "\n  }),")
    assert press.index('await api("/api/logout", { method: "POST" });') < press.index("await signedOut();")
    # and nothing "Keep offline" fetches lands in the browser's ordinary cache too, where a kept file went on opening
    keep = _part(_src("offline.ts"), "export async function keep(", "\n}")
    assert keep.count("fetch(") == 1 and 'fetch(url, { credentials: "same-origin", cache: "no-store" })' in keep
    # The page is fetched without following the NAS's "go to the sign-in page": a followed one can't be handed
    # to a page load (the browser showed an error), and the sign-in page was kept as if it were the app
    assert 'networkFirst(new Request("/", { redirect: "manual" }), SHELL)' in cl.get("/sw.js").text


def test_a_nas_that_has_just_started_makes_no_browser_forget(cl, monkeypatch):
    """Until it has read its settings, a NAS that has just started answers as if it had no password yet and nobody
    were signed in. A browser that is signed in must not empty the files it keeps offline over that."""
    import psycopg
    from onenas import config, db
    connect = db.connect

    def just_started(fails):
        """The settings aren't read yet, and the database can't be reached the next `fails` times it's asked."""
        config.AUTH["hash"] = None
        config.invalidate()
        left = [1] * fails

        def reach(*a, **k):
            if left:
                left.pop()
                raise psycopg.OperationalError("the database system is starting up")
            return connect(*a, **k)
        return reach
    with monkeypatch.context() as m:                # the app, open in that browser, asks for anything
        m.setattr(db, "connect", just_started(99))
        r = cl.get("/api/config")
    assert r.status_code == 401 and r.json()["needs_password"] is True, r.text
    with monkeypatch.context() as m:                # the sign-in page asks, and the database comes up in between
        m.setattr(db, "connect", just_started(1))
        r = cl.get("/api/auth/state")
    assert r.status_code == 200 and (r.json()["needs_password"], r.json()["signed_in"]) == (True, False)
    assert cl.get("/api/config").status_code == 200         # signed in all along
    # so both go by an answer that says there is a password (the lines themselves: see the test above)
    login = _src("login.ts")
    assert login.index("creating = !!st.needs_password;") < login.index("!creating && st.signed_in === false")
    assert 'typeof d?.needs_password === "boolean"' not in _src("signed-out.ts")


def test_signing_out_clears_the_conversation_the_searches_and_the_signature():
    """Signing out left the last Ask conversation, the recent searches and the saved signature in the browser,
    for whoever signed in there next."""
    # where the app keeps the three (if one is renamed, signed-out.ts has to follow)
    assert 'sessionStorage.setItem("onenas.chat"' in _src("ask.ts")
    assert 'const RECENT = "recentSearches"' in _src("search.ts") and 'ls("sign", ' in _src("pdf.ts")
    assert 'ls("renamePattern", pat.value)' in _src("rename.ts")      # and one more thing somebody typed
    out = _src("signed-out.ts")
    gone = _part(out, "export async function signedOut(", "\n}")
    assert 'sessionStorage.removeItem("onenas.chat")' in gone
    # by both names: ls() in dom.ts still reads the ones from before 0.1.0, so an old signature would come back
    assert 'const THEIRS = ["recentSearches", "sign", "renamePattern"]' in out
    assert 'localStorage.removeItem("onenas." + k); localStorage.removeItem("hub." + k);' in gone
    # how the app looks in this browser is nobody's secret, and stays
    assert not re.search(r"\.clear\(\)|mode|accent|layout", gone)
    # an answer that is still arriving in Ask as someone signs out doesn't put the conversation back
    assert gone.index("forgotten = true;") < gone.index('sessionStorage.removeItem("onenas.chat")')
    assert "const keepChat = () => { if (forgotten) return; " in _src("ask.ts")


# ---------------------------------------------------------------- what an account that isn't the owner's can open
def test_viewers_and_editors_can_open_the_add_on_pages_their_menu_shows():
    """The menu listed the add-ons' pages for a viewer or an editor, but a click on one sent them back to Home:
    the check before a page opens never asked what the add-ons give those accounts."""
    from onenas import accounts
    reset_db()
    client(addons=("recipes",))
    viewer = {"id": 1, "name": "v", "role": "viewer", "rights": frozenset(["addons"]), "folders": []}
    assert accounts.allowed(viewer, "GET", "/api/recipes")             # the NAS lets a viewer read it,
    with open(os.path.join(ROOT, "addons", "recipes", "web", "index.ts")) as f:
        assert 'roles: { viewer: ["recipes"], editor: ["recipes"] }' in f.read()      # and the add-on tells the web so
    web = _src("router.ts")
    assert "export const mayOpen = (r: string) => opens(S.cfg.me ?? EVERYTHING, r);" in web
    may = _part(web, "export const opens = ", "\n};")
    assert "(limited(who) ? PAGES : FULL_PAGES).includes(r)" in may and 'role !== null && role !== "owner" && addonRoles(role).includes(r)' in may
    # the menu and the check before a page opens ask the same question, so they can't come apart again
    assert "navListed().filter(([r]) => mayOpen(r))" in web
    gate = next(line for line in web.splitlines() if 'location.hash = limited() ? "#/browse" : "#/home"' in line)
    assert "!mayOpen(route)" in gate and "PAGES" not in gate


def _signin(name):
    from fastapi.testclient import TestClient
    from onenas import api, auth
    auth.reset_limits()
    t = TestClient(api.app)
    assert t.post("/api/login", json={"name": name, "password": OTHER}).status_code == 200
    return t


def _people(cl):
    """An account of each kind that isn't the owner's: one that looks, one that files, one kept to a folder."""
    for name, role, folders in (("Vera", "viewer", ""), ("Ed", "editor", ""), ("Lim", "viewer", "Docs")):
        assert cl.post("/api/accounts", json={"name": name, "role": role, "folders": folders, "password": OTHER}).status_code == 200
    return {name: _signin(name) for name in ("Vera", "Ed", "Lim")}


def test_everyone_gets_to_their_own_menu_and_the_options_for_everywhere(cl):
    """Only the owner has Settings. Anyone else's gear led to a page with their password and passkeys alone, so
    their menu (order, hidden pages, the phone's tabs, the start page) and text size couldn't be changed on the web."""
    for name, who in _people(cl).items():          # the NAS has always let each of them
        r = who.put("/api/prefs", json={"menu.order": ["browse", "search"], "menu.start": "browse", "ui.text": "large", "menu.merge_files": False})
        assert r.status_code == 200, (name, r.text)
        got = who.get("/api/prefs").json()["prefs"]
        assert (got["menu.order"], got["menu.start"], got["ui.text"], got["menu.merge_files"]) == (["browse", "search"], "browse", "large", False), name
        assert who.get("/api/settings").status_code == 403         # and still keeps Settings itself the owner's
    # Their account page (the gear) now has the two
    me = _part(_src("accounts-page.ts"), "export async function viewMe(", "\n}")
    assert '<div id="ws-menu">${need(WZ["menu"])()}</div>' in me and 'need(WZ["uiopts"])()' in me and "wireDrag();" in me
    assert 'if (runsIt()) { location.replace("#/settings/accounts"); return; }' in me                                      # the owner's are in Settings, as before
    # The menu form lists what the account can open, and leaves out what means nothing to it
    form = _src("menu-settings.ts")
    assert "const pages = () => { const who = formWho(); return navAll().filter(n => opens(who, n[0])); };" in form
    assert "const listed = () => { const who = formWho(); return navListed().filter(n => opens(who, n[0])); };" in form
    # the list of items is made from the one, and every choice from the other
    assert form.count("all = listed()") == form.count("all = pages()") == 1 and "all = navAll()" not in form and "all = navListed()" not in form
    for k, gate in (('"menu.badge_review"', 'has("review")'), ('"menu.badge_due"', 'has("deadlines")'), ('"menu.foot"', "!less"), ('"menu.saved"', "!limited(formWho())")):
        line = next(x for x in form.splitlines() if f"F({{ k: {k}," in x)
        assert gate in line, (k, line)
    # A tick box says yes or no. It said "on", which the NAS refuses, so the pages that share a menu item couldn't be changed
    assert cl.put("/api/prefs", json={"menu.merge_files": "on"}).status_code == 400
    assert 'if (el.type === "checkbox") return el.checked;' in _part(_src("prefs.ts"), "function valueOf(", "\n}")
    # Each page's Options box sent them to Settings → Pages, which only the owner can open
    box = _part(_src("prefs.ts"), "  pageOpts: el => {", "\n  },")
    assert 'href="#/settings/pages"' in box and 'href="#/me"' in box and "S.cfg.me.owner" in box
    # A page is "a tab in Photos" only where the account has that item: Lim can open Albums and not Photos, and
    # Albums was called a tab of an item that isn't in Lim's menu
    assert "for (const [k, label, members] of sets) if (cur(k)) members.slice(1).forEach(m => merged.set(m, label));" in form
    assert form.index("const sets = MERGES.map(") < form.index("const merged = new Map")
    assert '!less || addonNav().some(n => has(n[0])) ? F({ k: "addons.group",' in form
    # Most people reach this on a phone. The names, their groups and the arrows didn't fit on one line there: the
    # tick boxes shrank to nothing and couldn't be seen
    with open(os.path.join(ROOT, "app", "onenas", "static", "app.css")) as f:
        css = f.read()
    assert ".menuitem input{flex:none}" in css
    # (by the width of the list itself: in Settings, beside its own list of sections, it is as narrow in a window twice as wide)
    assert re.search(r"^\.menuitems\{[^}]*container-type:inline-size", css, re.M)
    assert "@container (max-width:460px){.menuitem{flex-wrap:wrap;justify-content:flex-end}.menuitem label.grow{flex-basis:calc(100% - 30px)}}" in css


def test_a_page_the_owner_locked_off_comes_back_when_the_lock_is_lifted(cl):
    """An account's list of hidden pages reaches it with the pages the owner locked off already in it. Saving
    any change to the list wrote those in as the account's own choice, so they stayed hidden after the lock went."""
    kid = cl.post("/api/accounts", json={"name": "Kid", "role": "viewer", "password": OTHER}).json()["id"]
    lock = lambda names: cl.put(f"/api/accounts/{kid}/prefs", json={"locked": {"menu.hidden": names}})      # [] lets it go
    hidden = lambda t: t.get("/api/prefs").json()["prefs"]["menu.hidden"]
    assert lock(["map"]).status_code == 200
    k = _signin("Kid")
    shown = hidden(k)
    assert shown == ["map"]
    r = k.put("/api/prefs", json={"menu.hidden": [*shown, "music"]})      # Kid unticks Music: the whole list goes back
    assert r.status_code == 200 and r.json()["prefs"]["menu.hidden"] == ["map", "music"]      # the same answer as before
    assert r.json()["locked"] == {"menu.hidden": ["map"]}
    assert lock([]).status_code == 200
    assert hidden(k) == ["music"]                    # only what Kid hid; it was ["map", "music"]
    # What an account hid itself before a lock is still its own choice after it, whatever is sent meanwhile
    # (the iPhone app and now the web leave the locked names out of what they send)
    assert k.put("/api/prefs", json={"menu.hidden": ["music", "people"]}).status_code == 200
    assert lock(["people", "map"]).status_code == 200
    assert k.put("/api/prefs", json={"menu.hidden": ["music", "albums"]}).json()["prefs"]["menu.hidden"] == ["albums", "map", "music", "people"]
    assert lock([]).status_code == 200
    assert sorted(hidden(k)) == ["albums", "music", "people"]
    # the owner's own list, and the one the owner sets for an account, are stored as sent
    assert cl.put("/api/prefs", json={"menu.hidden": ["map"]}).json()["prefs"]["menu.hidden"] == ["map"]
    assert lock(["map"]).status_code == 200
    assert cl.put(f"/api/accounts/{kid}/prefs", json={"prefs": {"menu.hidden": ["map", "trash"]}}).json()["prefs"]["menu.hidden"] == ["map", "trash"]
    # the web: the list a tick box sends leaves the locked names out, for one's own account
    tick = _part(_src("menu-settings.ts"), "  if (el.dataset.menushow) {", "\n  } else if")
    assert 'own = !S.prefTarget' in tick and 'own ? (locked["menu.hidden"] as string[] | undefined) ?? [] : []' in tick
    assert 'now.filter(x => !lockedOff.includes(x))' in tick


# ---------------------------------------------------------------- the results page's two menus
def _row(rel, **cols):
    """A file OneNAS has read, as a row of its index (nothing is put on the disk: these tests only search)."""
    from onenas import db
    keys = ["path", "name", "ext", "status", "size", *cols]
    vals = [rel, os.path.basename(rel), os.path.splitext(rel)[1].lower(), "done", 100, *cols.values()]
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(keys)}) VALUES ({', '.join(['%s'] * len(keys))}) RETURNING id", vals).fetchone()["id"]


def test_best_match_and_smart_stick_when_the_search_options_say_otherwise(cl):
    """With Search's option "Sort results by: Newest", Best match on the results page snapped straight back, and
    with "The exact words only", Smart + keyword went on searching the exact words. The two usual choices were
    written into the address as nothing, and nothing in the address means the account's own option."""
    # What the fix leans on: the NAS takes the two usual choices by name, and they mean what leaving them out does
    best = _row("W2/duke/Duke Energy.txt", title="Duke Energy", text_content="Duke Energy bill. Duke Energy account of the Duke household.", mtime="2024-01-05T10:00:00+00:00")
    new = _row("W2/duke/Letter.txt", title="Letter", text_content="A letter that mentions duke once.", mtime="2026-03-05T10:00:00+00:00")
    ids = lambda **p: [x["id"] for x in cl.get("/api/search", params={"q": "duke", **p}).json()["results"]]
    assert ids() == [best, new]
    assert ids(sort="relevance", mode="hybrid") == [best, new]
    assert ids(sort="newest") == [new, best]                   # what "Sort results by: Newest" asks for unless told otherwise
    # The web writes a choice into the address whenever it isn't what the account's options give anyway
    ev = _src("events.ts")
    assert 'el.value === "relevance" ? ""' not in ev and 'el.value === "hybrid" ? ""' not in ev
    assert 'setParams({ sort: el.value === usualSort(S.params) ? "" : el.value })' in ev
    assert 'setParams({ mode: el.value === usualMode(S.params) ? "" : el.value })' in ev
    web = _src("search.ts")
    assert 'export const usualSort = (p: Params) => withDefaults({ ...p, sort: "" }).sort || (p.q ? "relevance" : "newest");' in web
    assert 'export const usualMode = (p: Params) => withDefaults({ ...p, mode: "" }).mode || "hybrid";' in web
    # and both menus show what is really used (with "The exact words only": Keyword, not Smart + keyword)
    assert "(params.mode || usualMode(params)) === v" in web and "(params.sort || usualSort(params)) === k" in web


# ---------------------------------------------------------------- "Back to the defaults"
def _boxes():
    """{section: the options its box lists}, read from prefs.ts's SECTIONS."""
    src = _src("prefs.ts")
    body = src[src.index("export const SECTIONS"):src.index("/** Which section a page's options are in */")]
    heads = list(re.finditer(r'^  \["(\w+)", "[^"]*", \[', body, re.M))
    return {h[1]: re.findall(r'\{ k: "([\w.]+)"', body[h.end():(heads[i + 1].start() if i + 1 < len(heads) else len(body))]) for i, h in enumerate(heads)}


def test_back_to_the_defaults_resets_what_its_box_shows(cl):
    """The button reset every option whose name starts like the box's: Coming up's also wiped the reminder times
    (set on the page, not in the box), History & Trash's left "Emptying the Trash", Home's left the add-ons' cards."""
    boxes = _boxes()
    assert boxes["due"] == ["due.days", "due.view", "due.hidden_sources"] and "trash.confirm" in boxes["history"] and "addons.home_hidden" in boxes["home"]
    usual = cl.get("/api/prefs").json()["defaults"]
    mine = {"due.leads": {"passport": 270}, "due.days": 90, "trash.confirm": False, "history.days": 30, "addons.home_hidden": ["recipes"], "home.recent": 3}
    assert cl.put("/api/prefs", json=mine).status_code == 200
    # the old way, for one's own account: everything stored under "due." goes, the reminder times with it
    assert cl.delete("/api/prefs", params={"section": "due"}).json()["prefs"]["due.leads"] == {}
    assert cl.put("/api/prefs", json=mine).status_code == 200
    # the new way, what the web now sends for each box: the box's own options, each at its usual value
    reset = lambda box: cl.put("/api/prefs", json={k: usual[k] for k in boxes[box]})
    got = reset("due").json()["prefs"]
    assert got["due.days"] == usual["due.days"] == 60 and got["due.leads"] == {"passport": 270}
    got = reset("history").json()["prefs"]
    assert got["trash.confirm"] is True and got["history.days"] == usual["history.days"]
    got = reset("home").json()["prefs"]
    assert got["addons.home_hidden"] == [] and got["home.recent"] == usual["home.recent"]
    for box, keys in boxes.items():                 # every box's usual values are ones the NAS takes
        assert keys and reset(box).status_code == 200, box
    # the web: no reset by the start of a name any more, for one's own account or another's
    web = _src("prefs.ts")
    assert "/api/prefs?section=" not in web and 'k.startsWith(sec + ".")' not in web
    again = _part(web, "  prefReset: el => guard(async () => {", "\n  }),")
    assert "sectionFields(sec)" in again and "PREF_DEFAULTS[f.k]" in again and "setPrefs(" in again
    assert "S.prefTarget || !isLocked(f.k)" in again        # what the owner fixed for this account is left out, or the NAS refuses the lot
    assert "${sectionFields(id).map(fieldHTML).join(\"\")}" in web      # the box and its button go by one list
    # a number typed right before the button is pressed isn't saved after it, over the usual value the box then shows
    assert again.index("changed.delete(f.k)") < again.index("await setPrefs(")


def test_two_options_changed_in_one_moment_are_both_saved(cl):
    """A number is saved when its box is left, and the click that leaves it may tick the next box. Two changes
    within a moment: only the second was saved, though the page said "Saved" and showed both."""
    got = cl.put("/api/prefs", json={"due.days": 45, "due.hidden_sources": ["document"]}).json()["prefs"]      # what is sent now: both
    assert (got["due.days"], got["due.hidden_sources"]) == (45, ["document"])
    save = _part(_src("prefs.ts"), 'document.addEventListener("change", e => {', "\n});")
    assert save.index("changed.set(el.dataset.pref as PrefKey, el);") < save.index("pend = setTimeout(")
    assert "[...changed].map(([k, box]) => [k, valueOf(box)])" in save and save.index("changed.clear();") < save.index("await setPrefs(")
    assert "[k]: valueOf(el)" not in save


# ---------------------------------------------------------------- whose options a change is saved to
def test_after_another_accounts_options_changes_are_the_owners_own_again(cl):
    """Once the owner had looked at another account's options in Settings, what they changed on other pages (a
    reminder time on Coming up, list or grid in Browse) was saved into that account: the page kept pointing at it."""
    # The NAS keeps the two apart, each by its own route; which one the web uses is all that went wrong
    kid = cl.post("/api/accounts", json={"name": "Kid", "role": "viewer", "password": OTHER}).json()["id"]
    assert cl.put(f"/api/accounts/{kid}/prefs", json={"prefs": {"browse.layout": "grid"}}).json()["prefs"]["browse.layout"] == "grid"
    assert cl.get("/api/prefs").json()["prefs"]["browse.layout"] == "list"
    assert cl.put("/api/prefs", json={"due.leads": {"passport": 200}}).status_code == 200
    assert cl.get(f"/api/accounts/{kid}/prefs").json()["prefs"]["due.leads"] == {}
    # Leaving that account's options lets go of it, on every way out: another page, or one's own options
    web = _src("router.ts")
    draw = web[web.index("export async function render()"):]
    assert draw.index("leaveTarget(params.account);") < draw.index("renderNav(route)")
    # A number typed there and left by a click on the menu, or by Back, is still that account's: whose it is, is noted
    # as the box changes, not as it is saved a moment later
    save = _part(_src("prefs.ts"), 'document.addEventListener("change", e => {', "\n});")
    # (a list of ticks goes as the NAS has it now, with the boxes that changed: withTicks, since test_fixes_x14.py)
    assert save.index("const whose = S.prefTarget ?? null;") < save.index("setTimeout(") < save.index("await setPrefs(await withTicks(patch, ticks, whose) as Partial<PrefValues>, whose);")
    leave = _part(_src("menu-settings.ts"), "export function leaveTarget(", "\n}")
    # (leaving the box is what saves it, so that comes before the account is let go of) and the old form, which stays
    # on the screen until the next page has loaded, takes no more changes: they would be the owner's own
    assert leave.index(".blur()") < leave.index("form.inert = true;") < leave.index("S.prefTarget = null;")
    assert '$$("#ws-menu, #ws-pages")' in leave and 'id="ws-${p}"' in _src("settings.ts")
    # and an answer about that account that comes back after the owner has gone on doesn't bring it back
    load = _part(_src("menu-settings.ts"), "export async function loadTarget(", "\n}")
    assert 'if (now.route === "settings" && now.params.account === account) S.prefTarget = {' in load
    assert load.index("await api<PrefsReply>") < load.index("const now = parseHash();")


# ---------------------------------------------------------------- the phone's tab bar
def test_the_phones_tab_bar_shows_only_pages_the_account_can_open(cl):
    """The bar at the bottom of a phone drew the saved tabs whenever the page existed: Review for a viewer (which
    sent them to Home), Ask and Review for an account kept to folders, and pages hidden or locked off."""
    people = _people(cl)
    # every account starts with the same four, and the NAS keeps Review's list from a viewer's
    for who in people.values():
        assert who.get("/api/prefs").json()["prefs"]["menu.tabs"] == ["search", "ask", "browse", "review"]
    assert people["Vera"].get("/api/review/views").status_code == 200 and people["Vera"].post("/api/suggestions/1/approve").status_code == 403
    assert people["Lim"].get("/api/suggestions").status_code == 403
    web = _src("router.ts")
    bar = _part(web, "function barTabs() {", "\n}\n")
    # a saved tab stays when the account can open the page and hasn't hidden it (what the owner locked off counts as hidden).
    # Search isn't in the menu, so it can't be hidden there: one that was before that stays a tab
    assert 'off = new Set(pref("menu.hidden").filter(r => !NOT_LISTED.includes(r)))' in bar and "navAll().filter(n => mayOpen(n[0]))" in bar
    assert 'pref("menu.tabs").flatMap(r => all.has(r) && !off.has(r) ? [all.get(r)!] : []).slice(0, 4)' in bar
    # and the free places go to the next pages of the account's own menu, up to four
    assert "for (const n of navItems()) { if (tabs.length >= 4) break; if (!tabs.some(t => t[0] === n[0])) tabs.push(n); }" in bar


def test_a_phone_tab_this_nas_doesnt_have_is_kept_when_another_is_changed(cl):
    """Settings → Menu showed a tab whose page isn't there (Ask, one of the usual four, without the AI add-on)
    as "Home", and changing any other tab saved what all four boxes showed: Home in its place, or a refusal."""
    assert cl.get("/api/prefs").json()["prefs"]["menu.tabs"] == ["search", "ask", "browse", "review"]      # no AI add-on here
    # what the form sent after tab 4 was set to Photos, once Home was a tab, and with Home twice
    assert cl.put("/api/prefs", json={"menu.tabs": ["search", "home", "browse", "photos"]}).status_code == 200
    r = cl.put("/api/prefs", json={"menu.tabs": ["search", "home", "home", "photos"]})
    assert r.status_code == 400 and r.json()["detail"] == "Choose 4 tabs for the phone's tab bar"
    # what it sends now: the saved four with the one place changed (Ask is kept), or two places swapped
    assert cl.put("/api/prefs", json={"menu.tabs": ["search", "ask", "browse", "photos"]}).json()["prefs"]["menu.tabs"] == ["search", "ask", "browse", "photos"]
    assert cl.put("/api/prefs", json={"menu.tabs": ["browse", "ask", "search", "photos"]}).status_code == 200
    form = _src("menu-settings.ts")
    assert '$$<HTMLSelectElement>("select[data-menutab]").map(s => s.value)' not in form and "routeOpts" not in form
    box = next(line for line in form.splitlines() if line.startswith("  const sel = "))
    assert '${has(v) ? "" : `<option value="${esc(v)}" selected>${esc(away(v))}</option>`}' in box and '${r === v ? "selected" : ""}' in box
    assert '"not on this OneNAS"' in form
    pick = _part(form, "  } else if (el.dataset.menutab !== undefined) {", "\n  } else if")
    assert 'changeList("menu.tabs", saved => {' in pick and "page = el.value;" in pick and "other = tabs.indexOf(page);" in pick
    assert "if (other >= 0) tabs[other] = tabs[at];" in pick and "tabs[at] = page;" in pick
    # The next choice waits until these four are saved (over a VPN that takes a while): the boxes don't show them before
    # that. They're drawn again either way, so they always end up showing what is saved
    assert pick.index("s.disabled = true;") < pick.index("await changeList(") and "}, true);" in pick
    assert "let stale = true;" in form and "finally { if (stale) await redraw(); }" in form


# ---------------------------------------------------------------- signing in, and coming back to where one was
def test_signing_in_opens_the_page_the_link_was_for(cl):
    """A link into OneNAS (an alert's, a bookmark) landed on Home when the person had to sign in first, and so did
    anyone whose sign-in ran out in the middle of work: every way of signing in went to plain "/"."""
    from fastapi.testclient import TestClient
    from onenas import api
    r = TestClient(api.app).get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/login"      # no # part of its own: the browser keeps the link's
    login = _src("login.ts")
    assert 'const back = location.hash.startsWith("#/") ? location.hash : "";' in login      # only a page of the app
    assert 'location.href = "/";' not in login and login.count('location.href = "/" + back;') == 2
    assert 'if (st.signed_in) location.replace("/" + back);' in login      # signed in already: the page itself is what's asked for
    assert 'location.href = creating ? "/#/setup" : "/" + back;' in login                   # the first password still starts the set-up
    # a request turned away in the middle of work takes its page along to the sign-in page
    assert 'location.href = "/login" + (location.hash.startsWith("#/") ? location.hash : "");' in _part(_src("signed-out.ts"), "export async function toSignIn(", "\n}")
    # Sign out doesn't: the next person to sign in there starts on their own start page. Nor does something this page
    # asked for just then, which is turned away and goes to the sign-in page as well: the page's address is gone by then
    press = _part(_src("security.ts"), "  signOut: () => guard(async () => {", "\n  }),")
    assert press.index('await api("/api/logout"') < press.index('history.replaceState(null, "", "/");') < press.index("await signedOut();") < press.index('location.href = "/login";')


def test_a_scan_named_by_date_gets_todays_date_where_you_are():
    """{date} in a scan's name was the day in London: in the Americas in the evening tomorrow's, in Asia and
    Australia in the morning yesterday's."""
    name = next(line for line in _src("prefs.ts").splitlines() if line.startswith("export const scanName"))
    assert "toISOString" not in name and "localDay()" in name          # (dom.ts; test_fixes_x9.py has it)
    assert name.count('"{date}"') == 1
    # The day the box is drawn, not the day the scan was started: the next one is started as soon as one is saved, so in
    # an app that stays open it had the day of the scan before
    scan = _src("scan.ts")
    start = next(line for line in scan.splitlines() if line.startswith("export const scanState"))
    assert "name" not in start.lower()
    assert '<input id="scanName" value="${esc(sc.name ?? scanName())}"' in scan        # what somebody typed, or emptied, stays
    assert '("#scanName")?.value ?? sc.name ?? scanName()).trim()' in scan
