"""Faults in the web app's pages, noted in passing while others were put right: Browse's upload, Review, Rules, the
player, Photos, Duplicates, Similar photos, History and Ask. The web app (app/web/src) has no tests of its own, so what
only a browser runs is pinned here by reading the page's source, and whatever it leans on at the NAS is run for real."""
import os
import re
import shutil

import pytest

from conftest import ROOT, client, reset_db


@pytest.fixture()
def cl():
    """A signed-in owner on an empty library."""
    reset_db()
    return client(addons=())


def _page(name):
    """A page of the web app, as it is written."""
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _between(text, start, end):
    """The part of a page from `start` up to the next `end`."""
    at = text.index(start)
    return text[at:text.index(end, at + len(start))]


# ---------------------------------------------------------------- Browse: an upload the NAS doesn't answer
def test_an_upload_that_gets_no_answer_says_so_and_goes_on():
    """With the connection gone, "Uploading 1 of 2: a.pdf" stayed on the screen for good: the request's failure went
    nowhere, so the line was never taken away, the other files were never tried and nothing said that anything was wrong."""
    up = _between(_page("browse.ts"), "export async function uploadFiles(", "\n}\n")
    # no answer is an answer of its own kind, with no number to it (Response.error()), not the end of the upload
    sent = re.search(r"const r = await fetch\(`/api/fs/upload\?[^\n]*\)\.catch\(\(\) => Response\.error\(\)\);\n", up)
    assert sent, "a request that gets no answer ends the upload without a word"
    # that file wasn't uploaded, for a reason in words, and the next one is tried
    none = re.search(r'if \(r\.ok\) done\+\+; else \{ let m = r\.status \? r\.statusText : await unsent\(f\); try \{[^\n]*\} catch \{ \} failed\.push\(`\$\{f\.name\}: \$\{m\}`\); \}', up)
    assert none
    # which is the connection's, or the file's own: a folder dropped on the page, or a file moved away since it was picked, can't
    # be read by the browser, which says no more about it than that sending it failed
    why = re.search(r'const unsent = \(f: File\) => \(f\.size \? f\.slice\(0, 1\) : f\)\.arrayBuffer\(\)\.then\(\(\) => "([^"]+)",\n  \(\) => "([^"]+)"\);\n', _page("browse.ts"))
    assert why and why[1] == "The NAS didn't answer. Check the connection and try again." and why[2].startswith("The browser couldn't read it. ")
    # the line goes however the upload ends: also when the sign-in ran out, which still stops it and goes to the sign-in page,
    # and is looked at first (test_fixes_x9: test_a_sign_in_that_ran_out_isnt_an_error_for_every_file)
    loop = up[up.index("try {"):up.index("} finally { t.remove(); }")]
    assert "for (const " in loop and up[sent.end():].lstrip().startswith("if (r.status === 401) { await toSignIn(r); return; }")
    assert sent.end() < none.start()
    assert up.count("t.remove()") == 1
    # each file's line says its place among them: after one that wasn't taken, the next isn't "1 of 2" once more
    assert "`Uploading ${i + 1} of ${fs.length}: ${f.name}`" in loop and "done + 1" not in up
    end = up[up.index("} finally { t.remove(); }"):]
    assert "couldn't upload ${failed.length} (${failed[0]})" in end and "if (here()) render();" in end
    # Scan reads several photos the same way. What was read before the connection broke is drawn too: unseen, the photos were
    # picked again, and in the PDF twice
    assert "export const scanUpload = (files: File[]) => scanRead(files).catch((e: unknown) => { scanRender(); throw e; });" in _page("scan.ts")


# ---------------------------------------------------------------- Review: two filters set one after the other
def test_reviews_lists_show_the_answer_asked_for_last():
    """ "Photos" and then "Videos" picked in Review asks the NAS twice, and whichever answer came last was drawn: when that
    was the first one's, the photos stood under "Videos", with buttons that take them. The page stays open through it, so
    asking whether it's still the open one (onPage) can't tell the two apart. The list of decisions and the activity log,
    which are filtered the same way, did the same."""
    rv = _page("review.ts")
    assert re.search(r"^let rvAsked = 0;$", rv, re.M), "nothing tells an earlier answer from the one asked for last"
    queue = _between(rv, "export async function viewReview() {", "\n}\n")
    # counted when asked, looked at when answered, before anything is kept or drawn
    assert queue.index("n = ++rvAsked") < queue.index("await Promise.all(") < queue.index("if (n !== rvAsked) return;")
    assert queue.index("if (n !== rvAsked) return;") < queue.index("S.rvViews = views;") < queue.index("view().innerHTML =")
    # the History tab's list counts for itself: one press, one count
    assert queue.index('if (S.rv.tab === "history") return viewReviewHistory();') < queue.index("n = ++rvAsked")
    hist = _between(rv, "export async function viewReviewHistory() {", "\n}\n")
    # "Show more" adds to the list that's there, so it isn't a new one: asked for anew meanwhile, its rows aren't put in that list
    assert "from = h.offset, n = from ? rvAsked : ++rvAsked;" in hist
    assert hist.index("await api<") < hist.index("if (n !== rvAsked) return;") < hist.index("h.rows = from ?") < hist.index("view().innerHTML =")
    # the page is still drawn again after Approve, Reject and a rule: each of those asks, and is the newest when it does
    acts = rv[rv.index("export const actions = {"):]
    for act in ("rvGroup", "rvEverything", "rvMakeRule", "rvBulk", "rvViewSave"):
        assert "viewReview();" in _between(acts, f"\n  {act}: ", "\n  },\n" if act in ("rvGroup", "rvEverything", "rvBulk") else "\n  }),\n")
    assert "await viewReview();" in _between(rv, "async function rvGone(", "\n}\n")
    log = _between(_page("security.ts"), "export async function actReload(", "\n}\n")
    assert "n = more ? actAsked : ++actAsked" in log, "the activity log shows whichever answer came last"
    assert log.index("await api<") < log.index("if (n !== actAsked) return;") < log.index("S.act.d = more ?")


def test_show_more_adds_to_the_list_it_stands_under_and_to_no_other(cl):
    """In Review's History a filter picked and "Show more" pressed before its answer was in put a hundred of its decisions
    under the hundred of the filter before. Pressed twice, the list had its second hundred after its third; left and
    opened again, its first hundred twice. "Undo all 200 matching" pressed in that moment undid what the new filter
    lets in. The activity log's "Show older" did the first two, and went away before the last events were shown."""
    from onenas import db
    rv, sec = _page("review.ts"), _page("security.ts")
    hist = _between(rv, "export async function viewReviewHistory() {", "\n}\n")
    # how many are on the page is where the next hundred starts, for one time: opened again, the list starts anew
    assert hist.index("from = h.offset") < hist.index("h.offset = 0;") < hist.index("&offset=${from}`") < hist.index("if (from && h.rows.length !== from) return;")
    assert hist.index("if (from && h.rows.length !== from) return;") < hist.index("rvShown = n;") < hist.index("h.rows = from ? h.rows.concat(d.rows) : d.rows;")
    # what was ticked goes with the list it was ticked in, not when the next is asked for
    assert hist.index("rvShown = n;") < hist.index("const sel = from && h.sel ? h.sel : (h.sel = new Set<number>());")
    acts = rv[rv.index("export const actions = {"):]
    assert "rvhMore: () => guard(() => { if (S.rvh && rvShown === rvAsked) S.rvh.offset = S.rvh.rows.length; return viewReview(); })," in acts
    assert "rvhUndoAll: () => rvShown !== rvAsked ? guard(viewReview) : S.rvh && rvhBulk(" in acts
    # what changes the list asks for the tab that's open by then: an Undo's answer drew History over what waits
    for part in (_between(rv, "export function rvhBulk(", "\n}\n"), _between(acts, "\n  rvUndo: ", "\n  }),\n")):
        assert "viewReview();" in part and "viewReviewHistory" not in part
    # a filter, a tab or a group whose list doesn't come says so: what's on the page is still the one before
    events = _page("events.ts")
    asks = re.findall(r'^  if \(act === "(rv(?:By|hStatus|hQ|Sure|Kind|Src))".* guard\(viewReview\); \}$', events, re.M)
    assert asks == ["rvBy", "rvhStatus", "rvhQ", "rvSure", "rvKind", "rvSrc"] and events.count("viewReview") == 7 and ".offset" not in events
    for act, end in (("rvTab", " },\n"), ("rvShow", " },\n"), ("rvView", "\n  },\n")):
        assert "return guard(viewReview);" in _between(acts, f"\n  {act}: el => {{", end)
    log = _between(sec, "export async function actReload(", "\n}\n")
    assert log.index("if (actShown !== actAsked) more = false;") < log.index("const from = S.act.offset = more ? S.act.d?.rows.length ?? 0 : 0, n = more ? actAsked : ++actAsked")
    assert log.index("if (more && S.act.d?.rows.length !== from) return;") < log.index("actShown = n;") < log.index("S.act.d = more ?")
    # the button is there for as long as there are more than those on the page, which are all of them so far
    assert '${d.total > d.rows.length ? `<div class="row" style="justify-content:center"><button class="sm" data-act="actMore">' in sec
    assert "actMore: () => guard(() => actReload(true))," in sec

    # what that leans on at the NAS: from there on, what comes is the rest, also of what was decided or logged in one moment
    with db.connect() as c:
        c.execute("INSERT INTO items (path, name, ext, size, mtime, status) SELECT 'Y6/' || g || '.pdf', g || '.pdf', 'pdf', 1, now(), 'done' FROM generate_series(1, 7) g")
        c.execute("INSERT INTO suggestions (item_id, from_path, to_path, status, decided_at) SELECT id, path, 'Y6/Bills/' || name, 'rejected', now() FROM items WHERE path LIKE 'Y6/%'")
        c.execute("DELETE FROM activity")
        c.execute("INSERT INTO activity (kind, detail, at) SELECT 'move', 'Moved ' || g, now() FROM generate_series(1, 7) g")
    for path, name in (("/api/suggestions/history?status=rejected", "id"), ("/api/activity?kind=move", "detail")):
        parts = [cl.get(f"{path}&limit=3&offset={at}").json() for at in (0, 3, 6)]
        assert [len(p["rows"]) for p in parts] == [3, 3, 1] and {p["total"] for p in parts} == {7}
        assert len({r[name] for p in parts for r in p["rows"]}) == 7, path


def test_whats_said_of_a_settings_file_is_of_the_one_load_it_would_load():
    """A second settings file picked while the NAS was still looking at the first ended with the first one's name and counts
    above "Load it", which loads the second. Cancelled in that moment, the box came back."""
    look = _between(_page("security.ts"), "export async function cfgPreview() {", "\n}\n")
    late = "n = ++cfgAsked, late = () => n !== cfgAsked || S.cfgFile !== c;"
    assert late in look and "let cfgAsked = 0;" in _page("security.ts")
    # neither what the file has nor why it can't be read is shown for one that isn't the one to load any more
    ask, plan = look.index('await api<ConfigPlan>("/api/config-backup/preview"'), look.index("c.plan = p;")
    assert look.index(late) < ask < look.index("catch (e) { if (late()) return; box.innerHTML =") < look.index("\n  if (late()) return;\n") < plan < look.index("box.innerHTML = `<div style=")
    assert "cfgCancel: () => { S.cfgFile = null;" in _page("security.ts") and "body: { file: c.text, replace: c.replace," in _between(_page("security.ts"), "  cfgLoad: () =>", "\n  }),\n")


def test_a_slow_answer_is_drawn_where_it_was_asked_for_not_in_what_was_opened_since():
    """With a NAS that takes a while (its drives were asleep): "Make link" pressed for one folder, the box closed and Share pressed
    on another, that one's box showed the link to the first folder, and had no "Make link" of its own any more. Duplicates left and
    opened again listed "Folders with the same files" twice. A book opened after another had the other's chapters under it."""
    make = _between(_page("security.ts"), "  shMake: el =>", "\n  }),\n")
    ask, out = make.index('await api<Share>("/api/shares"'), make.index('const out = box?.isConnected ? $maybe("#shOut", box) : null;')
    assert make.index('box = el.closest(".modal-bg")') < ask < out < make.index("if (!out) { toast(`The link was made.") < make.index("out.innerHTML =")
    assert make.count("#shOut") == 1 and "el.remove();" in make[out:] and '[data-act="shMake"]' not in make
    pairs = _between(_page("review.ts"), "async function folderPairs() {", "\n}\n")
    assert 'const sets = $("#dgroups"), d = await api<FolderPairs>("/api/duplicates/folders")' in pairs and pairs.count("#dgroups") == 1
    assert pairs.index("if (!d.pairs.length || !sets.isConnected) return;") < pairs.index('sets.insertAdjacentHTML("beforebegin", ')
    lib = _page("library.ts")
    assert 'const box = $("#libch"), p = await api<PlayInfo>(`/api/play/${d.files[0].id}`);' in lib and lib.count('"#libch"') == 1


# ---------------------------------------------------------------- Browse and Search: what plays under the mouse
def test_a_files_picture_plays_only_where_the_options_for_photos_and_videos_say_so():
    """In Browse and in Search the mouse on a video's picture played the video, over and over, and a Live Photo played its
    motion, whatever the options under "Photos & videos" said: "Videos: Don't", which is how it comes, and "Live Photos:
    Show them as stills". Each such video was then in the activity log as opened. Photos' own tiles asked the options."""
    from onenas import prefs
    assert prefs.SPEC["photos.autoplay"][:2] == ("bool", False) and prefs.SPEC["photos.live"][:2] == ("bool", True)
    items = _page("items.ts")
    tn = _between(items, "export const tnHTML = ", ";\n")
    asks, live, video, plain = [part.strip() for part in re.split(r"\n\s*[?:] ", tn.split("=> ", 1)[1])]
    # the class is what the mouse and a held finger go by (liveEvents in photos.ts), the address is what's then played
    assert asks == 'it.live_id && pref("photos.live")', "a Live Photo plays whatever the option says"
    assert live.startswith('`<div class="tn islive" data-live-src="/api/file/${it.live_id}">') and "LIVE" in live
    assert video.startswith('it.kind === "video" && pref("photos.autoplay") ? `<div class="tn hoverplay" data-live-src="/api/file/${it.id}">'), "a video plays whatever the option says"
    assert plain == '`<div class="tn">${thumbHTML(it)}</div>`'            # and so does every other file, and these two with the option off
    assert re.search(r'^import \{ pref \} from "\./prefs";$', items, re.M)
    # as Photos' own tiles do, for the NAS's files and for Immich's
    photos = _page("photos.ts")
    assert 'const live = a.live_id && pref("photos.live") ? a.live_id : null;' in photos
    assert 'const live = a.live && pref("photos.live") ? a.live : null, hov = a.type === "VIDEO" && pref("photos.autoplay");' in photos
    # and in Photos' viewer one doesn't move by itself either when stills were chosen: "Play Live" plays it there
    assert 'if (live && pref("photos.live")) livePlay(lb.querySelector<HTMLElement>(".lbmedia"), false);' in photos and 'data-lb="live"' in photos
    # the options' own words say no more than "Photos & videos": not the Photos page only
    opts = _between(_page("prefs.ts"), '["photos", "Photos & videos", [', "\n  ]],")
    assert '{ k: "photos.live", label: "Live Photos", opts: yes("Play their motion when you hover or press", "Show them as stills") }' in opts
    assert '{ k: "photos.autoplay", label: "Videos", opts: yes("Play a preview when you hover", "Don\'t") }' in opts


def test_what_plays_under_the_mouse_isnt_in_the_activity_log_as_a_file_somebody_opened(nas):
    """Where the options let a video or a Live Photo play on its picture, the mouse resting there fetches the file, and the
    activity log had each of them as "Opened Movies/Film.mp4", though nobody had opened it. It says what it was now. It
    still says that the file was sent: anyone could ask for a whole file that way, and the log would know nothing of it."""
    # one place plays them all: in Browse, Search, Photos, and in a Live Photo's own details
    play = _between(_page("photos.ts"), "export function livePlay(", "\n}\n")
    assert "const src = el && ((el.dataset.liveSrc && `${el.dataset.liveSrc}?preview=1`) || (el.dataset.live && `/api/immich/video/${el.dataset.live}`));" in play
    film = _copy("Y6/Film.mp4", b"0123456789")
    log = lambda: [r["detail"] for r in nas.get("/api/activity?kind=download").json()["rows"]]
    r = nas.get(f"/api/file/{film}?preview=1", headers={"Range": "bytes=0-"})            # as a <video> asks
    assert r.status_code == 206 and r.content == b"0123456789" and log() == ["Played a preview of Y6/Film.mp4"]
    # and opening it right after is a line of its own, as it always was
    assert nas.get(f"/api/file/{film}").status_code == 200 and log() == ["Opened Y6/Film.mp4", "Played a preview of Y6/Film.mp4"]


# ---------------------------------------------------------------- Rules: a rule's form closed before its count is in
def test_a_rules_count_of_matching_files_goes_to_its_own_form_or_nowhere():
    """A rule's form says how many files its pattern matches, a moment after the typing and when the NAS has looked. Closed
    before that, the count was written into a line that had gone with the form: an error in the browser's console. With
    another rule's form opened meanwhile it went there, under a pattern it wasn't counted for."""
    form = _between(_page("review.ts"), "export function ruleForm(", "\n}\n")
    test = _between(form, "const test = debounce(async () => {", "}, 400);")
    # the line is looked up in this form, once, before the NAS is asked: not on the page, where another form's may be by then
    line = re.search(r'const n = \+\+asked, line = \$\("#rtest", form\), late = \(\) => n !== asked \|\| !form\.isConnected;', test)
    assert line, "the count is written wherever a line by that name is when it comes"
    assert '$("#rtest")' not in form
    # a form that's gone isn't counted for, and the NAS isn't asked
    empty = test.index("if (!(form.elements.namedItem(\"pattern\") as HTMLInputElement | null)?.value.trim()) { line.textContent = unasked; return; }")
    assert line.end() < test.index("if (late()) return;") < empty < test.index("await api<")
    # with the pattern taken out again the line says what it said before there was one, not the count of the one that was there
    assert 'const unasked = $("#rtest", form).textContent;' in form[:form.index("const test = debounce(")]
    # the count and what the NAS says against the pattern (a regex that isn't one) both go to that line, when it's still wanted
    assert re.search(r"if \(!late\(\)\) line\.innerHTML = `Matches <b>\$\{t\.matched\.toLocaleString\(\)\}</b> files", test)
    assert re.search(r'\} catch \(e\) \{ if \(!late\(\)\) line\.innerHTML = `<span class="err">\$\{esc\(errText\(e\)\)\}</span>`; \}', test)
    assert test.count("line.innerHTML =") == 2 and "let asked = 0;" in form[:form.index("const test = debounce(")]
    assert "form.oninput = test; test();" in form            # counted as it's typed, and once for a rule that's opened to be changed


def test_an_automations_count_and_a_renames_new_names_stay_in_their_own_window():
    """An automation's form counts the files that match as a rule's form does. A slow answer to what was typed first took the
    place of the newer one: "70 files already here match" under words that no file has. Rename shows the new names in its window:
    closed before they came, that was an error in the browser's console, and with the window opened again for one other file it
    listed the two from before, with "Rename 2" on its button."""
    form = _between(_page("automations.ts"), "function form(a: Draft)", "\n}\n")
    test = _between(form, "const test = debounce(async () => {", "}, 400);")
    own = 'const n = ++asked, b = read(), t = $("#autest", f), late = () => n !== asked || !f.isConnected; if (late()) return;'
    assert own in test and "let asked = 0;" in form[:form.index("const test = debounce(")]
    ask, count = test.index('await api<{ matched: number;'), test.index("t.innerHTML = `<b>${r.matched.toLocaleString()}</b> file")
    assert test.index(own) < test.index('t.textContent = "Say which files it\'s for."; return;') < ask < test.index("if (late()) return;", ask) < count
    assert 'catch (e) { if (!late()) t.innerHTML = `<span class="err">' in test and test.count("t.innerHTML =") == 2
    win = _between(_page("rename.ts"), "const refresh = () => {", "}, 200); };")
    ask = win.index("await api<RenamePreview>(")
    assert "const p = pat.value, late = () => p !== pat.value || !bg.isConnected; if (late()) return;" in win[:ask]
    came, failed = win[ask:].split("} catch (e) {")
    assert came.index("if (late()) return;") < came.index("innerHTML =") and failed.lstrip().startswith("if (late()) return;")


# ---------------------------------------------------------------- the player: a book whose cover is marked sensitive
def test_the_players_bar_blurs_a_marked_cover_and_the_lock_screen_gets_none():
    """An audiobook's cover that's marked sensitive is blurred in the Library for an account that blurs such pictures
    (test_fixes_x6: the NAS says which are). While the book played, the bar at the bottom showed it sharp on every page,
    and the phone's lock screen was handed the picture too: what plays carried no mark."""
    listen = _between(_page("library.ts"), "async function listen(", "\n}\n")
    # every part takes the mark along: the book's cover is marked, or the part itself
    made = re.search(r"const q = d\.files\.map\(\(f\): Item => \(\{ id: f\.id, [^\n]*, sensitive: d\.sensitive \|\| f\.sensitive \}\)\);", listen)
    assert made, "what plays doesn't say that its cover is marked"
    play = _between(_page("music.ts"), "export function playQueue(", "\n}\n")
    veiled = re.search(r'const sens = x\.sensitive \? pref\("photos\.sensitive"\) : "show", veiled = sens === "blur";\n', play)
    assert veiled, "the bar shows a marked cover sharp"
    # an account that hides them asks for none: a browser that has it from before, when it was shown, would draw that one
    assert 'const cover = sens === "hide" ? `<span class="badge-ext">♪</span>` : `<img src="/api/library/cover/${x.id}" alt="" data-fallback="♪">`;' in play
    assert 'return sens === "blur" ? `<span class="sens">${img}</span>` : img;' in _page("items.ts") and 'sens !== "hide" &&' in _page("items.ts")      # as in a list
    # blurred until tapped, as a file's picture in a list (.tn .sens in app.css, and the tap in photos.ts): nothing new to style
    bar = re.search(r'part\("\.pcov"\)\.innerHTML = player\.book \? `<span class="mucover tn">\$\{veiled \? `<span class="sens" style="[^"]*">\$\{cover\}</span>` : cover\}</span>` : coverHTML\(x\.id\);', play)
    assert bar and veiled.end() < bar.start()
    css = open(os.path.join(ROOT, "app", "onenas", "static", "app.css"), encoding="utf-8").read()
    assert ".sens img,.sens video{filter:blur(" in css and '.tn .sens::after{content:"";padding:0}' in css
    assert 'closest<HTMLElement>(".sens")' in _page("photos.ts")
    # the lock screen shows what it's given to whoever picks the phone up: nothing of a marked one, unless the account shows them
    art = re.search(r'artwork: x\.sensitive && pref\("photos\.sensitive"\) !== "show" \? \[\] : \[\{ src: `/api/thumb/\$\{x\.id\}`, sizes: "400x400", type: "image/jpeg" \}\]', play)
    assert art, "the lock screen gets a marked picture"
    # a song's cover in Music is as it was
    assert "coverHTML(x.id)" in bar[0] and 'export const coverHTML = (id: number | null | undefined, cls = "") => id ? `<span class="mucover ${cls}"><img loading="lazy" src="/api/thumb/${id}" alt="" data-fallback="♪"></span>`' in _page("music.ts")


# ---------------------------------------------------------------- Photos' viewer: a photo Immich has no preview of yet
def _as_the_browser_gets_it(written):
    """A piece of a page's `…` text, with what the page's own language makes of its backslashes: \\' is ', \\\\ is \\."""
    return re.sub(r"\\(.)", lambda m: m[1], written)


def _quotes_closed(script):
    """Whether every '…' in a line of script ends where it's meant to: what's left outside them has no letter next to a quote."""
    out, i, inside = [], 0, False
    while i < len(script):
        ch = script[i]
        if inside and ch == "\\":
            i += 2
            continue
        if ch == "'":
            inside = not inside
        elif not inside:
            out.append(ch)
        i += 1
    return not inside and not re.search(r"[A-Za-z]{2,} [a-z]", "".join(out))


def test_a_photo_immich_has_no_preview_of_says_so():
    """In the viewer for Immich's photos, one without a preview yet is to say "Immich hasn't made a preview for this yet."
    It never did: the apostrophe ended the words where the browser reads them, so what the picture was to do when it
    couldn't be loaded was no script at all, and the picture stayed broken."""
    assert _quotes_closed("a('it\\'s here')") and not _quotes_closed("a('it's here')")          # the check itself
    line = next(l for l in _page("photos.ts").splitlines() if "lb-missing" in l)
    written = re.search(r'<img src="/api/immich/thumb/\$\{esc\(a\.id\)\}\?size=preview" alt="" onerror="([^"]*)">', line)[1]
    script = _as_the_browser_gets_it(written)
    assert "textContent:'Immich hasn\\'t made a preview for this yet.'" in script, script
    assert _quotes_closed(script), script
    assert script.startswith("this.replaceWith(Object.assign(document.createElement('div'),{className:'lb-missing',") and script.endswith("}))")
    # the Live Photo's button and the blur, which are made on the same line
    assert '<div class="lbmedia${live ? " islive" : ""}" ${live ? `data-live="${esc(live)}"` : ""}>' in line and '${live ? `<span class="livebadge">LIVE</span>` : ""}</div>`;' in line


# ---------------------------------------------------------------- Duplicates: who empties the Trash
def test_duplicates_tells_only_the_owner_to_empty_the_trash():
    """Where the Trash is never emptied by itself, Duplicates said "Nothing is deleted until you empty the Trash" to
    everybody who can open it. An editor can't: only the owner empties the Trash."""
    from onenas import files
    import inspect
    assert 'raise HTTPException(403, "Only the owner can empty the Trash")' in inspect.getsource(files.delete_forever)
    assert 'runsIt() ? `<button class="sm" data-act="trDelSel" disabled>Delete for good</button><button class="sm" data-act="trEmpty">Empty Trash</button>` : ""' in _page("trash.ts")
    top = _between(_page("review.ts"), "export async function viewDupes() {", "<div id=\"dgroups\">")
    # asked first: a Trash that's never emptied by itself, and somebody who can't empty it
    said = re.search(r'\$\{!d\.trash_days && !runsIt\(\) \? "Nothing is deleted until the owner empties the Trash\." : d\.trash_days \? `', top)
    assert said, "an editor is told to empty the Trash"
    # the owner's words are as they were (test_fixes_w3: test_duplicates_page_says_the_copies_go_to_the_trash), and so is the
    # sentence for a Trash that is emptied by its date, which already told the owner alone where to change that
    assert '${runsIt() ? " (change it in Settings → Drives & folders)" : ""}.` : "Nothing is deleted until you empty the Trash."}</div></div>' in top[said.end():]
    assert _page("review.ts").count("until you empty the Trash") == 1
    # and a drive of its own, which can't be moved or deleted like a folder: the owner is named there too
    assert "That's a drive of its own. The owner can change or remove it in Settings → Drives & folders" in inspect.getsource(files._not_drive)


# ---------------------------------------------------------------- History: the way to "What changed"
def test_history_offers_what_changed_only_to_who_can_open_it():
    """History's button "What changed on the NAS" was there for an editor too. That page is the owner's in the web app, so
    the press took the editor to Home, without a word."""
    router = _page("router.ts")
    pages = re.search(r'const FULL_PAGES = \[([^\]]*)\]', router)[1]
    assert '"history"' in pages and '"changes"' not in pages                    # an editor has History, and not What changed
    assert "export const mayOpen = (r: string) => opens(S.cfg.me ?? EVERYTHING, r);" in router
    hist = _page("status.ts")
    button = '<a class="btn sm" href="#/changes">What changed on the NAS</a>'
    assert hist.count(button) == 1
    assert '${mayOpen("changes") ? `<span class="right">' + button + '</span>` : ""}' in hist, "the button is there for everybody"
    assert re.search(r'^import \{ [^}]*\bmayOpen\b[^}]* \} from "\./router";$', _page("status.ts"), re.M)
    # the page that's opened from there has its own way back, for whoever got there
    assert '<a class="btn sm" href="#/history">Moves and approvals</a>' in _page("changes.ts")


def test_an_editor_isnt_led_to_the_rules_page_or_to_the_updates():
    """Two more ways to pages of the owner's that took anybody else back to Home, without a word: in Review the name of the rule
    behind a suggestion (a link to Rules), and "Update 1.2" in the top bar of every page, which leads to Settings."""
    opens = "".join(re.search(rf"const {k}[^\n]*", _page("router.ts"))[0] for k in ("PAGES = ", "FULL_PAGES = ", "SWITCHED: "))
    assert '"rules"' not in opens and '"settings"' not in opens and 'review: ["organize"]' in opens
    # the rule's name is said to an editor too, and is a link for who can open the page
    why = _between(_page("review.ts"), "export function rvWhy(", "\n}\n")
    assert '`Matched rule ${mayOpen("rules") ? `<a href="#/rules">${name}</a>` : `<b>${name}</b>`}`' in why and why.count("#/rules") == 1
    # the NAS tells every account that there's a new version: the button is for the one who can put it in
    pill = _between(_page("updates.ts"), "export function refreshUpdatePill() {", "\n}\n")
    assert 'on = !!S.cfg.update_available && mayOpen("settings");' in pill and 'p.classList.toggle("hidden", !on);' in pill and "p.innerHTML = on ? " in pill
    page = open(os.path.join(ROOT, "app", "onenas", "static", "index.html"), encoding="utf-8").read()
    assert re.search(r'<a class="updpill hidden" id="updPill" href="#/settings/updates"', page)


# ---------------------------------------------------------------- a search the NAS finds too long
def test_a_search_thats_too_long_is_refused_in_words_and_cant_be_typed(cl):
    """Music's and the Library's search, Review's two filters, the search in its list of decisions, the activity log's and
    the words Photos looks for pictures by have a limit that only the NAS knew. Something longer pasted in was refused with
    a list (which value, why), where the pages expect a sentence, and the page said "[object Object]"."""
    most = {}
    for box, url, key in (("muQ", "/api/music/albums", "q"), ("muQ", "/api/music/artists", "q"), ("muQ", "/api/music/tracks", "q"), ("libq", "/api/library/movies/list", "q"),
                          ("rvSrc", "/api/suggestions/groups", "src"), ("rvQ", "/api/suggestions/groups", "q"), ("rvSrc", "/api/suggestions", "src"), ("rvQ", "/api/suggestions", "q"),
                          ("rvhQ", "/api/suggestions/history", "q"), ("actQ", "/api/activity", "q"), ("pform", "/api/pictures/search", "q")):
        r = cl.get(url, params={key: "x" * 5000})
        said = r.json()["detail"]
        assert r.status_code == 422 and isinstance(said, list) and said[0]["type"] == "string_too_long" and said[0]["loc"] == ["query", key], (url, said)
        n = said[0]["ctx"]["max_length"]
        assert cl.get(url, params={key: "x" * n}).status_code == 200 and cl.get(url, params={key: "x" * (n + 1)}).status_code == 422, url
        assert most.setdefault(box, n) == n, (box, url)              # one box, one limit, whichever list it's asking
    assert most == {"muQ": 100, "libq": 100, "rvSrc": 200, "rvQ": 200, "rvhQ": 300, "actQ": 200, "pform": 300}
    # the boxes don't take more than the NAS does
    boxes = {"muQ": ("music.ts", 'data-act="muQ"'), "libq": ("library.ts", 'id="libq"'), "rvSrc": ("review.ts", 'data-act="rvSrc"'), "rvQ": ("review.ts", 'data-act="rvQ"'),
             "rvhQ": ("review.ts", 'data-act="rvhQ"'), "actQ": ("security.ts", 'data-act="actQ"')}
    for box, (page, name) in boxes.items():
        tag = re.search(rf'<input type="search"[^\n]*{re.escape(name)}[^\n]*', _page(page))[0]         # the box, to the end of its line
        assert tag.count("<input") == 1 and f' value="${{esc(' in tag and f' maxlength="{most[box]}" ' in tag, (box, tag)
    # Photos' one box asks Immich or the NAS: the limit is the NAS's own, for when it's the NAS that's asked
    assert f'value="${{esc(q)}}" ${{nas ? `maxlength="{most["pform"]}"` : ""}}><button class="primary">Search</button></form>' in _page("photos.ts")
    # and a list, wherever one still comes from (an address typed by hand, a number that isn't one), is put into words
    dom = _page("dom.ts")
    words = _between(dom, "export function refusal(detail: unknown, or: string): string {", "\n}\n")
    assert 'if (typeof detail === "string") return detail || or;' in words and "if (!Array.isArray(detail)) return or;" in words
    assert 'd?.type === "string_too_long"' in words and "characters at most.`" in words and "d.msg" in words
    call = _between(dom, "export async function api<T>(", "\n}\n")
    assert "m = refusal(((await r.json()) as { detail?: unknown }).detail, m);" in call, "what the NAS says is taken for a sentence, whatever it is"
    assert "{ detail?: string }" not in call
    up = _between(_page("browse.ts"), "export async function uploadFiles(", "\n}\n")
    assert "m = refusal(((await r.json()) as { detail?: unknown }).detail, m);" in up and "{ detail?: string }" not in up
    # the NAS's own sentences come through as they are: the name of an upload that's too long (X4's)
    r = cl.post("/api/fs/upload", params={"path": "", "name": "n" * 300 + ".txt"}, content=b"x")
    assert r.status_code == 400 and r.json()["detail"] == "That name is too long. Use a shorter one."


# ---------------------------------------------------------------- Duplicates and Similar photos: the line at the top
def _full(rel):
    from onenas import config
    return os.path.join(config.DATA_ROOT, rel)


def _indexed(rel, **cols):
    """A file that's on the NAS, put into the index as if it had been read."""
    from onenas import db
    cols = {"path": rel, "name": os.path.basename(rel), "ext": os.path.splitext(rel)[1].lower(), "status": "done", "size": os.path.getsize(_full(rel)), **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _copy(rel, content, **cols):
    """A file on the NAS and in the index."""
    os.makedirs(os.path.dirname(_full(rel)), exist_ok=True)
    with open(_full(rel), "wb") as f:
        f.write(content)
    return _indexed(rel, **cols)


@pytest.fixture()
def nas(cl):
    """The signed-in owner, with a folder of its own on the NAS (Y6). Nothing of it is left afterwards: the test files
    after this one scan the whole NAS."""
    from onenas import config, memo
    mine = [os.path.join(config.DATA_ROOT, d) for d in ("Y6", "_to_delete/Y6")]

    def clear():
        for d in mine:
            shutil.rmtree(d, ignore_errors=True)
        memo.forget()
    clear()
    yield cl
    clear()


def test_the_top_line_of_duplicates_and_similar_photos_counts_down_as_sets_are_settled(nas):
    """"3 sets of identical files · 40 MB reclaimable" and "12 groups" stayed as they were while sets and groups were
    settled on the page: only the cards went. The lines were right again when the page was drawn anew."""
    js = _page("review.ts")
    draw = _between(js, "export async function viewDupes() {", "\n}\n")
    # Duplicates keeps its two numbers, and draws the line from them in a place of its own
    assert "dupNow = { sets: d.total_groups, bytes: d.total_wasted };" in draw, "the numbers are written once, into the page"
    assert draw.index("dupNow = {") < draw.index("view().innerHTML = ") and '<div class="card"><span id="dtop">${dupTop()}</span>' in draw
    line = next(l for l in js.splitlines() if l.startswith("const dupTop = "))
    assert "${dupNow.sets.toLocaleString()}" in line and "${fmtBytes(dupNow.bytes)}" in line and "of identical files" in line and "reclaimable" in line
    # a set that's settled is taken off: the room of each copy that went, and the set itself unless some of it stays on its card
    settle = _between(js, "export async function resolveGroup(", "\n}\n")
    assert settle.index('"/api/duplicates/resolve"') < settle.index("dupNow = {") < settle.index("if (!res.failed.length) { card?.remove(); return res; }")
    assert "sets: Math.max(0, dupNow.sets - (res.failed.length ? 0 : 1))" in settle and "bytes: Math.max(0, dupNow.bytes - res.moved.length * g.size)" in settle
    assert 'const top = $maybe("#dtop"); if (top) top.innerHTML = dupTop();' in settle
    assert "await resolveGroup(h, keep, g)" in _between(js, "  dupAuto: ", "\n  },\n")           # "Keep … in every set below": one by one, the same way

    # that is what the NAS says when it's asked again. Two sets: three files of 7 bytes, two of 5
    seven = [_copy(f"Y6/{d}/deed.pdf", b"7 bytes", hash="7" * 64) for d in ("Papers", "Downloads")]
    os.makedirs(_full("Y6/Old"))
    os.link(_full("Y6/Papers/deed.pdf"), _full("Y6/Old/deed.pdf"))               # no copy: a second name for the one in Papers
    seven.append(_indexed("Y6/Old/deed.pdf", hash="7" * 64))
    five = [_copy(f"Y6/{d}/map.png", b"5 byt", hash="5" * 64) for d in ("Trip", "Copy of trip")]
    top = lambda: [d[k] for d in [nas.get("/api/duplicates").json()] for k in ("total_groups", "total_wasted")]
    assert top() == [2, 19]                    # two extra 7s and an extra 5
    # one of the three can't be moved (it's the kept file itself): the other goes, and the set stays, with less to win
    r = nas.post("/api/duplicates/resolve", json={"keep_id": seven[0], "remove_ids": seven[1:]}).json()
    assert (len(r["moved"]), [f["id"] for f in r["failed"]]) == (1, [seven[2]])
    assert top() == [2 - 0, 19 - 1 * 7]
    # all of a set's extra copies go: one set less
    r = nas.post("/api/duplicates/resolve", json={"keep_id": five[0], "remove_ids": five[1:]}).json()
    assert (len(r["moved"]), r["failed"]) == (1, [])
    assert top() == [2 - 1, 12 - 1 * 5]

    # Similar photos: "N groups" in a place of its own, one less when a group's others have gone to the Trash
    sim = _page("similar.ts")
    draw = _between(sim, "export async function viewSimilar(", "\n}\n")
    assert "simNow = d.total;" in draw and draw.index("simNow = d.total;") < draw.index("view().innerHTML = ")
    assert '<span id="simtotal">${simTotal()}</span>' in draw and "${d.total} group" not in sim
    keep, skip = _between(sim, "  simKeep: ", "\n  simSkip: "), next(l for l in sim.splitlines() if l.startswith("  simSkip: "))
    gone = keep[keep.index("if (!stuck.length) {"):keep.index("// Some couldn't be moved")]
    assert "card?.remove();" in gone and "simLess(card);" in gone, "the group is still counted"
    assert "simLess" not in keep[keep.index("// Some couldn't be moved"):]          # with some of them stuck it's still a group
    assert "simLess" not in skip                                                   # and so is one that's only left for now: nothing is told to the NAS
    # which is what the NAS says: a group whose others went is no group, one that's left alone is one
    from onenas import db
    with db.connect() as c:
        for g, look in (("Beach", 12345), ("Party", 777000)):
            for n in "ab":
                iid = _copy(f"Y6/{g}/{n}.jpg", f"{g} {n}".encode(), hash=f"{g}{n}".ljust(12, "0"))
                c.execute("UPDATE items SET phash = %s, sharp = 9, px = 12000000 WHERE id = %s", (look, iid))
    d = nas.get("/api/similar").json()
    assert d["total"] == 2
    g = d["groups"][0]
    r = nas.post("/api/similar/keep", json={"keep": g["best"], "remove": [p["id"] for p in g["photos"] if p["id"] != g["best"]]}).json()
    assert r["trashed"] == 1 and not r.get("failed") and nas.get("/api/similar").json()["total"] == 2 - 1


# ---------------------------------------------------------------- Ask: a kept conversation about everything
def test_a_kept_conversation_about_everything_isnt_put_under_the_usual_folder():
    """With a usual folder in Ask's options and "keep the conversation" on, a conversation about everything (after the ×
    beside "Only in …") came back after a reload under "Only in <the usual folder>", and the next question in it was asked
    of that folder only: a conversation that names no folder looked like no conversation at all."""
    js = _page("ask.ts")
    start = js[:js.index("export async function viewAsk(")]
    read = next(line for line in start.splitlines() if line.startswith('try { if (pref("ask.keep"))'))
    assert "S.askFolder = S.chat.find(m => m.folder)?.folder;" in read            # one that was kept to a folder comes back to it
    after = start[start.index(read) + len(read):]
    assert re.search(r'^if \(S\.chat\.length && S\.askFolder === undefined\) S\.askFolder = "";', after, re.M), "kept without a folder, it's given the usual one"
    # the usual folder is for a conversation of which no folder is known, and none (""): a new one
    draw = _between(js, "export async function viewAsk(", "\n}\n")
    assert 'if (params.folder === undefined && S.askFolder === undefined && pref("ask.scope")) S.askFolder = pref("ask.scope");' in draw
    # what is kept of a question: the folder it was asked of, and nothing for everything
    assert '{ role: "user", content: text, folder: S.askFolder || undefined }' in js
    # the × starts a new conversation about everything, which is kept as that from its first question on
    assert 'askAll: () => { S.askFolder = ""; S.chat = []; keepChat(); go("ask"); },' in js
    # and an address with another folder in it starts a new one, as before
    assert 'if (params.folder !== undefined && params.folder !== S.askFolder) { S.askFolder = params.folder || ""; S.chat = []; keepChat(); }' in draw


# ---------------------------------------------------------------- Review: a place typed for a file, while the file waits
def _waiting(rel, to, **cols):
    """A file waiting in Review, to go to `to`. Its number in the index, and its suggestion's."""
    from onenas import db
    iid = _copy(rel, b"x", **cols)
    with db.connect() as c:
        return iid, c.execute("INSERT INTO suggestions (item_id, from_path, to_path, confidence, reason) VALUES (%s, %s, %s, 0.9, 'x') RETURNING id",
                              (iid, rel, to)).fetchone()["id"]


def test_a_place_typed_for_a_file_in_review_is_kept_while_the_file_waits(nas):
    """What was typed into a file's "To" box lasted as long as its row stayed on the page: it was read from the boxes right
    before the page was drawn again and put back by the suggestion's number. After a filter, a look at one group's list or
    at History, or a rule that gave the file a new suggestion, the suggested place was back in the box."""
    js = _page("review.ts")
    # kept by file, in the page's memory, as it's typed: not only in a box that goes with its row
    assert re.search(r"^const rvPlaces = new Map<number, \{ sid: number; to: string \}>\(\);$", js, re.M), "what's typed lives in the boxes alone"
    typing = _between(js, 'document.addEventListener("input", e => {', "\n});\n")
    assert 'classList?.contains("rvto")' in typing and "Number(box.dataset.item)" in typing
    assert "if (box.value.trim() && box.value !== box.dataset.orig) rvPlaces.set(file, { sid: Number(box.dataset.id), to: box.value }); else rvPlaces.delete(file);" in typing
    # a row is drawn with it, whatever was on the page before, and whichever number its suggestion has by now
    draw = _between(js, "export async function viewReview()", "\n}\n")
    box = re.search(r'<input class="grow rvto" [^>]*>', draw)[0]
    assert 'data-id="${s.id}"' in box and 'data-item="${s.item_id}"' in box and 'data-orig="${esc(s.to_path)}"' in box
    assert 'value="${esc(rvPlaces.get(s.item_id)?.to ?? s.to_path)}"' in box
    assert draw.index("const p = rvPlaces.get(s.item_id); if (p) p.sid = s.id;") < draw.index("view().innerHTML = ")
    # a box that was on the page comes back just as it was, an emptied one too: as before (X10's)
    assert draw.index(".filter(b => b.value !== b.dataset.orig)") < draw.index("view().innerHTML = ") < draw.index("box.value = was.value")
    # and it's dropped when the file is decided: by itself, sent where it was typed to go, or along with others
    forget = _between(js, "function rvForget(", "\n}\n")
    assert "if (gone.has(p.sid)) rvPlaces.delete(file);" in forget
    one = _between(js, "  rvOne: ", "\n  },\n")
    assert one.index("/approve`") < one.index("rvForget([Number(id)]);") and one.index("/reject`") < one.index("rvForget([Number(id)]);")
    assert "rvForget([...typed.keys()].filter(id => !failed.some(f => f.id === id)));" in _between(js, "async function rvSend(", "\n}\n")
    assert "rvForget(r.done);" in _between(js, "async function rvMany(", "\n}\n") and "rvForget(r.done);" in _between(js, "  rvBulk: ", "\n  },\n")

    # why by file: a rule gives a waiting file that it sends somewhere else a new suggestion, under a number of its own
    duke = {"correspondent": "Duke Energy", "text_content": "Duke Energy statement"}
    file, sid = _waiting("Y6/In/duke-march.pdf", "Y6/Bills/Other/duke-march.pdf", **duke)
    _, made_from = _waiting("Y6/In/duke-april.pdf", "Y6/Bills/Other/duke-april.pdf", **duke)
    r = nas.post(f"/api/suggestions/{made_from}/rule", json={"folder": "Y6/Bills/Duke"})
    assert r.status_code == 200 and r.json()["retargeted"] == 2, r.text
    now = {s["item_id"]: s for s in nas.get("/api/suggestions").json()}
    assert now[file]["id"] != sid and now[file]["to_path"] == "Y6/Bills/Duke/duke-march.pdf"
    # and what the NAS answers when files are decided together is their suggestions' numbers
    assert nas.post("/api/suggestions/bulk", json={"action": "reject", "ids": [now[file]["id"]]}).json() == {"done": [now[file]["id"]], "failed": []}


def test_a_group_approved_takes_a_file_where_it_was_typed_to_go_also_when_its_not_on_the_page(nas):
    """What's typed for a file is kept while the file waits, also when its row has left the page. "Approve 4" on its group
    took it to the suggested place all the same, and the question before that said nothing of it."""
    js = _page("review.ts")
    assert '[...rvPlaces].filter(([file]) => !$maybe(`.rvto[data-item="${file}"]`))' in _between(js, "const rvAway = ", ";\n")
    many = _between(js, "async function rvMany(", "\n}\n")
    assert many.index("const places = Object.fromEntries(rvAway());") < many.index("await ") and 'body: { action, group, places } })' in many
    assert 'rvAway().length ? " (those you typed another place for go there)"' in _between(js, "const rvElsewhere = ", ";\n")

    there = lambda rel: os.path.exists(_full(rel))
    (a, sa), (b, sb), (_, sc), (d, sd) = (_waiting(f"Y6/In/{n}.pdf", f"Y6/{to}/{n}.pdf") for n, to in (("a", "Out"), ("b", "Out"), ("c", "Out"), ("d", "Else")))
    os.makedirs(_full("Y6/Taxes"))
    group = {"action": "approve", "group": {"by": "to", "key": "Y6/Out"}}
    r = nas.post("/api/suggestions/bulk", json={**group, "places": {str(a): "Y6/Taxes", str(b): "_to_delete/b.pdf", str(d): "Y6/Taxes/d.pdf"}}).json()
    assert sorted(r["done"]) == [sa, sc] and [f["id"] for f in r["failed"]] == [sb] and r["failed"][0]["error"]
    # to the place typed, by the same rules as Approve beside the file: a folder means into it, and OneNAS's own folders are refused
    assert there("Y6/Taxes/a.pdf") and there("Y6/Out/c.pdf") and not there("Y6/Out/a.pdf")
    # one that can't go there waits where it is: it isn't taken to the suggested place instead. And one of another group isn't touched
    assert there("Y6/In/b.pdf") and there("Y6/In/d.pdf") and sorted(s["id"] for s in nas.get("/api/suggestions").json()) == [sb, sd]
    # by the file's number, not its suggestion's: a rule gives the file a new one, which the page hasn't seen when the row isn't there
    duke = {"correspondent": "Duke Energy", "text_content": "Duke Energy statement"}
    (e, se), (_, made_from) = (_waiting(f"Y6/In/duke-{n}.pdf", f"Y6/Old/duke-{n}.pdf", **duke) for n in "ef")
    assert nas.post(f"/api/suggestions/{made_from}/rule", json={"folder": "Y6/Bills/Duke"}).json()["retargeted"] == 2
    r = nas.post("/api/suggestions/bulk", json={"action": "approve", "group": {"by": "to", "key": "Y6/Bills/Duke"}, "places": {str(e): "Y6/Taxes/duke.pdf"}}).json()
    assert len(r["done"]) == 2 and se not in r["done"] and r["failed"] == [] and there("Y6/Taxes/duke.pdf") and there("Y6/Bills/Duke/duke-f.pdf")
    # with nothing typed, as the iPhone app asks and always did
    assert nas.post("/api/suggestions/bulk", json={**group, "places": {}}).json() == {"done": [sb], "failed": []} and there("Y6/Out/b.pdf")
    assert nas.post("/api/suggestions/bulk", json={**group, "places": ["Y6/Taxes"]}).status_code == 400
