"""A last look at the web app before 0.27.0, as the people at home use it. The web app has no tests of its own, so what only a
browser runs is pinned here by reading its source (as test_fixes_w2.py does), and whatever it leans on at the NAS is run for real."""
import os
import re

from conftest import ROOT


def _src(name):
    with open(os.path.join(ROOT, "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def _part(src, start, end):
    """The text of one function: from where it starts to where the next thing starts."""
    a = src.index(start)
    return src[a:src.index(end, a + len(start))]


# ---------------------------------------------------------------- questions
def test_whatever_onenas_would_forget_is_asked_about_as_onenas_comes():
    """Which questions are asked is an option, and it comes as “Only before deleting or emptying”: any other is answered yes unseen.
    It goes by the question's words, and three that said what would be lost had none of them. “It's the new USB” pressed for a stick
    that's only away, or a drive's folder given another name, and OneNAS forgot every file there, with its tags, and hadn't asked."""
    how = re.search(r'how === "deletes" && !/(.+)/i\.test\(msg \?\? ""\)\) return true;', _src("prefs.ts"))
    asked = re.compile(how[1], re.I)
    st, sec = _src("storage.ts"), _src("security.ts")
    other = _part(st, "  drvOther: el => ", "\n  }),")
    forgets = _part(st, "function forgets(", "\n}\n").split("return [", 1)[1]
    questions = {
        "another disk in a drive's place": re.search(r"confirm\(`(.+?)`\)", other)[1],
        "a drive taken off the list": re.search(r"`(OneNAS forgets the files on .+?)` : \"\"", forgets)[1],
        "a drive's folder with another name": re.search(r"renamed\.map\(r => `(.+?)`\)", forgets)[1],
        "a drive that's mounted somewhere else": re.search(r"moved\.map\(m => `(.+?)`\)", forgets)[1],
        "a property that isn't in the settings file": re.search(r'properties\.here \? "(.+?)" : ""', _part(sec, "  cfgLoad: () => ", "askPassword"))[1],
    }
    assert [what for what, q in questions.items() if not asked.search(q)] == []
