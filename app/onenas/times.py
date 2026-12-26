"""The time a sentence means: "last month", "since May", "in the first quarter of 2025", "from 2019 to 2021". For the
totals in Ask (addons/ai) and for the changes made by asking (ask_actions), so that a time is the same days in both.

Read with plain patterns. What isn't a time for certain stays among the words: "The Week", "the last issue", a letter from
April Smith, March of Dimes. So does a time that isn't understood ("last summer"): unread() tells that there is one.
"""
import calendar
import re
from collections.abc import Callable, Collection
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

from . import prefs

# ---------------------------------------------------------------- years
YEAR = re.compile(r"\b(19[89]\d|20\d\d)\b")
# "from 2019 to 2021", "2019-2021", "between 2019 and 2021": 2020 is meant too. So it is with a day or a month in
# figures: "from 1/2019 to 3/2021", "from 2019-01-01 to 2021-03-31"
DAY, DAY_AFTER = r"(?:\d\d?[/.]){0,2}", r"(?:-\d\d?){0,2}"
SPAN = re.compile(YEAR.pattern + DAY_AFTER + r",?(?: and)?(?: up)? ?(?:to|till|until|through|-|–) ?" + DAY + YEAR.pattern
                  + r"|\bbetween " + DAY + YEAR.pattern + DAY_AFTER + " (?:and|&) " + DAY + YEAR.pattern, re.I)
# and so are the years after, or before: "since 2020", "before 2020", "no older than 2020", "from 2020 on"
LATER = ("since", "after", "newer than", "later than")
OPEN = re.compile(r"\b(not? )?(" + "|".join(LATER) + "|before|older than|earlier than|prior to|until|till|up to) " + YEAR.pattern, re.I)
ONWARDS = re.compile(r"(?:\bfrom )?" + YEAR.pattern + r" (?:onwards?|(?:up )?(?:to|till|until) (?:now|today|date|this year))\b"
                     r"|\bfrom " + YEAR.pattern + r" on(?=[,.?!]|$)", re.I)         # "in 2020 on the roof" is that year


def years_in(text: str, today: date | None = None) -> tuple[set[int], str]:
    """The years a sentence means (none: it doesn't say), and the sentence without them. `today`: the day it was said on."""
    years: set[int] = set()
    text = ONWARDS.sub(lambda m: f"since {m[1] or m[2]}", " ".join(text.split()))
    for m in SPAN.finditer(text):
        first, last = sorted(int(y) for y in m.groups() if y)
        years.update(range(first, last + 1))
    text = SPAN.sub(" ", text)
    since: list[int] = []
    until: list[int] = []
    for m in OPEN.finditer(text):
        word = m[2].lower()
        turn = int(m[3]) + (word in ("after", "newer than", "later than", "until", "till", "up to"))         # the first year on its later side
        if (word in LATER) != bool(m[1]):               # "not before 2020" is since then
            since.append(turn)
        else:
            until.append(turn - 1)
    text = OPEN.sub(" ", text)
    if since and until and min(since) <= max(until):    # "after 2018 but before 2021": what lies between, not all there is
        years.update(range(min(since), max(until) + 1))
    else:
        for y in since:
            years.update(range(y, max(y, (today or date.today()).year) + 1))        # one still to come is a year too, not "any"
        for y in until:
            years.update(range(1900, y + 1))
    return years | {int(y) for y in YEAR.findall(text)}, YEAR.sub(" ", text)


# ---------------------------------------------------------------- stretches of days
ONES = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
ROUGH = {"couple": 2, "few": 3, "several": 3}
ORDER = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
# How many may be in figures or in a word, or a rough one ("a few" are three)
COUNT = rf"\d{{1,4}}|(?:{'|'.join(TENS)})(?:[ -](?:{'|'.join(ONES[:9])}))?|{'|'.join(ONES)}|(?:a )?couple(?: of)?|(?:a )?few|several"
OR_SO = rf"(?:(?:\d\d?|{'|'.join(ONES)}) ?(?:-|–|or|to) ?)?"             # "two or three", "2-3": the more of them
UNIT = r"(?:day|week|wk|month|mo|quarter|qtr|year|yr)s?"
IN_FIGURES = r"(?:19|20)\d\d"
M = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
     r"(?! (?:street|st|avenue|ave|road|rd|lane|ln|boulevard|blvd)\b)")                    # 12 May Street is an address
Q = rf"(?:(?<!audi )q[1-4]\b|(?:{'|'.join(ORDER)}) quarters?\b)"
NTH = r"(?:st|nd|rd|th)"
_OF = r"(?:,? (?:of |in )?|[-/])"        # between a month and its year: "May 2025", "May of 2025", "May-2025", "Q1/2025"
OF_YEAR = rf"{_OF}(?P<year>{IN_FIGURES})\b"
EVER = date(1900, 1, 1)                 # where "before last month" begins, as "before 2020" does

# "Last month", "this week", "in the last three years". A year after it is the one it's in ("the last three months of 2025",
# "this month last year"). The last week of May isn't last week, and there the whole of it stays among the words
_NOT_OF = rf"(?! of (?:the )?(?:{M}|(?:week|month|quarter|year)\b))"
STRETCH = re.compile(rf"\b(?:the )?(?:(?P<which>this|last) (?P<one>week|month|quarter)|(?P<two>week|month|quarter) before last(?: week| month| quarter)?"
                     rf"|past (?P<past>day|week|month|quarter|year)|(?:last|past) {OR_SO}(?P<n>{COUNT}) (?P<unit>{UNIT}))\b{_NOT_OF}"
                     rf"(?: (?:(?P<of>of|in) (?:the )?)?(?P<year>{IN_FIGURES})\b)?", re.I)
FIRST = re.compile(rf"\b(?:the )?first (?:(?P<n>{COUNT}) )?(?P<unit>{UNIT}) (?:of|in) (?:the )?(?P<year>{IN_FIGURES})\b", re.I)
HALF = re.compile(rf"\b(?:(?:the )?(?P<nth>first|second|last) half(?: of|,)?|h(?P<h>[12])) (?:the )?(?P<year>{IN_FIGURES})\b", re.I)
AGO = rf"(?P<n>{COUNT}|an?) (?P<unit>{UNIT})"
AGO2 = AGO.replace("<n>", "<n2>").replace("<unit>", "<unit2>")
OLDER = re.compile(rf"\b(?:(?:more|longer|earlier) than|over) {AGO} ago\b|\bolder than {AGO2}(?: ago| old)?\b", re.I)
NEWER = re.compile(rf"\b(?:less than|later than|under|within) {AGO} ago\b|\b(?:(?:no|not) older|newer) than {AGO2}(?: ago| old)?\b", re.I)
A_WHILE_AGO = re.compile(rf"\b{AGO} ago\b", re.I)
TO_DATE = re.compile(r"\b(?:(?:the |this )?(?P<unit>week|month|quarter|year)[ -]to[ -]date|ytd)\b", re.I)
A_DAY = re.compile(r"\b(?:the )?day before yesterday\b|\byesterday\b|\btoday\b", re.I)
# Months, quarters and days by their names. "May 5", "May 5-15, 2025", "the 5th of May", "2025 May", "Q1 2026", "May 2024 and 2025"
_NOT_MORE = r"(?![/.]\d|\d|%)"           # 5/14, 5.9%
DATED = re.compile(rf"\b(?P<m>{M}) (?:the )?(?P<d>\d\d?)(?P<th>{NTH})?{_NOT_MORE}(?: ?(?P<to>-|–|to|until|till|through|and) ?(?P<d2>\d\d?){NTH}?{_NOT_MORE}(?! (?:of )?{M}))?(?:{OF_YEAR})?", re.I)
DAY_OF = re.compile(rf"\b(?:the )?(?:(?P<d0>\d\d?)(?:{NTH}? ?(?:-|–|to|until|till|through)|{NTH} (?P<to>and)) ?(?:the )?)?(?P<d>\d\d?)(?P<nth>{NTH}?(?: of)?)[ /-](?P<m>{M})(?:{OF_YEAR})?", re.I)
WHOLE = re.compile(rf"\b(?:(?P<before>{IN_FIGURES}),? (?:in |during )?)?(?P<which>(?:this past|this|last) )?(?P<p>{M}|{Q})(?:{OF_YEAR}(?P<more>(?:(?:,|,? and|,? or) {IN_FIGURES}\b)+)?)?", re.I)
# One said without its year is a time only where a time would stand: after one of these, or in a row with others that are.
# Otherwise it's a word like any other: may, march, somebody called April, the Audi Q3
_BY = "to|until|till|through|thru|up to"
_SAID = rf"(?:(?:{M}(?: \d\d?{NTH}?)?|{Q})(?:{_OF}{IN_FIGURES})?|{IN_FIGURES}|\x02\d+\x03)"
_ROW = rf"(?:,|,? and|,? or| ?&| ?/| ?-| ?–| {_BY})(?: the)?"
LED = re.compile(rf"\b(?P<by>in|since|from|for|during|before|after|until|till|through|thru|up to|between|starting|beginning|as of)(?: the)? (?P<row>(?:{_SAID}{_ROW} ?)*)$", re.I)
IN_A_ROW = re.compile(rf"(?:{_ROW} ?(?:{M}|{Q}))*{_ROW} ?(?:{M}|{Q})(?:{_OF}{IN_FIGURES}\b)", re.I)       # "March and April 2025"
UP_TO_ONE = re.compile(rf" ?(?:-|–|to|through|thru|until|till) ?(?:{M}|{Q}|\x02)", re.I)
UP_FROM_ONE = re.compile(rf"\b(?:{M}(?: \d\d?{NTH}?)?|{Q})(?:{_OF}{IN_FIGURES})? ?(?:[-–]|to) ?$", re.I)     # "March through May", "March 2025 to May"
# and after "from" and "for", which may be about somebody of that name, only when nothing follows that would be the rest of it
ALONE = re.compile(rf"\s*(?:$|[,.;:?!)&/–-]|(?:and|or|to|until|till|through|thru|up|on|onwards?|in|at|with|that|which|about|as|into|under|i|we|they|he|she|were|was|is|are)\b|{IN_FIGURES}\b)", re.I)

MARK = r"\x02(\d+)\x03"                 # where a time stood that was understood, with its number
_END = rf"(?:{MARK}|({IN_FIGURES})\b)"
_SINCE = "since|starting(?: in| on| from| with)?|beginning(?: in| on| with)?|as of|not before|no earlier than|not earlier than|no older than|not older than"
_AFTER = "after|later than|newer than"
_BEFORE = "before|prior to|older than|earlier than"
_UNTIL = "until|till|up to|through|thru|by|no later than|not later than|not after"
# A month with its year beside it can be somebody all the same: "Dr. May last year", or "paid to June in 2024", where no time would stand
TITLE = re.compile(r"\b(?:dr|mrs?|ms|prof|aunt|auntie|uncle)\.? $", re.I)
PLACED = re.compile(rf"(?:^|[,;:(–-]|\b(?:of|around|throughout|within|over|{_SINCE}|{_AFTER}|{_BEFORE}|{_UNTIL})(?: the)?|{_SAID}{_ROW}) ?$", re.I)
AND_NOW = re.compile(rf"(?P<since>\bbetween (?:the )?{_END},? (?:and|&) )(?:right )?(?:now|the present(?: day)?)\b", re.I)
BETWEEN = re.compile(rf"\b(?P<by>between) (?:the )?{_END},? (?P<to>and|&) (?:the )?{_END}", re.I)
RANGE = re.compile(rf"(?:\b(?P<by>from|{_SINCE}|{_AFTER}) (?:the )?)?{_END},?(?: (?:and|but))? ?(?P<to>to|{_UNTIL}|{_BEFORE}|-|–) ?(?:the )?{_END}", re.I)
BACKWARDS = re.compile(rf"\b(?P<to>{_UNTIL}|{_BEFORE}) (?:the )?{_END},? (?:and|but) (?P<by>{_SINCE}|{_AFTER}) (?:the )?{_END}", re.I)
SIDE = re.compile(rf"\b(?P<side>{_SINCE}|{_AFTER}|{_BEFORE}|{_UNTIL}) (?:the )?{MARK}", re.I)
FROM_THEN = re.compile(rf"(?:\b(?:from|{_SINCE}) (?:the )?)?{MARK} (?:onwards?\b|and (?:later|after|since|onwards?)\b|on(?=[,.?!]|$))", re.I)
# A year that's said by itself, which a month, a quarter or a day said without one is of: "in 2025 from May to June", "my 2025 Duke bills
# from May". Not when the two are joined ("May and 2024", "from 2024 until May"). And "the 2019 Honda in May" may be any year's May, as "my 2024 taxes in April" may
IN_A_YEAR = re.compile(rf"(?P<led>\b(?:in|during|throughout|for|of|from(?! {IN_FIGURES} ?(?:[-–]|(?:{_BY}|on)\b)))(?: the year)? )?(?P<year>{IN_FIGURES})\b"
                       r"(?P<papers>(?:'s)?(?: (?!tax)[\w&-]+){0,3} (?:bills?|receipts?|invoices?|statements?|payments?|purchases|orders|expenses|letters?|papers?|documents?|files?|photos?|pictures?)\b)?", re.I)
JOINED = re.compile(rf"(?:\b(?:and|or|vs\.?|versus|than|plus|to|with|from|between|{_SINCE}|{_AFTER}|{_BEFORE}|{_UNTIL})|[&–-]) ?(?:the )?$", re.I)
BY_ITSELF = re.compile(r"$|[,;:?!)]|\.(?!\d)| \x02| (?:in|on|at|from|for|with|by|since|before|after|until|till|up to|through|thru|between|during|starting|beginning|as of|"
                       r"did|do|does|was|were|is|are|have|has|had|costs?|come|what|how|which|when|where|i|we)\b", re.I)
AND_THEN = re.compile(rf"(?:\bbetween (?:the )?{MARK},? ?(?:and|&)|{MARK}(?:,? ?and)? ?(?:{_BY}|{_BEFORE}|-|–)) ?(?:the )?{MARK}", re.I)
PLAIN = re.compile(rf"(?:\b(?:in|on|from|during|over|within|for|of|at|around|throughout|between) (?:the )?)?{MARK}(?:'s?(?!\w))?", re.I)
# A word that says a time. Left among the words, it wasn't understood
TIMES = re.compile(rf"\b(?:{M}|q[1-4]|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|(?:week|month|quarter|year|decade|semester|season|day|weekend|weekday|holiday)s?|centur(?:y|ies)|"
                   r"spring|summer|fall|autumn|winter|christmas|xmas|thanksgiving|easter|halloween|today|tonight|tomorrow|yesterday|now|recent(?:ly)?|lately|ago|"
                   rf"since|until|till|before|after|during|earlier|early|late|later|mid|middle|beginning|start|end|half|halves|next|\d\d?{NTH})\b", re.I)


class Time(NamedTuple):
    """A time that was read, from its first day to its last."""
    first: date
    last: date
    unit: str = ""                      # what "since" then goes on to the end of: this week, month or quarter. None of them: today
    at: date | None = None              # "three weeks ago" is that week, and since then is from that day
    free: bool = False                  # said without its year: the last one there was, unless what stands beside it says which
    counted: bool = False               # "the last three months": until then is those three, not all there was before


def _count(said: str) -> int:
    """ "24", "three", "twenty-four", "a" or "a couple of" as a number."""
    said = said.lower()
    if said.isdigit():
        return int(said)
    if said in ("a", "an"):
        return 1
    if rough := [n for word, n in ROUGH.items() if word in said]:
        return rough[0]
    tens, _, ones = said.replace("-", " ").partition(" ")
    return (TENS.index(tens) + 2) * 10 + (ONES.index(ones) + 1 if ones else 0) if tens in TENS else ONES.index(tens) + 1


def _months_before(day: date, n: int) -> date:
    """The same day of the month `n` months earlier (or later: less than none), or that month's last when it has no such
    day: 28 February for 31 May."""
    y, m = divmod(day.year * 12 + day.month - 1 - n, 12)
    return date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1])) if 0 < y < 10000 else date.min


def _back(day: date, n: int, unit: str) -> date:
    """The day `n` days, weeks, months, quarters or years before one."""
    size = unit[0].lower()
    if size in "dw":
        n *= 7 if size == "w" else 1
        return day - timedelta(days=n) if n < (day - date.min).days else date.min
    return _months_before(day, n * {"m": 1, "q": 3, "y": 12}[size])


def _around(c, day: date, unit: str) -> tuple[date, date]:
    """The whole week, month, quarter or year a day is in. A week begins on the day the account has chosen for its calendars
    (on Sunday, where nobody asks: `c` is None)."""
    size = unit[0].lower()
    if size == "d":
        return day, day
    if size == "w":
        first = day - timedelta(days=(day.weekday() + (c is None or prefs.effective(c)["ui.week"] == "sun")) % 7)
        return first, first + timedelta(days=6)
    months = {"m": 1, "q": 3, "y": 12}[size]
    first = date(day.year, (day.month - 1) // months * months + 1, 1)
    return first, _months_before(first, -months) - timedelta(days=1)


def _in_year(t: Time, year: int) -> Time:
    """The same month, quarter or day of another year."""
    n = 12 * (t.first.year - year)
    first = _months_before(t.first, n)
    if t.unit:                          # to the end of the month, which isn't always the same day
        return Time(first, _months_before(first, -(1 if t.unit == "month" else 3)) - timedelta(days=1), t.unit)
    return Time(first, _months_before(t.last, n))


class _Reader:
    """One sentence, being read on a day."""

    def __init__(self, c, q: str, today: date):
        self.c, self.today, self.times = c, today, []       # type: Any, date, list[Time]
        self.q = self.text = q
        self.within = EVER, date.max

    def mark(self, t: Time) -> str:
        begins, ends = self.within
        self.times.append(Time(max(t.first, begins), max(min(t.last, ends), begins), *t[2:]))
        return f"\x02{len(self.times) - 1}\x03"

    def take(self, rx: re.Pattern[str], read: Callable[[re.Match[str]], Time | str | None]) -> None:
        """Puts a mark where a pattern finds a time. What `read` says None of isn't one, and stays as it was said."""
        def one(m: re.Match[str]) -> str:
            t = read(m)
            return m[0] if t is None else t if isinstance(t, str) else self.mark(t)
        self.text = rx.sub(one, self.text)

    # ------------------------------------------------ each kind of time
    def stretch(self, m: re.Match[str]) -> Time:
        """ "Last month" is the whole month before this one, as "last year" is a whole year; "the last three months" are
        the three up to today, or to the end of the year they're said to be of."""
        today = at = self.today                 # at: the day it's counted from
        one = (m["one"] or m["two"] or "").lower()
        back = 2 if m["two"] else (m["which"] or "").lower() == "last"
        past = int(m["year"] or today.year)
        ends = bool(m["of"]) and past < today.year and bool(back or not one)
        if ends:
            at = date(past + 1, 1, 1)
        elif past < today.year:                 # "this month last year": as if it were said then
            at = _months_before(today, 12 * (today.year - past))
        if one and not ends:
            return Time(*_around(self.c, _back(at, int(back), one), one), one)
        n, unit = _count(m["n"] or "1"), m["unit"] or m["past"] or one
        return Time(_back(at, n, unit), at - timedelta(days=ends), one, counted=not one)

    def first_of(self, m: re.Match[str]) -> Time | None:
        """ "The first three months of 2025"."""
        first = date(int(m["year"]), 1, 1)
        n, size = _count(m["n"] or "1"), m["unit"][0].lower()
        if size in "dw":
            return Time(first, min(first + timedelta(days=min(n, 366) * (7 if size == "w" else 1) - 1), date(first.year, 12, 31)))
        months = n * {"m": 1, "q": 3, "y": 12}[size]
        return Time(first, _months_before(first, -months) - timedelta(days=1)) if months <= 12 else None

    def half(self, m: re.Match[str]) -> Time:
        first = date(int(m["year"]), 1 if (m["h"] or m["nth"].lower()) in ("1", "first") else 7, 1)
        return Time(first, _months_before(first, -6) - timedelta(days=1))

    def ago(self, m: re.Match[str]) -> Time | str:
        """ "Two months ago" is that month, "two years ago" that year. Since then is from that very day."""
        n, unit = _count(m["n"]), m["unit"]
        day = _back(self.today, n, unit)
        if unit[0].lower() == "y" and not re.search(r"\b(?:since|from|after|before|until|till)$", m.string[:m.start()].rstrip(), re.I):
            return str(day.year)                # as "last year" is
        return Time(*_around(self.c, day, unit), at=day)

    def older(self, m: re.Match[str]) -> Time:
        return Time(EVER, _back(self.today, _count(m["n"] or m["n2"]), m["unit"] or m["unit2"]) - timedelta(days=1))

    def newer(self, m: re.Match[str]) -> Time:
        return Time(_back(self.today, _count(m["n"] or m["n2"]), m["unit"] or m["unit2"]), self.today)

    def to_date(self, m: re.Match[str]) -> Time:
        return Time(_around(self.c, self.today, m["unit"] or "year")[0], self.today)

    def day(self, m: re.Match[str]) -> Time | None:
        before, after = m.string[:m.start()], m.string[m.end():]
        if m[0][0].isupper() and (re.search(r"\b(?!I )[A-Z][\w&'.-]* $", before) or before and re.match(r"'s [A-Z]", after)):
            return None                         # USA Today, Yesterday's Cafe
        day = self.today - timedelta(days=("yesterday" in m[0].lower()) + ("before" in m[0].lower()))
        return Time(day, day)

    def said(self, m: re.Match[str], year: str | None, make: Callable[[int], Time]) -> Time | None:
        """A month or quarter by its name, of the year it's said to be of. Without one: the last there was, where the
        sentence is about a time at all."""
        if year:
            return make(int(year))
        led = LED.search(m.string[:m.start()])
        after = m.string[m.end():]
        row = IN_A_ROW.match(after) or UP_TO_ONE.match(after) or UP_FROM_ONE.search(m.string[:m.start()]) or led and led["row"]
        if not row and (not led or led["by"].lower() in ("from", "for") and not ALONE.match(after)):
            return None
        t = make(self.today.year)
        return (t if t.first <= self.today else make(self.today.year - 1))._replace(free=True)

    def dated(self, m: re.Match[str]) -> Time | str | None:
        """ "May 5", "May 1 to 15", "the 5th of May"."""
        found, before = m.groupdict(), m.string[:m.start()]
        month = MONTHS.index(m["m"][:3].lower()) + 1
        d, d2 = sorted((int(found.get("d0") or m["d"]), int(found.get("d2") or m["d"])))

        def make(y: int, d: int = d, d2: int = d2) -> Time | None:
            try:
                return Time(date(y, month, d), date(y, month, d2))
            except ValueError:                  # no such day
                return None
        sure = m["year"] or found.get("nth") or found.get("th") or m.re is DATED and (m["m"].lower() != "may" or UP_TO_ONE.match(m.string[m.end():]) or UP_FROM_ONE.search(before))
        if not sure and not LED.search(before) and not re.search(r"\b(?:on|to|and|by)$", before.rstrip(), re.I):
            return None                         # "my 12 March bills", "how much may 3 of us"
        years = [int(m["year"])] if m["year"] else range(self.today.year, self.today.year - 9, -1)
        t = next((t for t in map(make, years) if t and (m["year"] or t.first <= self.today)), None)
        if t is None:
            return None
        t = t._replace(free=not m["year"])
        if (found.get("to") or "").lower() == "and" and not re.search(r"\bbetween$", before.rstrip(), re.I):          # two days, not all that's between
            return " and ".join(self.mark(x._replace(free=t.free)) for x in (make(t.first.year, d, d), make(t.first.year, d2, d2)) if x)
        return t

    def whole(self, m: re.Match[str]) -> Time | str | None:
        """ "May", "May 2025", "Q1 2026", "last May", "May 2024 and 2025"."""
        name = m["p"].lower()
        if name[:3] in MONTHS:
            first, months, unit = MONTHS.index(name[:3]) + 1, 1, "month"
        else:
            first, months, unit = 3 * (int(name[1]) if name[0] == "q" else ORDER[name.split()[0]]) - 2, 3, "quarter"

        def make(y: int) -> Time:
            begins = date(y, first, 1)
            return Time(begins, _months_before(begins, -months) - timedelta(days=1), unit)
        before, after, year = m.string[:m.start()], m.string[m.end():], m["year"] or m["before"]
        if re.match(rf" of\b|-(?!(?:{M}|{Q}|to|end)\b)[a-z]", after, re.I) or not (year or m["which"]) and re.match(r" ?'", after):
            return None                         # March of Dimes, Mar-a-Lago, April's birthday
        in_year = m["year"] and re.match(",? in ", m.string[m.end("p"):])
        if unit == "month" and not (m["before"] or m["which"]) and (TITLE.search(before) or in_year and not (LED.search(before) or PLACED.search(before))):
            return None                         # Dr. May, Mark March in 2024
        lead = m["before"] + " " if m["before"] and m["year"] else ""
        if m["more"] and not re.search(r"\bbetween (?:the )?$", before, re.I):        # the same month of each
            return lead + " and ".join(self.mark(make(int(y))) for y in [year, *re.findall(IN_FIGURES, m["more"])])
        if m["more"]:
            return lead + self.mark(make(int(year))) + m["more"]
        if m["which"] and not year:
            if name == "may" and not ALONE.match(after) and not after.startswith("'"):       # "this may cost"
                return None
            t = make(self.today.year)
            return t if m["which"].lower().strip() == "this" or t.last < self.today else make(self.today.year - 1)
        found = self.said(m, year, make)
        return lead + self.mark(found) if found else None

    # ------------------------------------------------ what they are together
    def of_the_year(self) -> int | None:
        """Where all that's said is without its year, and the sentence names one by itself, it's of that one: "in 2025 from May to
        June", "last year since June", "in 2024, how much was it in May?". The year, then."""
        ids, said = [int(m[1]) for m in re.finditer(MARK, self.text)], [*IN_A_YEAR.finditer(self.text)]
        if len(said) != 1 or not ids or not all(self.times[n].free for n in ids) or re.search(r"\b(?:not|except|excluding|without)\b", self.text, re.I):
            return None
        m, year = said[0], int(said[0]["year"])
        before, after = self.text[:m.start()], (m["papers"] or "") + self.text[m.end():]
        by_itself = m["papers"] or BY_ITSELF.match(after) and (m["led"] or re.search(r"\b(?:last|this) year\b|\byear before last\b", self.q, re.I))
        if not by_itself or JOINED.search(before):
            return None
        then = {int(x[3]) for x in AND_THEN.finditer(self.text)}                # "to June" is the first one after May (beside)
        begin = {n: _in_year(self.times[n], year) for n in ids if n not in then}
        if any(t.first > self.today for t in begin.values()):                   # "this year since November" is said of one that has been
            return None
        for n, t in begin.items():
            self.times[n] = t
        self.text = before + after
        return year

    def beside(self) -> None:
        """One said without its year is of the year that what stands beside it says: "from March to May 2025", "November 2024
        to February", "in March and April 2025"."""
        found = list(re.finditer(MARK, self.text))
        between = [self.text[a.end():b.start()].strip().lower() for a, b in zip(found, found[1:])]
        ids = [int(m[1]) for m in found]
        joins = re.compile(rf"(?:,|,? ?(?:and|or)|&|/|-|–|(?:,? ?and )?(?:{_BY}|{_BEFORE}))(?: the)?")
        ranged = re.compile(rf".*(?:-|–|{_BY}|{_BEFORE})(?: the)?")
        for i in range(len(between) - 1, -1, -1):
            a, b = self.times[ids[i]], self.times[ids[i + 1]]
            to = bool(ranged.fullmatch(between[i])) or bool(re.search(r"\bbetween (?:the )?$", self.text[:found[i].start()], re.I))
            if a.free and joins.fullmatch(between[i]) and (to or not b.free):
                a = _in_year(a, b.first.year)
                self.times[ids[i]] = _in_year(a, b.first.year - 1) if to and a.first > b.first else a
                if b.free:
                    self.times[ids[i]] = self.times[ids[i]]._replace(free=True)
        for i, join in enumerate(between):
            a, b = self.times[ids[i]], self.times[ids[i + 1]]
            if b.free and not a.free and a.at is None and joins.fullmatch(join):
                b = _in_year(b, a.first.year)
                self.times[ids[i + 1]] = _in_year(b, a.first.year + 1) if b.first < a.first else b

    def now(self, unit: str) -> date:
        """Until when "since" goes on."""
        return _around(self.c, self.today, unit)[1] if unit else self.today

    def until(self, t: Time, to: str) -> date:
        """The last day of a stretch that ends with a time, or right before it."""
        if re.fullmatch(_BEFORE, to, re.I):
            return max(t.at or t.first, EVER + timedelta(days=1)) - timedelta(days=1)
        return t.at or t.last

    def range(self, m: re.Match[str]) -> str | None:
        a, ya, b, yb = m.groups()[1], m.groups()[2], m.groups()[-2], m.groups()[-1]
        if m.re is BACKWARDS:
            b, yb, a, ya = m.groups()[1], m.groups()[2], m.groups()[-2], m.groups()[-1]
        if ya and yb:
            return None                         # years are read as years
        begin = self.times[int(a)] if a else Time(date(int(ya), 1, 1), date(int(ya), 12, 31))
        if begin.free and yb:
            begin = _in_year(begin, int(yb))
        end = self.times[int(b)] if b else Time(date(int(yb), 1, 1), date(int(yb), 12, 31))
        to, by = m["to"], m["by"] or "from"
        if a and end.first == end.last == self.today and not re.fullmatch(_BEFORE, to, re.I):
            end = Time(self.today, max(begin.last, self.now(begin.unit)))           # "from last month until today" has this month in it
        first = begin.last + timedelta(days=1) if re.fullmatch(_AFTER, by, re.I) else begin.at or begin.first
        last = self.until(end, to)
        if first > last and not (ya and re.fullmatch(_BEFORE, to, re.I)):       # "this year before last December" is no day at all
            if re.fullmatch(_AFTER, by, re.I) or re.fullmatch(_BEFORE, to, re.I) or m.re is BACKWARDS:
                return None                     # "before March and after May": both, as with years
            first, last = end.at or end.first, begin.last
        return self.mark(Time(first, last))

    def side(self, m: re.Match[str]) -> str:
        t, side = self.times[int(m.groups()[-1])], m["side"]
        if re.fullmatch(_SINCE, side, re.I):
            return self.mark(Time(t.at or t.first, max(t.last if not t.at else self.today, self.now(t.unit))))
        if re.fullmatch(_AFTER, side, re.I):
            first = (t.at or t.last) + timedelta(days=1)
            return self.mark(Time(first, max(first, self.now(t.unit))))
        if re.fullmatch(_BEFORE, side, re.I):
            return self.mark(Time(EVER, self.until(t, side)))
        return self.mark(Time(t.first if t.counted else EVER, self.until(t, side)))


def _plainer(q: str, today: date) -> str:
    """The sentence with fewer ways to say the same: "the current month" is this one, "by the end of May" is until May."""
    unit = r"(?=(?:week|month|quarter|year)\b)"
    named = rf"(?=(?:last|this|{M}|{Q}|{IN_FIGURES})\b)"
    nth, join = "|".join(ORDER), rf"(?:,|,? and| or| ?&| {_BY}) (?:the )?"
    for said, plain in ((r"\bup (?=(?:until|till)\b)", ""), (rf"\b(?:the )?current {unit}", "this "), (rf"\b(?:previous|prior) (?=(?:{OR_SO}(?:{COUNT}) )?{UNIT}\b)", "last "),
                        (rf"\blast (?:calendar|full|whole) {unit}", "last "),
                        (rf"\b(?:since|from) (?:the )?(?:very )?(?:beginning|start) of (?:the|this) {unit}", "since this "),
                        (rf"\b(?:since|from) (?:the )?(?:very )?(?:beginning|start) of {named}", "since "),
                        (rf"\b(?:{_BY}|by) (?:the )?(?:very )?end of (?:the|this) {unit}", "until this "),
                        (rf"\b(?:{_BY}|by) (?:the )?(?:very )?end of {named}", "until "),
                        (rf"\b(?:the )?(?:whole |entire |full )?month of (?={M})", ""),
                        (rf"\b({nth})(?={join}(?:(?:{nth}){join})*(?:{nth}) quarters?\b)", r"\1 quarter"),               # "the first and second quarter"
                        (rf"\b({_BY}) (?-i:(?!N(?:ow|OW) [A-Z]))(?:now|the present(?: day)?)\b", r"\1 today"),                  # not "paid to Now Foods"
                        (r"(?<!\bup )\bto date\b", "to today"),
                        (rf"\b(?:the )?year before last(?: year)?\b(?! (?:week|month|quarter|{M}|{Q}))", str(today.year - 2)), (r"\blast year\b", str(today.year - 1)), (r"\bthis year\b", str(today.year))):
        q = re.sub(said, plain, q, flags=re.I)
    # And then "from 2019 to last year" is read as any years are, as "since 2019 until today" is. Not the year of a month, a day
    # or a part of it: "from May 2025 to today" begins in that May
    of = rf"\b(?:(?:{M}|{Q}){_OF}|(?:half|h[12]|{UNIT} of|\d\d?{NTH}?),? (?:of |in )?)"
    return re.sub(rf"(?:(?P<of>{of})|\b(?:from |since )?)(?P<year>{IN_FIGURES}) (?:onwards?|(?:{_BY}) today)\b",
                  lambda m: m[0] if m["of"] else f"since {m['year']}", q, flags=re.I)


def read(c, q: str, today: date | None = None) -> tuple[set[int], list[tuple[date, date]], str]:
    """The years a sentence names, the stretches of days it means, the earliest first, and the sentence without them.
    `today`: the day it was said on."""
    today = today or date.today()
    r = _Reader(c, " ".join(re.sub(r"[\x02\x03]", " ", q.replace("’", "'")).split()), today)
    r.take(TO_DATE, r.to_date)
    r.text = _plainer(r.text, today)
    for rx, how in ((NEWER, r.newer), (OLDER, r.older), (A_WHILE_AGO, r.ago), (FIRST, r.first_of), (HALF, r.half), (STRETCH, r.stretch),
                    (A_DAY, r.day), (DATED, r.dated), (DAY_OF, r.dated), (WHOLE, r.whole),
                    (AND_NOW, lambda m: m["since"] + r.mark(Time(today, today)))):             # "now" is a time only after another one
        r.take(rx, how)
    year = r.of_the_year()
    r.beside()
    for rx in (BETWEEN, RANGE, BACKWARDS, RANGE):       # once more, for "last week to yesterday until today"
        r.take(rx, r.range)
    r.take(FROM_THEN, lambda m: "since " + f"\x02{m[1]}\x03")
    if year:                                            # "in 2025 since June" ends with it, "in 2025 before June" begins with it
        r.within = date(year, 1, 1), date(year, 12, 31)
    r.take(SIDE, r.side)
    days: list[tuple[date, date]] = []
    for t in sorted((r.times[int(m[1])] for m in re.finditer(MARK, r.text)), key=lambda t: t[:2]):       # two that meet or overlap are one: "last month and this month"
        if days and t.first <= days[-1][1] + timedelta(days=1):
            days[-1] = (days[-1][0], max(days[-1][1], t.last))
        else:
            days.append((t.first, t.last))
    years, rest = years_in(PLAIN.sub(" ", r.text), today)
    return years, days, rest


def only(said: str) -> bool:
    """Whether these words say a time and nothing else, after "in" or "to": "May", "the last three years", "2024 to 2025"."""
    years, days, rest = read(None, f"in {said}")
    return bool(years or days) and not re.search(r"\w", re.sub(r"\b(?:in|the)\b", "", rest, flags=re.I))


def unread(rest: str) -> bool:
    """Whether what's left of a sentence says a time that wasn't understood: "last summer", "on the 14th", "over the holidays"."""
    return bool(TIMES.search(rest))


def sql(years: Collection[int], days: list[tuple[date, date]]) -> tuple[str, list[Any]]:
    """What's of these years or of these days, for a search in items: by the day on the document, else the day its file last
    changed. Those days are the NAS's own. The database goes by Greenwich's clock, where an evening in America is tomorrow
    already: "today" left out what had just come in, and had what came the evening before."""
    def begins(day: date) -> datetime:
        return datetime(day.year, day.month, day.day).astimezone()
    of: list[str] = ["extract(year FROM coalesce(doc_date, mtime::date)) = ANY(%s)"] * bool(years)
    args: list[Any] = [sorted(years)] * bool(years)
    for first, last in days:
        of.append("doc_date BETWEEN %s::date AND %s::date OR doc_date IS NULL AND mtime >= %s AND mtime < %s")
        args += [first.isoformat(), last.isoformat(), begins(first), begins(last + timedelta(days=1))]
    return f"({' OR '.join(of)})", args
