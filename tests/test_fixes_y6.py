"""Faults in the web app's pages, noted in passing while others were put right: Browse's upload, Review, Rules, the
player, Photos, Duplicates, Similar photos, History and Ask. The web app (app/web/src) has no tests of its own, so what
only a browser runs is pinned here by reading the page's source, and whatever it leans on at the NAS is run for real."""
import os
import re

from conftest import ROOT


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
    none = re.search(r'if \(r\.ok\) done\+\+; else \{ let m = r\.status \? r\.statusText : "([^"]+)"; try \{[^\n]*\} catch \{ \} failed\.push\(`\$\{f\.name\}: \$\{m\}`\); \}', up)
    assert none and none[1] == "The NAS didn't answer. Check the connection and try again."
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
    assert "n = h.offset ? rvAsked : ++rvAsked" in hist
    assert hist.index("await api<") < hist.index("if (n !== rvAsked) return;") < hist.index("h.rows = h.offset ?") < hist.index("view().innerHTML =")
    # the page is still drawn again after Approve, Reject and a rule: each of those asks, and is the newest when it does
    acts = rv[rv.index("export const actions = {"):]
    for act in ("rvGroup", "rvEverything", "rvMakeRule", "rvBulk", "rvViewSave"):
        assert "viewReview();" in _between(acts, f"\n  {act}: ", "\n  },\n" if act in ("rvGroup", "rvEverything", "rvBulk") else "\n  }),\n")
    assert "await viewReview();" in _between(rv, "async function rvGone(", "\n}\n")
    log = _between(_page("security.ts"), "export async function actReload(", "\n}\n")
    assert "n = more ? actAsked : ++actAsked" in log, "the activity log shows whichever answer came last"
    assert log.index("await api<") < log.index("if (n !== actAsked) return;") < log.index("S.act.d =")
