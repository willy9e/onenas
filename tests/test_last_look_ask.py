"""The last look before 0.27.0 at Ask, times in questions, changes made by asking, the AI's part, automations and rules,
suggestions, document types, and Coming up."""
import os
import time
from datetime import date

import pytest

from test_fixes_y5 import _ask, _bills, _dirs, _file, _hvac, _plan, _rows, _total, ai  # noqa: F401
from test_fixes_z7 import LETTER, _batch, _ids, _sends, at  # noqa: F401

# ---------------------------------------------------------------- the time a question means: said on Monday 15 June 2026
def _wrong(ai, table):  # noqa: F811
    """Which of these the total for HVAC isn't of: each time as it's said, and the days it means (or the years)."""
    wrong = {}
    for when, days, *years in table:
        t = next((x["totals"] for x in _ask(ai, f"How much did I spend on HVAC {when}?") if "totals" in x), None)
        got = (t["sum"], t["words"], t["years"], t["days"]) if t else None
        if got != (_bills(*days, years=years), ["hvac"], years, [list(d) for d in days]):
            wrong[when] = got
    return wrong


def test_from_a_month_of_a_year_until_now_begins_in_that_month(ai):  # noqa: F811
    """ "From May 2025 to now" was all of 2025 and of this year, of the bills that have the word "may" in them; "from January 1,
    2025 to today" began on the first of this January as well, and "from May up until now" with the first bill there is."""
    _hvac()
    since = [("2025-06-01", "2026-06-30")]
    assert not _wrong(ai, [("from June 2025 to now", since), ("from June 2025 until today", since), ("from June 2025 to date", since), ("from June 2025 onwards", since),
                           ("since June 2025 until now", since), ("from June of 2025 up to now", since), ("from June 15, 2025 to today", [("2025-06-15", "2026-06-15")]),
                           ("from the 15th of June 2025 until now", [("2025-06-15", "2026-06-15")]), ("from Q3 2025 to now", [("2025-07-01", "2026-06-30")]),
                           ("from the second half of 2025 until today", [("2025-07-01", "2026-06-15")]), ("from June 2025 up until now", since), ("from March up till May", [("2026-03-01", "2026-05-31")]),
                           # and of a year it's still that year and those after it
                           ("from 2025 to now", [], 2025, 2026), ("since 2024 until today", [], 2024, 2025, 2026), ("2025 onwards", [], 2025, 2026), ("from 2025 up until now", [], 2025, 2026)])
    a = _plan(ai, "tag the HVAC bills from June 2025 until now as repairs")
    assert sorted(a["ids"]) == _ids(*since)


def test_between_a_time_and_now_goes_on_until_now(ai):  # noqa: F811
    """ "Between January and now" was January, and "between 2024 and now" was 2024."""
    _hvac()
    assert not _wrong(ai, [("between March and now", [("2026-03-01", "2026-06-30")]), ("between November 2025 and now", [("2025-11-01", "2026-06-30")]), ("between last month and now", [("2026-05-01", "2026-06-30")]),
                           ("between 2025 and now", [("2025-01-01", "2026-06-15")]), ("between April 30 and the present day", [("2026-04-30", "2026-06-15")]), ("between March & now", [("2026-03-01", "2026-06-30")])])


def test_a_month_is_of_the_year_the_question_is_about(ai):  # noqa: F811
    """ "In 2025 from May to June" and "last year since September" were all of 2025, and those months of this year as well."""
    _hvac()
    assert not _wrong(ai, [("in 2025 from May to June", [("2025-05-01", "2025-06-30")]), ("last year between May and June", [("2025-05-01", "2025-06-30")]), ("last year since September", [("2025-09-01", "2025-12-31")]),
                           ("in 2025 after September", [("2025-10-01", "2025-12-31")]), ("in 2025 before September", [("2025-01-01", "2025-08-31")]), ("last year until the end of September", [("2025-01-01", "2025-09-30")]),
                           ("in 2025 up to September", [("2025-01-01", "2025-09-30")]), ("last year from September on", [("2025-09-01", "2025-12-31")]), ("in 2025 from November to March", [("2025-11-01", "2026-03-31")]),
                           ("this year since March", [("2026-03-01", "2026-06-30")]), ("in 2024 in the second quarter", [("2024-04-01", "2024-06-30")]), ("last year from June 15 to September 30", [("2025-06-15", "2025-09-30")]),
                           # one that's joined to a year isn't of that year, nor is one that comes after it
                           ("in 2016 and in May", [("2026-05-01", "2026-05-31")], 2016), ("in May and in 2016", [("2026-05-01", "2026-05-31")], 2016),
                           ("from 2025 until May", [("2025-01-01", "2026-05-31")]), ("from last year to May", [("2025-01-01", "2026-05-31")]), ("since 2025 until May", [("2025-01-01", "2026-05-31")]),
                           # and "this year since November" is said of a November that has been
                           ("this year since November", [("2025-11-01", "2026-06-30")], 2026)])
    for q in ("In 2025, how much did I spend on HVAC in June?", "How much did I spend in June on HVAC in 2025?", "How much was the HVAC in June for all of last year?"):
        t = next(x["totals"] for x in _ask(ai, q) if "totals" in x)
        assert (t["sum"], t["years"], t["days"]) == (_bills(("2025-06-01", "2025-06-30")), [], [["2025-06-01", "2025-06-30"]]), q
    for text, *days in (("tag the HVAC bills from last year between May and June as repairs", ("2025-05-01", "2025-06-30")), ("tag my 2025 HVAC bills from September to November as repairs", ("2025-09-01", "2025-11-30")),
                        ("tag last year's HVAC bills since September as repairs", ("2025-09-01", "2025-12-31"))):
        assert sorted(_plan(ai, text)["ids"]) == _ids(*days), text


def test_a_year_that_isnt_that_of_the_month_leaves_the_month_alone():
    """A car's year, a tax year, and one that something is compared with: "the 2019 Honda in May" was paid for this May."""
    from onenas import times
    for said, year in (("the 2019 Honda in May", 2019), ("my 2024 taxes in May", 2024), ("gas in May compared to 2024", 2024), ("gas in 2024 except in May", 2024), ("gas in May vs 2024", 2024)):
        years, days, _rest = times.read(None, said, date(2026, 6, 15))
        assert (years, days) == ({year}, [(date(2026, 5, 1), date(2026, 5, 31))]), said


def test_two_times_said_in_one_go_are_both_read(ai):  # noqa: F811
    """ "In Nov/Dec 2025" was that December and the November of whichever year came last, "from the 1st to the 16th of May" was the
    16th alone, and "the first and second quarter of 2026" the second."""
    _hvac()
    may = ("2026-05-01", "2026-05-31")
    assert not _wrong(ai, [("in May/June 2025", [("2025-05-01", "2025-06-30")]), ("in May/June", [("2026-05-01", "2026-06-30")]), ("from April/May", [("2026-04-01", "2026-05-31")]), ("in Q3/Q4 2025", [("2025-07-01", "2025-12-31")]),
                           ("from the 1st to the 16th of May", [("2026-05-01", "2026-05-16")]), ("between the 1st and the 16th of May", [("2026-05-01", "2026-05-16")]), ("on the 1st and the 16th of May", [("2026-05-01", "2026-05-01"), ("2026-05-16", "2026-05-16")]),
                           ("from the 14th until the 15th of June 2025", [("2025-06-14", "2025-06-15")]),
                           ("in the first and second quarter of 2026", [("2026-01-01", "2026-06-30")]), ("in the third and fourth quarters of 2025", [("2025-07-01", "2025-12-31")]), ("in the 1st, 2nd and 3rd quarter of 2025", [("2025-01-01", "2025-09-30")]),
                           ("from the first to the third quarter of 2025", [("2025-01-01", "2025-09-30")]),
                           # as they were
                           ("from the 1st of May to the 16th of May", [("2026-05-01", "2026-05-16")]), ("in the first quarter of 2026 and in May", [("2026-01-01", "2026-03-31"), may]), ("in the second quarter", [("2026-04-01", "2026-06-30")])])


def test_may_2025_to_december_needs_no_from_either(ai):  # noqa: F811
    """With a year or a day at its beginning, "HVAC May 2025 to December" was of May alone, and "HVAC May 5 to June 3" of 3 June."""
    _hvac()
    assert not _wrong(ai, [("May 2025 to December", [("2025-05-01", "2025-12-31")]), ("November 2025 to February", [("2025-11-01", "2026-02-28")]), ("Q1 2025 to Q3", [("2025-01-01", "2025-09-30")]),
                           ("May 5 to June 3", [("2026-05-05", "2026-06-03")]), ("May 5, 2025 to June 3, 2025", [("2025-05-05", "2025-06-03")]), ("April 28 - May 5", [("2026-04-28", "2026-05-05")]), ("April 2025 - May 5, 2026", [("2025-04-01", "2026-05-05")])])


def test_may_2025_with_a_hyphen_or_a_slash_is_that_month(ai):  # noqa: F811
    """ "In May-2025" was from May to the end of 2025, and "in Q1/2025" all of 2025 and this year's first quarter besides."""
    _hvac()
    may, first = [("2025-05-01", "2025-05-31")], [("2025-01-01", "2025-03-31")]
    assert not _wrong(ai, [("in May-2025", may), ("May/2025", may), ("in Q1-2025", first), ("in Q1/2025", first), ("from Jan-2025 to Mar-2025", first), ("Jan-Mar-2025", first), ("since May-2025", [("2025-05-01", "2026-06-30")]),
                           ("on 5-May-2025", [("2025-05-05", "2025-05-05")]), ("from 01-May-2025 to 16-May-2025", [("2025-05-01", "2025-05-16")]), ("from May-2025 to now", [("2025-05-01", "2026-06-30")]),
                           ("May-June 2025", [("2025-05-01", "2025-06-30")]), ("from May 5-June 3, 2025", [("2025-05-05", "2025-06-03")])])


def test_a_paper_called_today_and_a_street_called_may_are_no_times(ai):  # noqa: F811
    """ "How much did I spend on USA Today?" was of what came in today, and "the rent in May Street" of the month of May: the
    first gave no total any more, the second a wrong one."""
    _hvac()
    for name, text, amount in (("usa", "USA Today, subscription", 30), ("psy", "Psychology Today, subscription", 40), ("cafe", "Yesterday's Cafe, dinner for two", 50),
                               ("rent", "Rent for 12 May Street", 900), ("march", "Repairs at 21 March Road, HVAC", 700)):
        _file(f"Bills/{name}.pdf", title=name, text_content=text, amount=amount, doc_date="2024-08-01")
    _file("Bills/other.pdf", title="Rent", text_content="Rent for the garage in Main Street", amount=11, doc_date="2026-05-05")
    for q, amount in (("How much did I spend on USA Today?", 30), ("How much did I pay for Psychology Today in 2024?", 40), ("How much was the dinner at Yesterday's Cafe?", 50),
                      ("How much was the rent in May Street?", 900), ("How much was the rent for 12 May Street in 2024?", 900), ("How much did I spend on 21 March Road?", 700)):
        t = next((x["totals"] for x in _ask(ai, q) if "totals" in x), {})
        assert (t.get("sum"), t.get("days")) == (amount, []), q
    # and a day is still one with a capital, too
    from onenas import times
    for q in ("Today I paid how much for gas?", "How much did I spend Today on gas?", "How much did I Today spend on gas?", "how much did I spend on gas at Shell today"):
        assert times.read(None, q, date(2026, 6, 15))[1] == [(date(2026, 6, 15), date(2026, 6, 15))], q


def test_now_foods_and_mar_a_lago_are_no_times(ai):  # noqa: F811
    """ "How much was paid to Now Foods?" was "until now", of what came in today, and the trip to Mar-a-Lago one in March."""
    _hvac()
    for name, text, amount, day in (("pills", "NOW Foods, vitamins", 25, "2026-02-03"), ("more", "NOW Foods, almond oil", 35, "2025-02-03"), ("trip", "Our trip to Mar-a-Lago, dinner for two", 640, "2025-08-09"), ("clean", "Jan-Pro cleaning", 210, "2025-09-10")):
        _file(f"Bills/{name}.pdf", title=name, text_content=text, amount=amount, doc_date=day)
    for q, amount in (("How much was paid to Now Foods?", 60), ("How much was paid to NOW Foods in 2025?", 35), ("How much did I pay for the Mar-a-Lago trip?", 640), ("How much did we spend in Mar-a-Lago last year?", 640),
                      ("How much did I pay for Jan-Pro cleaning in 2025?", 210)):
        t = next((x["totals"] for x in _ask(ai, q) if "totals" in x), {})
        assert (t.get("sum"), t.get("days")) == (amount, []), (q, t)
    assert not _wrong(ai, [("from May to now", [("2026-05-01", "2026-06-30")]), ("up to now", [("2016-02-01", "2026-06-15")]), ("in May-June", [("2026-05-01", "2026-06-30")]), ("in Nov-Dec 2025", [("2025-11-01", "2025-12-31")])])


def test_a_person_called_may_is_one_with_a_year_beside_them_too(ai):  # noqa: F811
    """ "How much did we pay Dr. May last year?" was of May of last year, and "to June in 2025" of that June: nobody was looked for,
    and there was no total, or that of the whole month. 0.26.0 looked for the doctor in that year."""
    _hvac()
    for name, text, amount in (("dentist", "Dr. May, two fillings", 120), ("garage", "Mark March, a new door for the garage", 300), ("sitter", "Thank you! Yours, June", 45), ("lock", "August smart lock", 80)):
        _file(f"Bills/{name}.pdf", title=name, text_content=text, amount=amount, doc_date="2025-11-20")
    for q, amount in (("How much did we pay Dr. May last year?", 120), ("How much did we pay Dr May in 2025?", 120), ("How much did Dr. May cost 2024 and 2025?", 120), ("What have we paid Mr. March in 2025?", 300),
                      ("How much did we pay Mark March in 2025?", 300), ("How much was paid to June in 2024 and 2025?", 45), ("What did I spend on August in 2025?", 80)):
        t = next((x["totals"] for x in _ask(ai, q) if "totals" in x), {})
        assert (t.get("sum"), t.get("days")) == (amount, []), (q, t)
    may, both = [("2025-05-01", "2025-05-31")], [("2025-05-01", "2025-06-30")]
    assert not _wrong(ai, [("in May in 2025", may), ("May 2025", may), ("May of 2025", may), (", May in 2025", may), ("May last year", may), ("for the month of May in 2025", may), ("for all of May in 2025", may), ("by the end of May in 2025", [("2016-02-01", "2025-05-31")]),
                           ("in May and June in 2025", both), ("from May to June in 2025", both), ("May and June in 2025", both), ("from April 30 to June in 2025", [("2025-04-30", "2025-06-30")])])


def test_january_to_june_needs_no_from_before_it(ai):  # noqa: F811
    """ "How much did I spend on HVAC January to May?" was of January, of the bills with the word "may" in them: no total at all."""
    _hvac()
    assert not _wrong(ai, [("January to May", [("2026-01-01", "2026-05-31")]), ("September to December", [("2025-09-01", "2025-12-31")]), ("November to February", [("2025-11-01", "2026-02-28")]),
                           ("Q1 to Q2", [("2026-01-01", "2026-06-30")]), ("January to May 2025", [("2025-01-01", "2025-05-31")])])
    assert sorted(_plan(ai, "tag the HVAC bills March to May as repairs")["ids"]) == _ids(("2026-03-01", "2026-05-31"))


# ---------------------------------------------------------------- the day a file is of, where the NAS is
@pytest.fixture()
def new_york(ai, monkeypatch):  # noqa: F811
    """The NAS's own clock is New York's, and its database's is Greenwich's, as it is on every NAS."""
    from onenas import db
    with monkeypatch.context() as m:
        m.setenv("TZ", "America/New_York")
        m.setenv("PGTZ", "UTC")
        m.setattr(db, "_pool", None)            # its connections were opened before this
        m.setattr(db, "_pool_wanted", False)
        time.tzset()
        yield ai
    time.tzset()


def test_a_file_of_the_evening_is_of_that_day(new_york):
    """ "Move everything from today to Taxes", said at half past nine in the evening, left out the scan that had just been made, and
    took the one of the evening before: for the database it was tomorrow already."""
    _dirs("Taxes")
    came = {"tonight": "2026-06-16T01:30:00Z", "this morning": "2026-06-15T13:00:00Z", "last night": "2026-06-15T02:00:00Z", "the night before": "2026-06-14T03:59:00Z",
            "the last night of May": "2026-06-01T03:30:00Z", "the last night of January": "2026-02-01T04:30:00Z", "the first minute of January": "2026-01-01T05:01:00Z"}
    ids = {name: _file(f"In/{name}.pdf", title=name, text_content="HVAC", amount=10, mtime=when) for name, when in came.items()}
    dated = _file("In/dated.pdf", title="dated", text_content="HVAC", amount=5, doc_date="2026-06-14", mtime="2026-06-16T01:30:00Z")        # what's on the paper counts
    for when, names, more in (("today", ["tonight", "this morning"], []), ("yesterday", ["last night"], [dated]), ("last month", ["the last night of May"], []),
                              ("January", ["the last night of January", "the first minute of January"], []), ("June 13", ["the night before"], [])):
        assert sorted(_plan(new_york, f"move everything from {when} to Taxes")["ids"]) == sorted([*(ids[n] for n in names), *more]), when
        t = _total(new_york, f"How much did I spend on HVAC {'on ' if when[-1] == '3' else 'in ' if when[0] == 'J' else ''}{when}?")
        assert (t["sum"], sorted(x["id"] for x in t["items"])) == (10 * len(names) + 5 * len(more), sorted([*(ids[n] for n in names), *more])), when
        assert all(first <= x["date"] <= last for x in t["items"] for first, last in t["days"]), (when, t["items"])


# ---------------------------------------------------------------- changes made by asking
def test_a_name_too_short_to_look_for_doesnt_mean_every_file(ai):  # noqa: F811
    """ "Move my W-2 from 2025 to Taxes" offered every file of 2025: a W and a 2 by themselves were too short to be looked for,
    and what was left was the year."""
    _dirs("Taxes")
    w2 = _file("Work/scan 0017.pdf", title="Wage and Tax Statement", text_content="Form W-2 Wage and Tax Statement 2025", doc_date="2025-12-31")
    named = _file("Work/W-2 of 2025.pdf", doc_date="2025-12-31")
    k1 = _file("Work/k1.pdf", title="Schedule K-1", text_content="Schedule K-1, partner's share of income", doc_date="2025-12-31")
    rest = [_file(f"In/letter {n}.pdf", title="Letter", text_content="A letter of 2 pages, with a W in it", doc_date="2025-05-05") for n in range(3)]
    for text, ids in (("move my W-2 from 2025 to Taxes", [w2, named]), ("move my w-2 forms from 2025 into Taxes", [w2]), ("tag the K-1 from last year as taxes", [k1]), ("move the W-9 from 2025 to Taxes", []),
                      # what can't be looked for at all finds nothing, not everything
                      ("move X from 2025 to Taxes", []), ("move 銀行 from 2025 to Taxes", []),
                      # and with nothing but the year it's still all of it
                      ("move everything from 2025 to Taxes", [w2, named, k1, *rest]), ("move all of 2025's files to Taxes", [w2, named, k1, *rest]), ("move the 6 files from last year to Taxes", [w2, named, k1, *rest])):
        assert sorted(_plan(ai, text)["ids"]) == sorted(ids), text


# ---------------------------------------------------------------- while the AI is away
def _one_turn(monkeypatch):
    """One turn of the worker's quick loop, as it really goes, with the jobs that take a while only written down: which of them had
    their turn, and what the loop broke off over."""
    from onenas import tasks, worker
    seen, broke, naps = [], [], []

    class Enough(BaseException):
        pass

    def sleep(_s):
        naps.append(1)
        if len(naps) > 1:               # the first is before the loop begins
            raise Enough

    def turn(name):
        def job(*_a, **_k):
            seen.append(name)
            return 0
        job.__qualname__ = name
        return job

    def over(*_a):
        raise Enough
    with monkeypatch.context() as m:
        for at, name in ((worker.background, "thumbs_ahead"), (worker.library, "next_batch"), (worker.faces, "next_batch"), (worker.pictures, "next_batch"), (worker.notify, "run"), (worker.notify, "weekly"), (worker.health, "record")):
            m.setattr(at, name, turn(f"{at.__name__.split('.')[-1]}.{name}"))
        m.setattr(worker.background, "wait_while_busy", lambda c: None)
        m.setattr(worker.time, "sleep", sleep)
        m.setattr(tasks, "idle_wait", over)
        m.setattr(tasks, "_idle", {})
        m.setattr(worker.log, "exception", lambda said, *a: broke.append(said % a))
        worker._scanned.set()
        try:
            worker.connections_loop()
        except Enough:
            pass
        finally:
            worker._scanned.clear()
    return seen, broke


def test_the_other_jobs_go_on_while_the_ai_is_away(ai, monkeypatch):  # noqa: F811
    """With search by meaning by the AI's own model, a snapshot or an empty document that waited for its computer broke off the
    worker's quick loop at every turn. Nothing after it was done until the computer was on again: no small pictures, no faces, no photo search."""
    from onenas import config, db, meaning
    monkeypatch.setattr(meaning, "ready", lambda: False)
    monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")        # nobody's there
    empty = _file("Docs/empty.docx", status="extracted")
    blobs = [_file(f"Backup/blob {n}.plist", status="extracted") for n in range(3)]
    for state in (None, "1", "0"):              # before the AI's own loop has found that out, and after
        with db.connect() as c:
            db.set_state(c, "ai_ok", state)
        seen, broke = _one_turn(monkeypatch)
        assert broke == [] and {"background.thumbs_ahead", "faces.next_batch", "pictures.next_batch", "library.next_batch"} <= set(seen), (state, seen, broke)
    how = {r["id"]: (r["status"], r["error"]) for r in _rows("SELECT id, status, error FROM items")}
    assert how[empty] == ("extracted", None) and all(how[b] == ("done", None) for b in blobs)         # it waits, and what needs nothing of the AI doesn't
    monkeypatch.setattr(config, "OLLAMA_URL", os.environ["OLLAMA_URL"])           # and it's read when the computer is on again
    with db.connect() as c:
        db.set_state(c, "ai_ok", "1")
    assert _one_turn(monkeypatch)[1] == [] and _rows("SELECT status, embedding IS NOT NULL AS found FROM items WHERE id = %s", empty) == [{"status": "done", "found": True}]


def test_files_wait_while_the_ais_address_sends_in_circles(ai, monkeypatch, at):  # noqa: F811
    """A router's sign-in page that sends whoever has no cookie of its own back to itself: the files failed one after another,
    "ai: Exceeded 30 redirects.", though something else than Ollama was at the address."""
    from onenas import config, meaning
    monkeypatch.setattr(meaning, "ready", lambda: False)
    url = at(lambda h, sent: _sends(b"", 302, Location=h.path)(h, sent))
    monkeypatch.setattr(config, "OLLAMA_URL", url)
    letters = [_file(f"Docs/letter {n}.pdf", b"%PDF", status="extracted", text_content=LETTER) for n in range(2)]
    assert _batch() == ["Exceeded 30 redirects."]
    assert [_rows("SELECT status, error FROM items WHERE id = %s", x) for x in letters] == [[{"status": "extracted", "error": None}]] * 2
