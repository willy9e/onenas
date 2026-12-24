"""PDFium can't be used from two threads at once, and thumbnails are made in the web server's thread
pool: two PDF thumbnails asked for together once took the whole server down (a segfault inside
libpdfium, in FPDF_LoadPage). Every use of it now holds thumbs.pdfium_lock.

The crash was in PDFium's first look at the fonts, which happens once in a process, so each try here
is a new process (this file, run as a script) whose threads all start on different PDFs at the same
moment. A crash there fails the test instead of ending the test run."""
import os
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = ["Helvetica", "Times-Roman", "Courier", "Helvetica-Bold", "Times-Italic", "Courier-Oblique", "Symbol", "ZapfDingbats"]
ROUNDS = 6


def _make_pdfs(folder):
    from reportlab.lib.pagesizes import A4, letter
    from reportlab.pdfgen import canvas
    names = []
    for i, font in enumerate(FONTS):          # none of these fonts is inside the file: PDFium has to go and find each
        name = f"doc{i}.pdf"
        cv = canvas.Canvas(os.path.join(folder, name), pagesize=letter if i % 2 else A4)
        for page in range(2):
            cv.setFont(font, 14 + i)
            for line in range(30):
                cv.drawString(60, 760 - line * 22, f"Document {i}, page {page + 1}, line {line}: the quick brown fox")
            cv.setFont(FONTS[(i + 3) % len(FONTS)], 11)
            cv.drawString(60, 60, f"Footer {i}")
            cv.rect(40, 40, 500, 740)
            cv.showPage()
        cv.save()
        names.append(name)
    return names


def _hammer(mode, work):
    """Run in its own process: every thread waits at the gate, then all draw PDFs at once, as thumbnails
    (two sizes) and as pages of the PDF editor. "watch" also counts how many documents PDFium has open
    at any moment, which the lock keeps at one."""
    nas, cache = os.path.join(work, "nas"), os.path.join(work, "cache")
    os.makedirs(nas); os.makedirs(cache)
    os.environ.update(DATA_ROOT=nas, CACHE_DIR=cache)
    sys.path.insert(0, os.path.join(ROOT, "app"))
    names = _make_pdfs(nas)
    import contextlib
    import pypdfium2
    from onenas import pdf_tools, thumbs
    if os.environ.get("PDFIUM_TEST_WITHOUT_LOCK") == "1":      # to see what the lock is for; never set by the tests
        thumbs.pdfium_lock = contextlib.nullcontext()

    count = threading.Lock()
    state = {"open": 0, "most": 0}
    if mode == "watch":
        class Watched(pypdfium2.PdfDocument):
            def __init__(self, *a, **k):
                with count:
                    state["open"] += 1
                    state["most"] = max(state["most"], state["open"])
                time.sleep(0.02)                # long enough for the other threads to arrive, if they can
                super().__init__(*a, **k)

            def close(self, *a, **k):
                super().close(*a, **k)
                with count:
                    state["open"] -= 1
        pypdfium2.PdfDocument = Watched

    fallbacks = []                              # poppler and Ghostscript step in when PDFium fails: that's a failure here
    real_run = subprocess.run
    thumbs.subprocess.run = lambda cmd, *a, **k: (fallbacks.append(cmd[0]), real_run(cmd, *a, **k))[1]

    jobs = []
    for i, name in enumerate(names):
        item = {"id": i + 1, "path": name, "ext": ".pdf", "kind": "document", "mtime": None, "title": None, "text": None}
        jobs.append(("thumb", name, lambda item=item: thumbs.get(item)))
        jobs.append(("large", name, lambda item=item: thumbs.get(item, thumbs.LARGE)))
        jobs.append(("page", name, lambda name=name, i=i: pdf_tools._page_image(os.path.join(nas, name), i % 2, 300)))
    gate = threading.Barrier(len(jobs))
    results, errors = {}, []

    def run(what, name, job):
        try:
            gate.wait(30)
            results[what, name] = job()
        except Exception as e:
            errors.append(f"{what} {name}: {type(e).__name__}: {e}")

    threads = [threading.Thread(target=run, args=j) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not any(t.is_alive() for t in threads), "a thread never finished"
    assert not errors, errors
    assert not fallbacks, f"PDFium failed and {fallbacks} drew the page instead"
    from PIL import Image
    for (what, name), got in sorted(results.items()):
        if what == "page":
            assert got.mode == "RGB" and got.width == 300 and got.height > 300, (what, name, got)
            assert got.getextrema() != ((255, 255), (255, 255), (255, 255)), f"{name}: a blank page"
        else:
            assert got and os.path.exists(got), f"{what} {name}: no thumbnail ({thumbs.why({'id': names.index(name) + 1, 'ext': '.pdf', 'mtime': None})})"
            with Image.open(got) as im:
                assert max(im.size) == (thumbs.SIZE if what == "thumb" else thumbs.LARGE), (what, name, im.size)
    assert len(results) == len(jobs)
    if mode == "watch":
        assert state["most"] == 1, f"{state['most']} threads were inside PDFium at once"
        assert state["open"] == 0, "a document was left open"
    print("ok")


def _run(mode, work):
    r = subprocess.run([sys.executable, os.path.abspath(__file__), mode, str(work)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and r.stdout.strip().endswith("ok"), \
        f"{mode}: exit {r.returncode} (a negative number is a crash: -11 is a segfault)\n{r.stdout[-2000:]}\n{r.stderr[-4000:]}"


def test_pdf_thumbnails_from_many_threads_at_once(tmp_path):
    """Thumbnails and editor pages of eight different PDFs, 24 threads at once, in a new process each
    time so PDFium's first use is the crowded one."""
    for n in range(ROUNDS):
        _run("race", tmp_path / f"race{n}")


def test_only_one_thread_is_inside_pdfium(tmp_path):
    """The same crowd, counting: from a document's opening to its closing, no other is open."""
    _run("watch", tmp_path / "watch")


def test_nothing_else_uses_pdfium():
    """The lock covers the three places that call pypdfium2. A fourth has to take thumbs.pdfium_lock too,
    and then be added here."""
    users = []
    for folder, _, files in os.walk(ROOT):
        if os.path.relpath(folder, ROOT).split(os.sep)[0] not in ("app", "addons"):
            continue
        users += [f for f in files if f.endswith(".py") and "pypdfium2" in open(os.path.join(folder, f), encoding="utf-8").read()]
    assert sorted(users) == ["pdf_password.py", "pdf_tools.py", "thumbs.py"], users


if __name__ == "__main__":
    _hammer(sys.argv[1], sys.argv[2])
