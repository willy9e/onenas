"""Search by meaning and photo search, the bookkeeping around them: watching how far they've got isn't
using OneNAS, what's to go is counted only while it's being done, their models are downloaded once
however many ask, and Tasks says of each job what the worker really does with it."""
import hashlib
import os
import re
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import ROOT, add_addons, client, reset_db


@pytest.fixture()
def cl():
    from onenas import memo, tasks
    reset_db()
    tasks._now.clear(); tasks._did.clear(); tasks._counts.clear(); tasks._last_detail.clear()
    memo.forget()
    yield client(addons=())
    memo.forget()                    # what this counted isn't the next test's


def _add(path, **cols):
    """A file in the index, read already. Its id."""
    from onenas import db
    cols = {"path": path, "name": os.path.basename(path), "ext": os.path.splitext(path)[1], "size": 10, "status": "done", **cols}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING id", list(cols.values())).fetchone()["id"]


def _tasks(cl):
    """Tasks' rows by job, counted now (what's waiting is kept for a few seconds between two looks)."""
    from onenas import memo
    memo.forget()
    return {t["key"]: t for t in cl.get("/api/tasks").json()["tasks"]}


# ---------------------------------------------------------------- how far they've got
def test_watching_how_far_it_got_isnt_using_onenas(cl, monkeypatch):
    """Settings asks every second or two while a model downloads, and the iPhone app while there's something
    to go. Each time counted as somebody using OneNAS, and the work they were watching held off for that."""
    from onenas import background, db

    def held_off_by(path):
        monkeypatch.setattr(background, "_last_seen", 0.0)
        with db.connect() as c:
            db.set_state(c, "ui_seen", "0")
        assert cl.get(path).status_code == 200, path
        with db.connect() as c:
            return background.busy(c)                      # what the worker looks at before the heavy jobs
    assert [p for p in ("/api/meaning", "/api/pictures", "/api/pictures/chip") if held_off_by(p)] == []
    assert held_off_by("/api/pictures/search?q=dog") and held_off_by("/api/browse")        # somebody searching or looking around is using it


def test_a_page_that_asks_again_by_itself_isnt_somebody_using_onenas(cl, monkeypatch):
    """Status left open on a wall (it can refresh every 15 seconds), or Import watched for an evening, counted as
    somebody using OneNAS each time: thumbnails, faces and search by meaning did one batch a minute meanwhile."""
    from types import SimpleNamespace

    from onenas import api, background, db

    def held_off_by(use):
        monkeypatch.setattr(background, "_last_seen", 0.0)
        with db.connect() as c:
            db.set_state(c, "ui_seen", "0")
        said = use()
        with db.connect() as c:
            return background.busy(c), getattr(said, "status_code", 200)
    add_addons(("ai", "docedit", "remote"))                                       # whose pages some of these are
    asked = {p: held_off_by(lambda p=p: cl.get(p)) for p in api.WATCHED}
    assert {p: got for p, got in asked.items() if got != (False, 200)} == {}      # each of them is a page's own question
    assert held_off_by(lambda: cl.get("/api/moves"))[0]                            # opening History isn't
    assert held_off_by(lambda: api._to_record(SimpleNamespace(method="POST", headers={}), "/api/import"))[0]       # and neither is a button on such a page


BILL = "Statement for March 2026. Total amount due $131.60."


def test_whats_to_go_is_counted_only_while_its_being_done(cl, monkeypatch):
    """Search by meaning was counted after it was turned off too, photo search without its model too. Neither job works then."""
    from onenas import config, meaning, pictures
    _add("Docs/bill.pdf", text_content=BILL)
    _add("Photos/dog.jpg")
    for part, switch, path in ((meaning, "MEANING_SEARCH", "/api/meaning"), (pictures, "PICTURE_SEARCH", "/api/pictures")):
        left = {}
        for on, here in ((True, True), (True, False), (False, True), (False, False)):
            monkeypatch.setattr(config, switch, on)
            monkeypatch.setattr(part, "ready", lambda here=here: here)
            d = cl.get(path).json()
            assert (d["on"], d["ready"]) == (on, here)
            left[on, here] = d["left"]
        assert left == {(True, True): 1, (True, False): None, (False, True): None, (False, False): None}, path


# ---------------------------------------------------------------- one download at a time
class Net:
    """Stands in for where search by meaning's model comes from: two small files. The first one asked for comes in
    two halves, with half a second in between for somebody else to have started on it too."""

    def __init__(self, monkeypatch, folder):
        import requests
        from onenas import meaning
        self.files = {"nomic-embed-text-v1.5.onnx": b"the model " * 900, "nomic-embed-text-v1.5.txt": b"roof\n##ing\n" * 90}
        self.folder, self.asked, self.began, self.two = folder, [], threading.Event(), threading.Event()
        monkeypatch.setenv("MEANING_MODEL", str(folder))
        monkeypatch.setattr(meaning, "FILES", {k: (n, n, len(self.files[n]), hashlib.sha256(self.files[n]).hexdigest()) for k, n in zip(("model", "words"), self.files)})
        monkeypatch.setattr(meaning, "_get", {"running": False, "done": 0, "error": None})
        monkeypatch.setattr(requests, "get", self.get)

    def get(self, url, **kw):
        net, name = self, url.rsplit("/", 1)[1]

        class R:
            def raise_for_status(self): pass
            def json(self): return {"models": [{"name": "gemma4:e2b"}]}        # the AI's own model is here already
            def iter_content(self, n):
                body, alone = net.files[name], not net.began.is_set()
                net.asked.append(name)
                (net.began if alone else net.two).set()
                yield body[:len(body) // 2]
                if alone:
                    net.two.wait(0.5)
                yield body[len(body) // 2:]
            def __enter__(self): return self
            def __exit__(self, *a): pass
        return R()

    def right(self):
        """Each file asked for once, here, whole, and nothing left over."""
        assert self.asked == list(self.files)
        assert {p.name: p.read_bytes() for p in self.folder.iterdir()} == self.files


def test_two_downloads_of_one_model_dont_write_into_the_same_file(monkeypatch, tmp_path):
    """The second emptied the file the first was writing, whichever was done first took it away, and the other
    ended in "No such file or directory"."""
    from onenas import meaning
    net, wrong = Net(monkeypatch, tmp_path), []

    def fetch():
        try:
            meaning.download()
        except Exception as e:
            wrong.append(repr(e))
    both = [threading.Thread(target=fetch) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(10)
    assert wrong == []
    net.right()


@pytest.mark.parametrize("first", ["the AI", "Turn on"])
def test_setting_up_the_ai_and_turn_on_share_one_download(monkeypatch, tmp_path, first):
    """Setting up the AI on this NAS downloads search by meaning's model as its last step, without a look at whether
    Settings is at it. The one that lost said "No such file or directory": the AI's set-up stopped there, or Turn on did."""
    from onenas import config, meaning
    reset_db()
    monkeypatch.setenv("STATE_DIR", str(tmp_path / "state"))
    for k in ("OLLAMA_URL", "OLLAMA_MODEL", "VISION_MODEL", "SENSITIVE_CHECK", "MEANING_SEARCH"):
        monkeypatch.setattr(config, k, getattr(config, k))                     # put back afterwards
    cl = client(addons=("ai",))
    from addon_ai import local
    monkeypatch.setattr(local, "_up", {"running": False, "step": "", "pct": None, "error": None})
    monkeypatch.setattr(local, "bring_up", lambda: None)                       # started below, when it's its turn
    assert cl.post("/api/ai/local", json={"on": True}).json()["local"]["on"]
    models = tmp_path / "models"
    net, ai = Net(monkeypatch, models), threading.Thread(target=local._go)
    starts = [ai.start, lambda: cl.post("/api/meaning/setup")]
    for start in (starts if first == "the AI" else starts[::-1]):
        start()
        assert net.began.wait(5)                                               # it has begun on the model
    ai.join(10)
    for _ in range(200):
        d = cl.get("/api/meaning").json()
        if not d["downloading"]:
            break
        time.sleep(0.05)
    assert (local._up["error"], d["error"], d["ready"], d["downloading"]) == (None, None, True, False)
    assert cl.get("/api/ai").json()["local"]["step"] == "ready"
    net.right()


def test_what_went_wrong_is_over_once_the_model_is_here(cl, monkeypatch, tmp_path):
    """The line dropped under Turn on, and the AI's set-up, which had waited for it, got the model after all: Settings
    said "On", and beside it "Couldn't download it", until OneNAS was restarted."""
    import requests
    from onenas import config, meaning
    monkeypatch.setattr(config, "MEANING_SEARCH", True)
    net = Net(monkeypatch, tmp_path)

    def look():
        d = cl.get("/api/meaning").json()
        return d["on"], d["ready"], d["downloading"], d["error"]
    with monkeypatch.context() as m:
        def dropped(*a, **kw):
            raise requests.ConnectionError("the line dropped")
        m.setattr(requests, "get", dropped)
        assert cl.post("/api/meaning/setup").json() == {"ok": True}
        for _ in range(100):
            if not look()[2]:
                break
            time.sleep(0.05)
    assert look() == (True, False, False, "Couldn't download it: the line dropped")
    net.two.set()                                                              # nobody to wait for
    meaning.download()                                                         # as the AI's set-up does, last
    assert look() == (True, True, False, None)
    net.right()


class Together(dict):
    """What's noted of a download, for two who look at the same instant whether one is running: each look waits a
    moment for the other's. (If the other is kept out until this one has noted its start, it's alone and goes on.)"""

    def __init__(self, was):
        super().__init__(was)
        self.both = threading.Barrier(2)

    def __getitem__(self, key):
        v = super().__getitem__(key)
        if key in ("running", "at"):                                           # (the chip's is also looked at for when it was last tried)
            try:
                self.both.wait(0.3)
            except threading.BrokenBarrierError:
                pass
        return v


@pytest.mark.parametrize("which", ["search by meaning", "photo search", "the graphics chip"])
def test_pressed_twice_at_the_same_instant_one_download_starts(monkeypatch, which):
    from onenas import meaning, pictures
    enough = threading.Event()

    def download(*a):
        enough.wait(10)
        raise RuntimeError("the test has seen enough")                         # so nothing is turned on after it
    monkeypatch.setattr(meaning, "download", download)
    monkeypatch.setattr(pictures, "download", download)
    monkeypatch.setattr(pictures, "_fetch", download)
    for name, says in (("_chip_asked", True), ("ready", True), ("chip_ready", False)):
        monkeypatch.setattr(pictures, name, lambda says=says: says)
    part, noted, press, thread = {"search by meaning": (meaning, "_get", meaning.setup, "meaning-download"),
                                  "photo search": (pictures, "_get", pictures.setup, "clip-download"),
                                  "the graphics chip": (pictures, "_chip_get", pictures.chip_model, "chip-model")}[which]
    monkeypatch.setattr(part, noted, Together({"running": False, "done": 0, "error": None, "at": 0.0}))
    two = [threading.Thread(target=press) for _ in range(2)]
    for t in two:
        t.start()
    for t in two:
        t.join(5)
    begun = [t for t in threading.enumerate() if t.name == thread]
    enough.set()
    for t in begun:
        t.join(5)
    assert len(begun) == 1


# ---------------------------------------------------------------- Tasks
def test_tasks_says_which_jobs_wait_while_onenas_is_in_use(cl, monkeypatch):
    """Sorting the library and learning what's in photos wait for a quiet moment as thumbnails do, but Tasks said "Next in line"."""
    from onenas import config, db, pictures, tasks
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    monkeypatch.setattr(pictures, "ready", lambda: True)
    _add("Photos/dog.jpg")
    _add("Movies/Harbor Story (2021).mkv")
    for seen, why in ((time.time(), "Waits while someone is using OneNAS"), (0, "Next in line")):
        with db.connect() as c:
            db.set_state(c, "ui_seen", str(int(seen)))
        t = _tasks(cl)
        assert {k: (t[k]["state"], t[k]["why"]) for k in ("thumbs", "library", "pictures")} == dict.fromkeys(("thumbs", "library", "pictures"), ("waiting", why))
    # the jobs that come after the wait in the worker's two loops, and no others. "small" is many jobs, most of them before it
    w = open(os.path.join(ROOT, "app", "onenas", "worker.py")).read()
    held = set()
    for loop in ("connections_loop", "long_loop"):
        after = w.split(f"def {loop}():")[1].split("\ndef ")[0].split("background.wait_while_busy(conn)")[1]
        held |= set(re.findall(r'tasks\.run\w*\("(\w+)"', after))
    assert held > {"thumbs", "transcribe"} and set(tasks.HEAVY) == held - {"small"}


def test_tasks_counts_the_files_search_by_meaning_has_still_to_learn(cl, monkeypatch):
    """Turned on with thousands of files read before: Tasks had the job under "Done for now", without a number or the time left."""
    from onenas import config, db, meaning, reading
    monkeypatch.setattr(config, "MEANING_SEARCH", True)
    monkeypatch.setattr(meaning, "ready", lambda: True)
    monkeypatch.setattr(meaning, "vector", lambda text, kind="document": [0.1] * config.EMBED_DIM)
    for n in range(4):
        _add(f"Docs/bill {n}.pdf", text_content=BILL)
    _add("Docs/Notiz.pdf", text_content="Überweisung für die Müllabfuhr im März")            # 38 letters, 42 bytes
    _add("Docs/blank.pdf", text_content="Page 1 of 1")                                       # nothing to learn from
    _add("Docs/new.pdf", text_content=BILL, status="extracted")                              # learned when it's read
    with db.connect() as c:
        db.set_state(c, "ui_seen", "0")
        c.execute("INSERT INTO task_counts (key, slot, n) VALUES ('meaning', now() - interval '20 minutes', 100)")
    t = _tasks(cl)["meaning"]
    assert (t["state"], t["why"], t["left"], t["eta"]) == ("waiting", "Next in line", 5, 180)
    assert cl.get("/api/meaning").json()["left"] == 5                                        # what Settings says
    with db.connect() as c:
        assert [reading.embed_older(c, 3) for _ in range(3)] == [3, 2, 0]                    # what the job does
    t = _tasks(cl)["meaning"]
    assert (t["state"], t["left"], t["eta"]) == ("idle", 0, None)


def test_tasks_follows_when_smart_features_are_turned_on_and_off(cl, monkeypatch):
    """What's waiting is kept until a file changes, and turning them on changes none: looked at just before, Tasks went
    on saying "Done for now" of both. Of search by meaning it also said that when it isn't set up at all."""
    from onenas import config, meaning, pictures, reading
    monkeypatch.setenv("ONENAS_MEMO", "1")                                                   # kept, as on a NAS
    _add("Docs/bill.pdf", text_content=BILL)
    _add("Photos/dog.jpg")
    here = {"model": False}
    monkeypatch.setattr(config, "MEANING_SEARCH", True)
    monkeypatch.setattr(config, "PICTURE_SEARCH", False)
    monkeypatch.setattr(meaning, "ready", lambda: here["model"])
    monkeypatch.setattr(pictures, "ready", lambda: here["model"])

    def looks():
        t = {t["key"]: t for t in cl.get("/api/tasks").json()["tasks"]}
        return {k: (t[k]["state"], t[k]["left"]) for k in ("meaning", "pictures")}
    assert looks() == {"meaning": ("off", None), "pictures": ("off", None)}
    here["model"] = True                                                                     # as when their downloads are done
    monkeypatch.setattr(config, "PICTURE_SEARCH", True)
    assert looks() == {"meaning": ("waiting", 1), "pictures": ("waiting", 1)}
    monkeypatch.setattr(config, "MEANING_SEARCH", False)
    monkeypatch.setattr(config, "PICTURE_SEARCH", False)
    assert looks() == {"meaning": ("off", None), "pictures": ("off", None)}
    monkeypatch.setattr(reading, "ai", lambda: SimpleNamespace(can_embed=lambda: True))      # an AI on another computer does it as it reads
    assert looks()["meaning"] == ("idle", None)


def test_tasks_says_what_isnt_set_up_when_a_model_or_the_ai_is_missing(cl, monkeypatch):
    """Turned on, but nobody can do it here. A settings file brings photo search to a new NAS without its model: "Done for now".
    Checking for sensitive photos is on from the start, and without an AI to look at them it was "Next in line" for good."""
    from onenas import config, db, media_text, pictures, reading, sensitive
    from onenas.connectors import immich
    monkeypatch.setenv("ONENAS_MEMO", "1")                                                   # kept, as on a NAS
    monkeypatch.setattr(immich, "enabled", lambda: True)
    for switch in ("PICTURE_SEARCH", "SENSITIVE_CHECK", "PHOTO_CAPTIONS"):
        monkeypatch.setattr(config, switch, True)
    _add("Photos/dog.jpg")
    here = {"model": False, "ai": None}
    monkeypatch.setattr(pictures, "ready", lambda: here["model"])
    monkeypatch.setattr(reading, "ai", lambda: here["ai"])

    def looks():
        t = {t["key"]: t for t in cl.get("/api/tasks").json()["tasks"]}
        return {k: (t[k]["state"], t[k]["left"]) for k in ("pictures", "sensitive", "captions")}
    assert looks() == dict.fromkeys(("pictures", "sensitive", "captions"), ("off", None))
    with db.connect() as c:
        assert [job(c) for job in (pictures.next_batch, sensitive.next_batch, media_text.captions_next)] == [0, 0, 0]       # what the jobs do
    here.update(model=True, ai=SimpleNamespace(can_embed=lambda: False))
    assert looks() == {"pictures": ("waiting", 1), "sensitive": ("waiting", 1), "captions": ("waiting", None)}         # Immich doesn't say how many
