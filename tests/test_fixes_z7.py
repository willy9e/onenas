"""Fixes to the times that Ask and changes made by asking understand, to the AI's address when something else answers there,
to rules and automations, and to what a search says of itself."""
import io
import json
import os
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from test_fixes_y5 import HVAC, MAY, _ask, _bills, _dirs, _file, _full, _hear, _hvac, _nas, _ok, _plan, _rows, _Says, _tested, _total, ai  # noqa: F401

FIRST = HVAC[0]                         # "before May" begins with the first bill there is

# ---------------------------------------------------------------- the time a total is asked for: said on Monday 15 June 2026
NAMED = [
    # a month by its name: without a year, the last one that has begun
    ("in May", [MAY]), ("in may", [MAY]), ("for the month of May", [MAY]), ("last May", [MAY]), ("in June", [("2026-06-01", "2026-06-30")]), ("in December", [("2025-12-01", "2025-12-31")]),
    ("in June 2025", [("2025-06-01", "2025-06-30")]), ("in June of last year", [("2025-06-01", "2025-06-30")]), ("in Sept. 2025", [("2025-09-01", "2025-09-30")]),
    ("since March", [("2026-03-01", "2026-06-30")]), ("since the beginning of May", [("2026-05-01", "2026-06-30")]), ("from May on", [("2026-05-01", "2026-06-30")]),
    ("before May", [(FIRST, "2026-04-30")]), ("until the end of April", [(FIRST, "2026-04-30")]), ("after May", [("2026-06-01", "2026-06-30")]),
    ("from March to May", [("2026-03-01", "2026-05-31")]), ("between November and April", [("2025-11-01", "2026-04-30")]), ("from September to December 2025", [("2025-09-01", "2025-12-31")]),
    ("in March and April", [("2026-03-01", "2026-04-30")]), ("in December and May", [("2025-12-01", "2025-12-31"), MAY]), ("in June 2023 and 2024", [("2023-06-01", "2023-06-30"), ("2024-06-01", "2024-06-30")]),
    # quarters and halves
    ("last quarter", [("2026-01-01", "2026-03-31")]), ("this quarter", [("2026-04-01", "2026-06-30")]), ("in Q1 2026", [("2026-01-01", "2026-03-31")]), ("in Q4", [("2025-10-01", "2025-12-31")]),
    ("in the third quarter of 2025", [("2025-07-01", "2025-09-30")]), ("in the first half of 2025", [("2025-01-01", "2025-06-30")]),
    # days
    ("yesterday", [("2026-06-14", "2026-06-14")]), ("today", [("2026-06-15", "2026-06-15")]), ("since yesterday", [("2026-06-14", "2026-06-15")]), ("on May 16", [("2026-05-16", "2026-05-16")]),
    ("on the 30th of April", [("2026-04-30", "2026-04-30")]), ("on June 14, 2025", [("2025-06-14", "2025-06-14")]), ("from April 30 to May 16", [("2026-04-30", "2026-05-16")]),
    # and counted from today
    ("a month ago", [MAY]), ("two weeks ago", [("2026-05-31", "2026-06-06")]), ("since two months ago", [("2026-04-15", "2026-06-15")]), ("more than a year ago", [(FIRST, "2025-06-14")]),
    ("the past 2 yrs", [("2024-06-15", "2026-06-15")]), ("in the past quarter", [("2026-03-15", "2026-06-15")]), ("year to date", [("2026-01-01", "2026-06-15")]), ("this month to date", [("2026-06-01", "2026-06-15")])]


def test_a_total_is_of_the_month_the_quarter_or_the_day_it_names(ai, monkeypatch):  # noqa: F811
    """ "How much did I spend on HVAC in May?" looked for the word "may" in the bills, found none, and the AI was told as a
    fact that it came to $0.00. "In Q1 2026" was all of 2026."""
    _hvac()
    sent, wrong = _hear(monkeypatch), {}
    for when, days in NAMED:
        sent.clear()
        t = _total(ai, f"How much did I spend on HVAC {when}?")
        if (got := (t["sum"], t["words"], t["years"], t["days"])) != (_bills(*days), ["hvac"], [], [list(d) for d in days]):
            wrong[when] = got
        told = " and ".join(f"on {a}" if a == b else f"from {a} to {b}" for a, b in days)
        if f"that mention hvac {told}: ${_bills(*days):,.2f} in all" not in sent[0]:
            wrong[when + ", as the AI is told"] = sent[0][sent[0].find("Total OneNAS worked out"):][:200]
    assert not wrong
    # a year is still a year, also when it's said in another way
    for when, years in (("a year ago", [2025]), ("two years ago", [2024]), ("since the start of the year", [2026]), ("from 2024 to date", [2024, 2025, 2026])):
        t = _total(ai, f"How much did I spend on HVAC {when}?")
        assert (t["sum"], t["words"], t["years"], t["days"]) == (_bills(years=years), ["hvac"], years, []), when


def test_a_time_that_isnt_understood_gives_no_total(ai, monkeypatch):  # noqa: F811
    """It was looked for as a word, and what came of that, $0.00, went to the AI as a number to use."""
    _hvac()
    sent = _hear(monkeypatch)
    for when in ("last summer", "over the holidays", "on the 14th", "in the last week of May", "around Easter"):
        sent.clear()
        lines = _ask(ai, f"How much did I spend on HVAC {when}?")
        assert not any("totals" in x for x in lines) and len(sent) == 1 and "Total OneNAS worked out" not in sent[0] and "$0.00" not in sent[0], when
    # what something costs today isn't what came in on this day
    assert not any("totals" in x for x in _ask(ai, "How much does a filter for the HVAC cost today?"))
    # a word that's in the documents is still found there, and one that isn't still comes to nothing
    _file("Bills/tune-up.pdf", title="HVAC summer tune-up", text_content="HVAC summer tune-up", amount=89, doc_date="2025-07-01")
    assert _total(ai, "How much was the summer tune-up for the HVAC?")["sum"] == 89
    t = _total(ai, "How much did I spend on plumbing?")
    assert (t["n"], t["sum"], t["words"]) == (0, 0.0, ["plumbing"])


def test_a_name_that_could_be_a_month_is_a_word(ai):  # noqa: F811
    """Only what says a time for certain is taken for one."""
    for name, text in (("April Smith", "Babysitting, April Smith"), ("March of Dimes", "Donation to the March of Dimes"), ("Audi", "Audi Q3, service"), ("May Company", "May Company, shoes")):
        _file(f"Bills/{name}.pdf", title=name, text_content=text, amount=30, doc_date="2024-08-01")
    for q, words in (("How much did I pay April Smith?", ["april", "smith"]), ("How much did I pay to March of Dimes?", ["march", "dimes"]), ("How much did the service of the Audi Q3 cost?", ["service", "audi"]),
                     ("How much did I spend at the May Company?", ["may", "company"]), ("How much was paid for April Smith last year or in 2024?", ["april", "smith"])):
        t = _total(ai, q)
        assert (t["sum"], t["words"], t["days"]) == (30, words, []), q


def test_the_days_are_right_on_any_day():
    """The end of a month, a leap day, the first day of a year."""
    from onenas import times
    for said_on, said, days in (("2024-02-29", "since a year ago", ("2023-02-28", "2024-02-29")), ("2024-02-29", "in February", ("2024-02-01", "2024-02-29")), ("2024-02-29", "in February 2023", ("2023-02-01", "2023-02-28")),
                                ("2024-02-29", "on February 29", ("2024-02-29", "2024-02-29")), ("2026-06-15", "on February 29", ("2024-02-29", "2024-02-29")), ("2026-03-31", "a month ago", ("2026-02-01", "2026-02-28")),
                                ("2026-03-31", "since a month ago", ("2026-02-28", "2026-03-31")), ("2026-01-01", "yesterday", ("2025-12-31", "2025-12-31")), ("2026-01-01", "last quarter", ("2025-10-01", "2025-12-31")),
                                ("2026-01-01", "last month", ("2025-12-01", "2025-12-31")), ("2026-01-01", "in December", ("2025-12-01", "2025-12-31")), ("2026-01-01", "in January", ("2026-01-01", "2026-01-31")),
                                ("2026-01-01", "since November", ("2025-11-01", "2026-01-31")), ("2026-01-05", "from December 20 to January 5", ("2025-12-20", "2026-01-05")), ("2026-12-31", "this quarter", ("2026-10-01", "2026-12-31"))):
        years, got, rest = times.read(None, f"bills {said}", date.fromisoformat(said_on))
        assert ([(a.isoformat(), b.isoformat()) for a, b in got], years, rest.split()) == ([days], set(), ["bills"]), (said_on, said)


# ---------------------------------------------------------------- and the time of a change that's asked for
def _ids(*stretches, years=()):
    """The bills of these stretches of days, and of these years."""
    ids = {r["d"].isoformat(): r["id"] for r in _rows("SELECT id, doc_date AS d FROM items WHERE path LIKE 'Bills/hvac%%'")}
    return sorted(i for day, i in ids.items() if int(day[:4]) in years or any(a <= day <= b for a, b in stretches))


def test_a_change_is_of_the_time_it_names(ai):  # noqa: F811
    """ "Tag the HVAC bills from last month as repairs" looked for the words "last" and "month" in the files. It offered
    nothing, or an old letter that has them."""
    _hvac()
    _dirs("Taxes")
    old = _file("Letters/reminder.pdf", title="HVAC reminder", text_content="Your HVAC bill from last month is open, and so is that of May. Paid yesterday, this quarter", doc_date="2019-02-02")
    june = ("2026-06-01", "2026-06-30")
    for text, days, years in (("tag the HVAC bills from last month as repairs", [MAY], []), ("move last month's HVAC bills to Taxes", [MAY], []), ("tag this month's HVAC bills as repairs", [june], []),
                              ("set the category of the HVAC bills from last month to Home", [MAY], []), ("tag all HVAC bills since March as repairs", [("2026-03-01", "2026-06-30")], []),
                              ("tag the HVAC bills from the last three months as repairs", [("2026-03-15", "2026-06-15")], []), ("move the HVAC bills from yesterday to Taxes", [("2026-06-14", "2026-06-14")], []),
                              ("tag the HVAC bills from May as repairs", [MAY], []), ("tag the HVAC bills in Q4 2025 as repairs", [("2025-10-01", "2025-12-31")], []), ("tag last year's HVAC bills as repairs", [], [2025]),
                              ("tag the HVAC bills from 2016 and last month as repairs", [MAY], [2016]),
                              # years as they were
                              ("tag the 2025 HVAC bills as repairs", [], [2025]), ("move all HVAC bills from 2023 to 2025 to Taxes", [], [2023, 2024, 2025])):
        a = _plan(ai, text)
        assert old not in a["ids"] and (sorted(a["ids"]), a["day"]) == (_ids(*days, years=years), "2026-06-15") and a["ids"], text
    # the letter is one of those that are as old as this
    assert sorted(_plan(ai, "tag the HVAC bills older than two years as old")["ids"]) == sorted([*_ids((FIRST, "2024-06-14")), old])
    # with nothing but a time it's all there is of it, as with a year
    note = _file("In/note.txt", title="Note", doc_date="2026-05-20")
    assert sorted(_plan(ai, "move everything from last month to Taxes")["ids"]) == sorted([*_ids(MAY), note])
    # a file with no date on it goes by the day it last changed
    scan = _file("In/hvac scan.pdf", title="HVAC repair", text_content="HVAC repair bill", mtime="2026-05-09T12:00:00Z")
    assert sorted(_plan(ai, "tag the HVAC bills from last month as repairs")["ids"]) == sorted([*_ids(MAY), scan])
    # and what's said yes to is what was shown
    ids = _plan(ai, "tag the HVAC bills from last month as repairs")["ids"]
    assert _ok(ai.post("/api/ask/apply", json={"text": "tag the HVAC bills from last month as repairs", "ids": [*ids, old], "day": "2026-06-15"}))["done"] == len(ids)
    assert sorted(r["id"] for r in _rows("SELECT id FROM items WHERE 'repairs' = ANY(tags)")) == sorted(ids)


def test_a_yes_after_midnight_is_for_the_files_that_were_shown(ai, monkeypatch):  # noqa: F811
    """ "Last month" is another one a day later: a list made on the last evening of June and approved on the first of July
    would have changed none of the files that it showed."""
    from onenas import ask_actions, times
    _hvac()
    text = "tag the HVAC bills from last month as repairs"

    def on(y, m, d):
        class Day(date):
            @classmethod
            def today(cls):
                return cls(y, m, d)
        for at in (ask_actions, times):
            monkeypatch.setattr(at, "date", Day)
    on(2026, 6, 30)
    a = _plan(ai, text)
    assert a["ids"] and sorted(a["ids"]) == _ids(MAY)
    on(2026, 7, 1)
    done = _ok(ai.post("/api/ask/apply", json={"text": text, "ids": a["ids"], "day": a["day"]}))
    assert (done["done"], done["failed"]) == (len(a["ids"]), 0)
    # asked again on that day, it's June
    assert sorted(_plan(ai, text)["ids"]) == _ids(("2026-06-01", "2026-06-30"))
    # an app that doesn't send the day yet, or sends no day, gets the day it is
    for more in ({}, {"day": None}, {"day": "yesterday"}, {"day": ["2026-06-30"]}):
        assert _ok(ai.post("/api/ask/apply", json={"text": text, "ids": _ids(("2026-06-28", "2026-06-28")), **more}))["message"], more
    assert "day: m.action.day" in _web("ask.ts")


def _web(name):
    import os
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "web", "src", name), encoding="utf-8") as f:
        return f.read()


def test_the_files_of_a_time_go_where_the_rest_of_the_sentence_says(ai):  # noqa: F811
    """ "Move the bills in 2024 to Taxes" was refused: "There's no folder called “2024 to Taxes”"."""
    _hvac()
    _dirs("Taxes", "My Documents", "2024 to 2025", "May")
    for text, target, days, years in (("move the HVAC bills in 2025 to Taxes", "Taxes", [], [2025]), ("move the HVAC bills in May to Taxes", "Taxes", [MAY], []), ("put the HVAC bills in 2023 to 2025 into the Taxes folder", "Taxes", [], [2023, 2024, 2025]),
                                      ("move the HVAC bills in the last three months to My Documents, please", "My Documents", [("2026-03-15", "2026-06-15")], []), ("file the HVAC bills in Q4 under Taxes/2025", "Taxes/2025", [("2025-10-01", "2025-12-31")], []),
                                      ("set the category of the HVAC bills from March to May to Home", "Home", [("2026-03-01", "2026-05-31")], []), ("set the category of the HVAC bills from 2023 to 2025 to Home", "Home", [], [2023, 2024, 2025]),
                                      # a folder that's called like a time is still one
                                      ("move the HVAC bills in 2024 to 2025", "2024 to 2025", [(FIRST, HVAC[-1])], []), ("put the HVAC bills in May", "May", [(FIRST, HVAC[-1])], []), ('move the HVAC bills in 2025 to "May"', "May", [], [2025])):
        a = _plan(ai, text)
        assert (a["target"], sorted(a["ids"])) == (target, _ids(*days, years=years)), text
    r = ai.post("/api/ask/plan", json={"text": "move the HVAC bills in Rentals to Taxes"})      # and one that isn't there is still said
    assert r.status_code == 400 and "Rentals to Taxes" in r.json()["detail"]


# ---------------------------------------------------------------- the AI's address, when something else answers there
@pytest.fixture()
def at():
    """Makes an address on this computer where something answers every request with `answer(handler)`, after what was sent
    has been read. at.asked lists what was asked of it."""
    servers = []

    class Handler(BaseHTTPRequestHandler):
        def _any(self):
            sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            address.asked.append(self.path)
            self.server.answer(self, sent)
        do_GET = do_POST = _any

        def log_message(self, *a):
            pass

    def address(answer):
        s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        s.answer, s.daemon_threads = answer, True
        servers.append(s)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{s.server_port}"
    address.asked = []
    yield address
    for s in servers:
        s.shutdown()
        s.server_close()


def _sends(body, status=200, kind="text/html", **headers):
    def answer(h, _sent):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        h.send_response(status)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(b)), **headers}.items():
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(b)
    return answer


PAGE = b"<!doctype html><title>Router</title><h1>Sign in</h1>"
OTHERS = {"a router's page": _sends(PAGE), "a page that isn't there": _sends(PAGE, 404), "a password asked": _sends(PAGE, 401), "what stands before Ollama, which is off": _sends(PAGE, 502),
          "another program's own": _sends({"status": "ok"}, kind="application/json"), "another program's no": _sends({"error": "no such address"}, 404, "application/json"),
          "a list": _sends([1, 2], kind="application/json"), "nothing": _sends(b"")}
LETTER = "Dear Ann, the roof was repaired by the company, and the bill is in the mail. " * 5


def _batch(times=1):
    """Has the worker read what waits, as it does: what became of each turn."""
    from onenas import db, reading
    said = []
    with db.connect() as c:
        for _ in range(times):
            try:
                said.append(reading.process_batch(c, [], 10))
            except reading.AIDown as e:
                said.append(str(e))
    return said


@pytest.mark.parametrize("many", [1, 3])
@pytest.mark.parametrize("answer", OTHERS.values(), ids=OTHERS)
def test_files_wait_while_another_program_answers_at_the_ais_address(ai, monkeypatch, at, answer, many):  # noqa: F811
    """They failed one after another, "ai: Expecting value: line 1 column 1", and after their third try stayed like that until
    somebody pressed Retry errors. Check now said "It's answering"."""
    from onenas import config, db, meaning
    url = at(answer)
    monkeypatch.setattr(config, "OLLAMA_URL", url)
    monkeypatch.setattr(config, "AI_PARALLEL", many)
    monkeypatch.setattr(meaning, "ready", lambda: False)
    for n in range(3):
        _file(f"Docs/letter {n}.pdf", b"%PDF", status="extracted", text_content=LETTER)
    was = _rows("SELECT id, status, error, tries FROM items ORDER BY id")
    assert _batch(2) == [f"something answers at {url}, but not as Ollama does"] * 2
    assert _rows("SELECT id, status, error, tries FROM items ORDER BY id") == was and was[0]["status"] == "extracted"
    with db.connect() as c:
        db.set_state(c, "ai_ok", "0")
    said = _ok(ai.post("/api/ai/check", json={}))
    assert said == {"ok": False, "message": f"Something answers at {url}, but not as Ollama does. It may be another program's address, or another port: Ollama's is 11434 unless it was changed."}
    with db.connect() as c:
        assert db.get_state(c, "ai_check") != "1"
    # a search by meaning says it isn't answering, and shows the matches by words
    r = _ok(ai.get("/api/search", params={"q": "roof", "mode": "semantic"}))
    assert len(r["results"]) == 3 and r["note"] == "Search by meaning isn't answering right now, so these are matches by words."
    # with Ollama back at the address, they're read
    from conftest import os as env
    monkeypatch.setattr(config, "OLLAMA_URL", env.environ["OLLAMA_URL"])
    assert _ok(ai.post("/api/ai/check", json={}))["ok"] is True and _batch() == [3]
    assert {r["status"] for r in _rows("SELECT status FROM items")} == {"done"}


@pytest.mark.parametrize("many", [1, 3])
def test_a_file_the_ai_itself_fails_at_is_one_files_failure(ai, monkeypatch, at, many):  # noqa: F811
    """Nonsense written by the model, and a no of Ollama's own: neither says that the AI is away."""
    from onenas import config, meaning

    def ollama(h, sent):
        if h.path == "/api/version":
            return _sends({"version": "0.12.3"}, kind="application/json")(h, sent)
        text = json.loads(sent)["messages"][-1]["content"]
        if "nonsense.pdf" in text:
            return _sends({"message": {"role": "assistant", "content": '{"summary": "and then, and then'}}, kind="application/json")(h, sent)
        if "too big.pdf" in text:
            return _sends({"error": "model requires more system memory (9.1 GiB) than is available"}, 500, "application/json")(h, sent)
        return _sends({"message": {"role": "assistant", "content": '{"summary": "A letter about the roof."}'}}, kind="application/json")(h, sent)
    monkeypatch.setattr(config, "OLLAMA_URL", at(ollama))
    monkeypatch.setattr(config, "AI_PARALLEL", many)
    monkeypatch.setattr(meaning, "ready", lambda: False)
    from addon_ai import ollama as o
    monkeypatch.setattr(o, "can_embed", lambda: False)
    for name in ("nonsense.pdf", "fine.pdf", "too big.pdf"):
        _file(f"Docs/{name}", b"%PDF", status="extracted", text_content=LETTER)
    assert _batch() == [3]
    got = {r["name"]: (r["status"], r["summary"], (r["error"] or "")[:4]) for r in _rows("SELECT name, status, summary, error FROM items")}
    assert got == {"nonsense.pdf": ("error", None, "ai: "), "fine.pdf": ("done", "A letter about the roof.", ""), "too big.pdf": ("error", None, "ai: ")}
    assert _ok(ai.post("/api/ai/check", json={}))["ok"] is True


def test_another_programs_answer_doesnt_pass_a_photo_as_harmless(ai, monkeypatch, at):  # noqa: F811
    """What another program said had neither "nudity" nor "sexual" in it, so every photo was checked, and none sensitive."""
    from PIL import Image

    import requests
    from addon_ai import ollama
    from onenas import config, db, sensitive
    pic = io.BytesIO()
    Image.new("RGB", (64, 48), "navy").save(pic, "JPEG")
    photo = _file("Photos/shore.jpg", pic.getvalue())
    monkeypatch.setattr(config, "SENSITIVE_CHECK", True)
    for name in ("another program's own", "a router's page", "a list"):
        monkeypatch.setattr(config, "OLLAMA_URL", at(OTHERS[name]))
        for look in (ollama.caption, ollama.sensitive):
            with pytest.raises(requests.RequestException):       # as from a computer that's off
                look(pic.getvalue())
        with db.connect() as c:
            assert sensitive.next_batch(c) == 0, name
        assert _rows("SELECT sensitive, sensitive_by FROM items WHERE id = %s", photo) == [{"sensitive": None, "sensitive_by": None}], name


def _camera(h, _sent):
    """A camera's live picture: one frame after another, for as long as somebody looks."""
    h.send_response(200)
    h.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
    h.end_headers()
    end = time.monotonic() + 15
    try:
        while time.monotonic() < end:
            h.wfile.write(b"--frame\r\n" + b"x" * 1000)
            h.wfile.flush()
            time.sleep(0.02)
    except OSError:
        h.server.hung_up = True


@pytest.mark.parametrize("stops_at", ["a time", "a size"])
def test_an_address_that_never_stops_sending_isnt_waited_for(ai, monkeypatch, at, stops_at):  # noqa: F811
    """Test, on the AI page, and System check waited as long as it went on, and the reading of files with them."""
    from addon_ai import check, models, ollama
    from onenas import config
    real = ollama.within
    if stops_at == "a size":
        monkeypatch.setattr(ollama, "MOST_SENT", 20_000)
    else:
        for where in (ollama, models):
            monkeypatch.setattr(where, "within", lambda seconds: real(0.5))
    url = at(_camera)
    monkeypatch.setattr(config, "OLLAMA_URL", url)
    _file("Docs/letter.pdf", b"%PDF", status="extracted", text_content=LETTER)
    for ask in (lambda: _ok(ai.post("/api/ai/test", json={"url": url}))["message"], lambda: check.check()["said"], lambda: _batch()[0], lambda: _ok(ai.post("/api/ai/check", json={}))["message"]):
        began = time.monotonic()
        assert "but not as Ollama does" in ask() and time.monotonic() - began < 5
    assert _rows("SELECT status FROM items") == [{"status": "extracted"}]


def test_a_slow_computer_with_many_models_is_still_heard_out(ai, at):  # noqa: F811
    """Its list comes in pieces, for longer than the address may be silent."""
    names = [f"model-{n:04}:latest" for n in range(1000)]

    def slowly(h, _sent):
        body = json.dumps({"models": [{"name": n, "details": {"family": "x" * 300}} for n in names]}).encode()
        h.send_response(200)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        for i in range(0, len(body), len(body) // 10 + 1):
            h.wfile.write(body[i:i + len(body) // 10 + 1])
            h.wfile.flush()
            time.sleep(0.1)
    assert _ok(ai.post("/api/ai/test", json={"url": at(slowly)})) == {"ok": True, "models": names, "message": "Connected: 1000 models installed"}

    def in_chunks(h, _sent):                    # and one that doesn't say how long its answer is
        h.protocol_version = "HTTP/1.1"
        h.send_response(200)
        h.send_header("Transfer-Encoding", "chunked")
        h.end_headers()
        for part in (b'{"models": [{"na', b'me": "gemma4:26b"}', b"]}"):
            h.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            h.wfile.flush()
            time.sleep(0.1)
        h.wfile.write(b"0\r\n\r\n")
    assert _ok(ai.post("/api/ai/test", json={"url": at(in_chunks)})) == {"ok": True, "models": ["gemma4:26b"], "message": "Connected: 1 model installed"}

    def hangs_up(h, _sent):                     # and one that breaks off in the middle
        h.send_response(200)
        h.send_header("Content-Length", "1000")
        h.end_headers()
        h.wfile.write(b'{"models": [')
    r = _ok(ai.post("/api/ai/test", json={"url": at(hangs_up)}))
    assert r["ok"] is False and r["message"].startswith("Couldn't reach http://127.0.0.1:")


def test_one_model_is_one_model(ai, monkeypatch):  # noqa: F811
    for n, said in ((0, "0 models"), (1, "1 model"), (2, "2 models")):
        assert _tested(ai, monkeypatch, _Says({"models": [{"name": f"m{i}"} for i in range(n)]}))["message"] == f"Connected: {said} installed"


# ---------------------------------------------------------------- the files an answer is made from
@pytest.mark.parametrize("nearer, reads_on", [(600, True), (100, False)], ids=["pgvector", "one from before its version 0.8"])
def test_ask_finds_what_is_in_the_folder_although_much_elsewhere_is_nearer(ai, monkeypatch, nearer, reads_on):  # noqa: F811
    """Of the 40 files of the whole NAS that are nearest to a question, those in the folder it was asked about were taken, and
    those this account may see: with enough of them elsewhere, or in somebody else's private folder, none was left, and
    Ask said that it couldn't find any files about that."""
    from contextlib import contextmanager

    import psycopg
    from onenas import config, db, reading
    from test_fixes_x5 import _accounts, _signin
    monkeypatch.setattr(reading, "embed", lambda text, kind="document": [1.0] + [0.0] * (config.EMBED_DIM - 1))
    _accounts(ai, "Mom", "Dad")
    with db.connect() as c:
        for folder, name, n, start in ((f"{config.HOMES_FOLDER}/Dad", "f", nearer, 0), ("Trip", "g", 5, 10)):       # each of Dad's is nearer than any of the trip's
            c.execute("""INSERT INTO items (path, name, ext, status, size, text_content, embedding)
                         SELECT %s || '/' || %s || g || '.txt', %s || g || '.txt', '.txt', 'done', 1, 'The house by the sea.', ('[1,' || (%s + g * 0.01)::text || repeat(',0', %s) || ']')::vector
                         FROM generate_series(1, %s) g""", (folder, name, name, start, config.EMBED_DIM - 2, n))
    real = db.connect

    @contextmanager
    def by_index():
        """The database going by its index, as it does by itself with many files, and stopping where pgvector does before its version 1.0."""
        with real() as c:
            for way in ("seqscan", "sort", "bitmapscan"):
                c.execute(f"SET enable_{way} = off")
            try:
                c.execute("SET hnsw.iterative_scan = off")
            except psycopg.Error:
                pytest.skip("this pgvector can't read on")
            try:
                yield c
            finally:
                c.execute("RESET ALL")
    from addon_ai import ask
    monkeypatch.setattr(ask.db, "connect", by_index)
    if not reads_on:                    # there it's what lies among the 400 nearest
        monkeypatch.setattr(ask, "_reads_on", lambda c: None, raising=False)
    trip = [f"g{n}.txt" for n in range(1, 6)]

    def sources(who, **more):
        found = [x["sources"] for x in _ask(who, "What did we rent up north?", **more) if "sources" in x]
        assert len(found) == 1, found
        return [s["title"] for s in found[0]]
    assert sources(ai, folder="Trip") == trip                           # it was nothing
    assert sources(_signin("Mom")) == trip                              # all she may see
    assert sources(ai) == [f"f{n}.txt" for n in range(1, 7)]            # and the owner is still shown the nearest of all


# ---------------------------------------------------------------- an automation, and what waits in Review for a file
@pytest.fixture()
def cl(tmp_path, monkeypatch):
    """Signed in as the owner, without add-ons, on a NAS of its own."""
    return _nas(tmp_path, monkeypatch)


def _robot(cl, name, waits=None, **does):
    """An automation called Bills for files with "bill" in their names, and one such file: with a suggestion that waits in
    Review when `waits` says where to. The file's number."""
    r = cl.post("/api/automations", json={"name": "Bills", "match": {"field": "name", "pattern": "bill"}, "actions": does})
    assert r.status_code == 200, r.text
    item = _file(name)
    if waits:
        _rows("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence) VALUES (%s, %s, %s, 'AI', 0.9) RETURNING id", item, name, waits)
    return item


def _round():
    """The automations' turn: what's written down for each file."""
    from onenas import automations, db
    with db.connect() as c:
        automations.next_batch(c)
    return [r["said"] for r in _rows("SELECT said FROM automation_runs ORDER BY item_id")]


def _waiting():
    return {r["from_path"]: (r["to_path"], r["reason"]) for r in _rows("SELECT from_path, to_path, reason FROM suggestions WHERE status = 'pending'")}


def _suggests(item, folder, confidence=0.9):
    """The AI is through with a file, and would put it there: as the worker goes on from that."""
    from onenas import automations, db, organize
    with db.connect() as c:
        it = c.execute("SELECT * FROM items WHERE id = %s", (item,)).fetchone()
        return organize.propose(c, it, automations.after_ai(c, item, {"confidence": confidence, "suggested_folder": folder, "suggested_name": "", "tags": [], "reason": "AI"}))


def _no_folder(c):
    import shutil
    shutil.rmtree(_full("Filed"))


def _lock(c):
    from onenas import db
    db.set_state(c, "locked_folders", json.dumps(["Filed"]))


def _said_no(c):
    c.execute("INSERT INTO suggestions (item_id, from_path, to_path, reason, confidence, status) SELECT id, path, 'Filed/' || name, 'Automation: Bills', 1, 'rejected' FROM items")


PRIVATE, OPEN = "Users/Dad/In/bill.pdf", "In/bill.pdf"
CANT = {"a private file": (PRIVATE, "Users/Dad/Paid/bill.pdf", None, {}, "a file in somebody's private folder stays in there"),
        "a private file, asking in Review": (PRIVATE, "Users/Dad/Paid/bill.pdf", None, {"review": True}, "a file in somebody's private folder stays in there"),
        "a folder that's locked": (OPEN, "Paid/bill.pdf", _lock, {"review": True}, "that folder is locked, and Review can't put anything there"),
        "a folder that's gone": (OPEN, "Paid/bill.pdf", _no_folder, {}, "There's no folder called “Filed” right now. Its drive may be unplugged, or it was renamed."),
        "a move that was turned down": (OPEN, "Paid/bill.pdf", _said_no, {"review": True}, "that was rejected in Review before"),
        "a file of an app's": ("In/Work.photoslibrary/bill.pdf", "Paid/bill.pdf", None, {}, "that's part of an app library (like a Lightroom catalog); moving it would break the app")}


@pytest.mark.parametrize("path, waits, first, does, why", CANT.values(), ids=CANT)
def test_a_move_that_cant_be_made_leaves_what_waits_in_review(cl, monkeypatch, path, waits, first, does, why):
    """The automation took the suggestion away for its own move, then couldn't make that one. The file had lost its place in
    Review, and since the AI makes no other for a file an automation has had, it stayed where it was, unsorted for good.
    For three of these it wasn't told either: "nothing left to do"."""
    from onenas import db
    if "Users/" in path:
        from test_fixes_x5 import _accounts
        _accounts(cl, "Mom", "Dad")
    _dirs("Filed", "Paid", "Users/Dad/Paid", "In")
    item = _robot(cl, path, waits, folder="Filed", add_tags=["bill"], **does)
    if first:
        with db.connect() as c:
            first(c)
    said = _round()
    assert _waiting() == {path: (waits, "AI")} and _rows("SELECT path, tags FROM items") == [{"path": path, "tags": ["bill"]}]
    assert said == [f"no move: {why}; tags #bill"]
    # and when the AI is through with the file only now, what it suggests comes to Review
    _rows("DELETE FROM suggestions WHERE status = 'pending' RETURNING id")
    made = _suggests(item, waits.rsplit("/", 1)[0])
    assert (_waiting() == {path: (waits, "AI")}) if "photoslibrary" not in path else made is None


def test_a_move_that_goes_wrong_puts_back_what_waited(cl, monkeypatch):
    """A full disk, or a drive that went away at that moment."""
    from onenas import organize
    _dirs("Filed", "Paid", "In")
    item = _robot(cl, OPEN, "Paid/bill.pdf", folder="Filed")
    was = _rows("SELECT id, from_path, to_path, reason, created_at FROM suggestions")

    def full(*a, **k):
        raise organize.MoveError("No space left on device")
    monkeypatch.setattr(organize, "move", full)
    assert _round() == ["Didn't work: No space left on device"]
    assert _rows("SELECT id, from_path, to_path, reason, created_at FROM suggestions WHERE status = 'pending'") == was
    assert _rows("SELECT to_path, error FROM suggestions WHERE status = 'failed'") == [{"to_path": "Filed/bill.pdf", "error": "No space left on device"}]
    _rows("DELETE FROM suggestions RETURNING id")
    assert _suggests(item, "Paid") and _waiting() == {OPEN: ("Paid/bill.pdf", "AI")}


def test_a_move_that_can_be_made_still_comes_before_the_ais(cl):
    _dirs("Filed", "Paid", "In")
    item = _robot(cl, OPEN, "Paid/bill.pdf", folder="Filed", remind_after=3)
    assert [s.split(" on ")[0] for s in _round()] == ["a reminder"] and _waiting() == {}            # each thing that was done, in the order it was
    assert _rows("SELECT said FROM automation_runs")[0]["said"].endswith("; moved to Filed")
    assert _rows("SELECT path FROM items") == [{"path": "Filed/bill.pdf"}] and _suggests(item, "Paid") is None
    # one that asks in Review
    _rows("DELETE FROM automations RETURNING id")
    item = _robot(cl, "In/bill 2.pdf", "Paid/bill 2.pdf", folder="Filed", review=True)
    assert "a move waiting in Review" in _round() and _waiting() == {"In/bill 2.pdf": ("Filed/bill 2.pdf", "Automation: Bills")}
    assert _suggests(item, "Paid") is None
    # and one that finds the file where it belongs: it isn't asked to go elsewhere
    _rows("DELETE FROM automations RETURNING id")
    item = _robot(cl, "Filed/bill 3.pdf", "Paid/bill 3.pdf", folder="Filed")
    assert "nothing left to do" in _round() and "Filed/bill 3.pdf" not in _waiting() and _suggests(item, "Paid") is None


# ---------------------------------------------------------------- folders that Windows can't open
NO_SIGNS = 'There\'s no folder “Tax? <2025>” yet, and OneNAS makes none with : * ? " < > or | in its name: Windows couldn\'t open it'


def _rule(folder, **more):
    return {"name": "Duke", "field": "name", "match_type": "contains", "pattern": "duke", "target_folder": folder, **more}


def _automation(folder, **more):
    return {"name": "Duke", "match": {"field": "name", "pattern": "duke"}, "actions": {"folder": folder, **more}}


@pytest.mark.parametrize("door, body", [("rules", _rule), ("automations", _automation)], ids=["a rule", "an automation"])
def test_a_new_folder_in_a_rule_or_an_automation_is_one_windows_can_open(cl, door, body):
    """New folder in Browse refused such a name, and the first file that a rule or an automation filed had it made."""
    _dirs("Bills")
    assert cl.post("/api/fs/folder", json={"path": "Bills", "name": "Tax? <2025>"}).status_code == 400
    for typed in ("Bills/Tax? <2025>", "Bills/Tax? <2025>/Paid", "/Bills/Tax? <2025>/"):
        r = cl.post(f"/api/{door}", json=body(typed))
        assert (r.status_code, r.json()) == (400, {"detail": NO_SIGNS}), typed
    r = cl.post(f"/api/{door}", json=body("Bills/" + "long " * 60))
    assert (r.status_code, r.json()["detail"]) == (400, cl.post("/api/fs/folder", json={"path": "Bills", "name": "long " * 60}).json()["detail"])
    assert _rows(f"SELECT id FROM {door}") == []
    # one that somebody made over the network, from a Mac say, is a folder like any other, and so is what's made in it
    _dirs("Bills/Tax? <2025>")
    r = cl.post(f"/api/{door}", json=body("Bills/Tax? <2025>/Paid"))
    assert r.status_code == 200, r.text
    # and one that has such a folder from before it was refused goes on, also while the folder isn't there
    made = r.json()["id"]
    os.rmdir(_full("Bills/Tax? <2025>"))
    assert cl.put(f"/api/{door}/{made}", json=body("Bills/Tax? <2025>/Paid", **({"priority": 5} if door == "rules" else {"notify": True}))).status_code == 200
    assert cl.put(f"/api/{door}/{made}", json=body("Bills/Tax? <2025>/Other")).status_code == 400


def test_what_an_old_rule_files_into_is_still_made(cl):
    from onenas import rules
    _dirs("Bills")
    _file("In/duke.pdf")
    rid = _rows("INSERT INTO rules (name, field, match_type, pattern, target_folder) VALUES ('Duke', 'name', 'contains', 'duke', 'Bills/Tax: 2024') RETURNING id")[0]["id"]
    rules.invalidate()
    assert _ok(cl.post(f"/api/rules/{rid}/apply"))["suggested"] == 1
    sid = _rows("SELECT id, to_path FROM suggestions")
    assert [s["to_path"] for s in sid] == ["Bills/Tax: 2024/duke.pdf"]
    assert _ok(cl.post(f"/api/suggestions/{sid[0]['id']}/approve", json={}))["to_path"] == "Bills/Tax: 2024/duke.pdf"


def test_the_ais_ideas_are_names_that_windows_can_open(cl):
    """A folder or a file name of the AI's own was made as it had written it."""
    from onenas import organize
    _dirs("Bills/Tax: 2023")
    to = lambda folder, name="", has="scan.pdf", **more: organize.build_target({"name": has}, {"suggested_folder": folder, "suggested_name": name, **more})
    assert to("Bills/Tax: 2024") == "Bills/Tax 2024/scan.pdf"
    assert to("Bills/Tax? <2025>/Q1 | Q2/Paid") == "Bills/Tax 2025/Q1 Q2/Paid/scan.pdf"
    assert to("Bills/Tax: 2023") == "Bills/Tax: 2023/scan.pdf"                                 # it's there
    assert to("Bills/Tax: 2023/Paid: all") == "Bills/Tax: 2023/Paid all/scan.pdf"
    assert to("Bills/???") is None and to("Bills/???/Paid") is None                           # nothing is left of it
    assert to("Bills/?../?../?..") is None and to("Bills/?../..?") is None                    # and that's no way up
    assert to("Bills", 'Invoice: "ACME" 10:30?.pdf') == "Bills/Invoice ACME 10 30.pdf"
    assert to("Bills", "???.pdf") == to("Bills", "???") == "Bills/scan.pdf"
    assert to("Bills", "a/b\\c.pdf") == "Bills/a-b-c.pdf"                                      # as it was
    # the name a file has already isn't an idea of the AI's: it stays, and no move is suggested for that alone
    assert to("Bills", "Letter: June.pdf", "Letter: June.pdf") == to("Bills", "Letter: June", "Letter: June.pdf") == to("Bills", "", "Letter: June.pdf") == "Bills/Letter: June.pdf"
    # nor is a rule's or an automation's folder: that's as the owner has it
    assert to("Bills/Tax: 2024", by_rule=True) == "Bills/Tax: 2024/scan.pdf"
    assert not os.path.exists(_full("Bills/Tax 2024"))
