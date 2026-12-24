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
    calls = [m[1] for f in ("security.ts", "browse.ts") for m in re.finditer(r"(.{6})\baskPassword\(", _src(f))]
    assert len(calls) == 10 and sorted(set(calls)) == ["await ", "ction "], calls
