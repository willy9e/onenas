"""Fixes to the times that Ask and changes made by asking understand, to the AI's address when something else answers there,
to rules and automations, and to what a search says of itself."""
import json
from datetime import date

import pytest

from test_fixes_y5 import HVAC, MAY, _ask, _bills, _dirs, _file, _hear, _hvac, _ok, _plan, _rows, _total, ai  # noqa: F401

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
