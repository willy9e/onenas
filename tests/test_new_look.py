"""The new look (0.23.18): a color somebody picks is used exactly as it is for what's filled with it (--fill), and what's
written on that is chosen for it (--accent-ink). Words and icons take a shade of it that can be read (--accent)."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_nothing_is_filled_with_the_shade_for_words():
    """A chosen tag among Search's filters still was. With a color of one's own that's another one than --accent-ink is
    for: with yellow, black on dark olive."""
    files = [f for at in ("app/web/src/*.ts", "addons/*/web/*.ts", "app/onenas/static/*.css", "app/onenas/static/*.html") for f in glob.glob(os.path.join(ROOT, at))]
    assert len(files) > 60
    wrong = []
    for f in files:
        with open(f, encoding="utf-8") as h:
            wrong += [f"{os.path.relpath(f, ROOT)}: {m[0]}" for m in re.finditer(r"background(-color)?:\s*var\(--accent\)", h.read())]
    assert wrong == []
