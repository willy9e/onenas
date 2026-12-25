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
    sent = re.search(r"const r = await fetch\(`/api/fs/upload\?[^\n]*\)\.catch\(\(\) => null\);", up)
    assert sent, "a request that gets no answer ends the upload without a word"
    # that file wasn't uploaded, for a reason in words, and the next one is tried
    none = re.search(r"if \(!r\) \{ failed\.push\(`\$\{f\.name\}: ([^`]+)`\); continue; \}", up)
    assert none and "The NAS didn't answer" in none[1] and sent.end() < none.start() < up.index("r.status === 401")
    # the line goes however the upload ends: also when the sign-in ran out, which still stops it and goes to the sign-in page
    loop = up[up.index("try {"):up.index("} finally { t.remove(); }")]
    assert "for (const " in loop and "if (r.status === 401) { await toSignIn(r); return; }" in loop
    assert up.count("t.remove()") == 1
    # each file's line says its place among them: after one that wasn't taken, the next isn't "1 of 2" once more
    assert "`Uploading ${i + 1} of ${fs.length}: ${f.name}`" in loop and "done + 1" not in up
    end = up[up.index("} finally { t.remove(); }"):]
    assert "couldn't upload ${failed.length} (${failed[0]})" in end and "if (here()) render();" in end
