"""Reading a document with rules: what kind it is, who it's from, its date, amount and due date, and a
line saying so. No AI: patterns that common bills, receipts, statements, policies and forms follow, so
every NAS gets key details. The AI add-on reads better (odd layouts, summaries in words) and takes over
when it's there (reading.py).

Rules leave a detail empty rather than guess: a wrong amount in a rent roll is worse than none.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from . import config, expiry

DATE = expiry.DATE
_DATE = re.compile(DATE)
MONEY = r"(?:US?D?\s*)?\$?\s*(-?\d{1,3}(?:,\d{3})+(?:\.\d{2})?|-?\d+\.\d{2})(?!\d|%|/)"

# (type, phrase, how much it says). The most points wins, if there are enough.
TYPES: list[tuple[str, re.Pattern[str], int]] = [(t, re.compile(p, re.I | re.M), n) for t, p, n in (
    ("tax", r"\bform\s+(?:w-?2|w-?9|1099|1098|1095|1040|k-1|990)\b|\bschedule (?:c|e|k-1)\b", 6),
    ("tax", r"internal revenue service|omb no\.?\s*1545|property tax (?:bill|statement|notice)|tax return", 4),
    ("tax", r"withh(?:eld|olding)|taxable", 1),
    ("lease", r"(?:residential |commercial )?(?:lease|rental) agreement", 6),
    ("lease", r"\blandlord\b|\btenant\b|\blessee\b", 2),
    ("lease", r"security deposit|the premises", 1),
    ("insurance", r"declarations?(?: page)?\b|policy (?:number|period|renewal|no\b)|certificate of insurance|proof of insurance", 4),
    ("insurance", r"(?:homeowners?|auto|renters?|umbrella|life|flood) (?:insurance|policy)", 4),
    ("insurance", r"\bpremium\b|deductible|\binsured\b|coverage", 2),
    ("medical", r"explanation of benefits|after visit summary|lab results?|discharge summary|immunization|prescription", 6),
    ("medical", r"\bpatient\b|date of service|\bprovider\b|diagnosis|\bclinic\b|\bhospital\b|\bdental\b", 2),
    ("bank", r"(?:checking|savings|share|money market) (?:account|savings|summary)?|ending balance|beginning balance", 3),
    ("bank", r"deposits and (?:other )?credits|withdrawals|dividends paid|direct deposit|available balance", 2),
    ("receipt", r"\breceipt\b|change due|\bcashier\b|\breg(?:ister)?\s*#?\s*\d|thank you for (?:shopping|your (?:order|purchase))", 3),
    ("receipt", r"(?:visa|mastercard|amex|discover|debit)\s*[*x.#]*\s*\d{4}|\bsubtotal\b|returns? within", 2),
    ("receipt", r"order (?:number|confirmation|confirmed)|payment received|paid in full|charged to (?:your )?card|\bis booked\b", 3),
    ("invoice", r"^\s*(?:tax )?invoice\b|\binvoice\s*(?:#|no\b|number|date|\d)", 6),
    ("invoice", r"\bbill to\b|terms:?\s*(?:net|due)|\bnet \d\d\b", 3),
    ("bill", r"(?:amount|balance|total) due|payment due|due date|pay(?:able|ment)? by|please pay|autopay|late (?:fee|payment)|past due", 3),
    ("bill", r"\bkwh\b|therms|gallons used|service address|meter read|previous balance|billing period|renewal notice|bill date|current charges|service from", 3),
    ("statement", r"closing date|minimum payment|(?:account|billing|earnings|member|credit card|monthly) statement|statement (?:period|date|of account)", 4),
    ("payroll", r"gross pay|net pay|pay period", 4),
    ("investment", r"(?:retirement|investment|brokerage)(?: \w+){0,2} statement|\b401\(?k\)? plan\b", 6),
    ("statement", r"(?:quarterly|annual)(?: \w+){0,2} statement", 4),
    ("business filing", r"articles of (?:organization|incorporation|amendment|dissolution)|certificate of (?:formation|incorporation|good standing)|employer identification number", 6),
    ("business record", r"operating agreement of|\bbylaws of\b|minutes of the (?:\w+ ){0,3}meeting", 6),
    ("estate", r"last will and testament|(?:durable |medical )?power of attorney|revocable (?:living )?trust|advance (?:health ?care )?directive", 6),
    ("property", r"(?:warranty|quitclaim|grant) deed|closing disclosure", 6),
    ("vital record", r"certificate of (?:live )?birth|birth certificate|certificate of (?:marriage|death)|(?:marriage|death) certificate", 6),
    ("vehicle", r"certificate of title", 6),
    ("shipping label", r"packing slip|bill of lading|ups ground|usps (?:priority|ground)|\b1Z[0-9A-Z]{16}\b", 5),
    ("warranty", r"warranty (?:certificate|registration|card)|extended warranty|protection plan", 4),
    ("warranty", r"limited warranty", 2),
    ("manual", r"(?:owner'?s|user'?s?|instruction|installation|service|operating) (?:manual|guide|instructions)|quick start|troubleshooting|error codes?", 5),
    ("contract", r"\bthis agreement\b|in witness whereof|\bthe parties\b|statement of work|purchase agreement", 4),
    ("id", r"\bpassport\b[\s\S]{0,80}(?:\bno\b|number|nationality|surname)|driver'?s? licen[cs]e (?:no|number|class)", 6),
    ("letter", r"^\s*dear\s+\S+", 4),
    ("letter", r"^\s*(?:sincerely|yours truly|best regards|kind regards),?|^\s*re:\s", 2),
    ("report", r"\b(?:annual|inspection|appraisal|quarterly|progress|final) report\b|executive summary|summary of findings", 4),
    ("resume", r"\bcurriculum vitae\b|^\s*r[eé]sum[eé]\s*$", 5),
    ("resume", r"^\s*(?:(?:professional|work|relevant|employment) (?:experience|history)|experience|employment)\s*:?\s*$", 3),
    ("resume", r"^\s*(?:education|(?:technical |core |key )?skills|core competencies|certifications|professional summary)(?: (?:and|&) \w+)?\s*:?\s*$", 2),
    ("resume", r"\bresume\b|\bcv\b", 2),
)]
CATEGORY = {"tax": "Taxes & Finance", "bank": "Taxes & Finance", "insurance": "Insurance", "medical": "Medical", "receipt": "Receipts", "manual": "Manuals", "warranty": "Manuals",
            "lease": "Legal & Contracts", "contract": "Legal & Contracts", "bill": "Home", "invoice": "Taxes & Finance", "statement": "Taxes & Finance", "resume": "Work",
            "payroll": "Work", "investment": "Taxes & Finance", "business filing": "Legal & Contracts", "business record": "Legal & Contracts", "estate": "Legal & Contracts",
            "property": "Legal & Contracts", "vehicle": "Vehicles"}
WORDS = [(c, re.compile(p, re.I)) for c, p in (
    ("Vehicles", r"\bvehicle|registration renewal|\bvin\b|oil change|odometer|license plate|\bdmv\b|auto (?:policy|repair)"),
    ("School", r"\bschool\b|\bstudent\b|transcript|tuition|principal\b|\bteacher\b"),
    ("Work", r"gross pay|net pay|pay period|employee (?:id|handbook)|offer letter"), ("Medical", r"\bpatient\b|\bdental\b|pharmacy"))]

# What the amount to know is called, most telling first. A "subtotal" is never the total.
_GAP = r"\W{0,3}(?:\(?usd\)?)?[\s.:_]*"
TOTALS = [re.compile(p + _GAP + MONEY, re.I) for p in (
    r"(?:amount|balance|total) (?:now )?(?:due|owed)", r"(?:please pay|pay this amount|total payable|total to pay|you owe)", r"net pay",
    r"(?:total|amount) (?:charged|paid)(?: to [a-z ]{1,20})?", r"new balance", r"(?:grand|order|invoice|estimate|project|contract) total",
    r"(?:total|annual|monthly|renewal)(?: \w+){0,2} premium(?: is)?", r"(?:assessment|fee|dues|cost|price)[^.\n$]{0,30}? is")]
TOTAL = re.compile(r"(?<!sub)(?<!sub[ -])\btotal(?: (?:amount|cost|price|fees?|charges))?" + _GAP + MONEY, re.I)
RENT = re.compile(r"(?:monthly )?rent(?: amount)?" + _GAP + MONEY, re.I)
NO_AMOUNT = {"bank", "tax", "manual", "lease", "contract", "warranty", "id", "report", "medical", "resume",
             "investment", "business filing", "business record", "estate", "property", "vital record", "vehicle", "shipping label"}

_ON = r"[\s:.\-–]*(?:is |on |of |by |before )?"
_WHEN = [re.compile(p + _ON + DATE, re.I) for p in (
    r"(?:statement|closing|invoice|bill(?:ing)?|issue|notice|letter|order|pay|receipt|report|document|transaction|purchase) date",
    r"(?:date )?(?:of )?(?:issued?|processed|printed|prepared|billed|ordered|purchased|mailed|placed)", r"(?:is made|made and entered into|dated|entered into)(?: as of| this)?", r"(?:^|\n)\s*(?:date|visit)")]
_THROUGH = re.compile(r"(?:statement |billing |closing )?period.{0,12}?" + DATE + r"\s*(?:through|thru|to|-|–)\s*" + DATE, re.I)
_RANGE = re.compile(DATE + r"\s*(?:through|thru|to|-|–)\s*" + DATE, re.I)
_DUE = [re.compile(p + _ON + DATE, re.I) for p in (
    r"(?:payment )?due(?: date)?", r"(?:please )?pa(?:y|yment|yable|id)(?: \w+)? by", r"registration expires", r"(?:term|lease)[^.\n]{0,60}?\bends?", r"\band ends?", r"(?:date of )?expir(?:es|ation)(?: date)?")]
_COVERED = re.compile(r"(?:(?:policy|coverage|warranty) period|effective).{0,12}?" + DATE + r"\s*(?:through|thru|to|-|–)\s*" + DATE, re.I)

ORG = re.compile(r"\b(?:inc|llc|ltd|corp(?:oration)?|company|co|bank|credit union|insurance|assurance|energy|electric|power|water|gas|utilities|university|college|academy|school|hospital|clinic|health|dental|"
                 r"city of|county|state of|department|division|agency|services?|hardware|market|store|supply|roofing|plumbing|heating|cooling|construction|landscaping|association|airlines?|air|wireless|"
                 r"communications|mutual|lending|mortgage|holdings|partners|group|rewards)\b\.?", re.I)
# Lines at the top that say what the paper is, or who it's for, not who sent it
_NOT_WHO = re.compile(r"^(?:page \d|(?:tax )?invoice\b|bill\b|receipt\b|statement\b|form \w|date\b|account\b|to:|for:|subject\b|re:|dear\b|sub ?total\b|total\b|your\b|this\b|important\b|notice\b|https?:|www\.|"
                      r"confidential|original|copy|\d+ x\b|p\.? ?o\.? box|(?:residential |commercial )?(?:lease|rental) agreement|vehicle registration|explanation of|(?:order|booking|payment|trip) confirm|thanks?\b|"
                      r"(?:\w+ )?(?:inspection|appraisal|progress|annual) report|(?:homeowners?|auto|renters?|life) (?:policy|insurance)|policy\b|estimate\b|quote\b|passport\b|notes?\b|financial aid|recipient|payer|"
                      r"employee|patient|student|passenger|property\b|summary\b|surname|service (?:from|address)|\W*\d[\d\W]*$)", re.I)
_LABEL = re.compile(r"^\s*(?:employer|from|remit to|seller|landlord|issued by|sold by|(?:recipient'?s?/)?lender'?s?(?: name)?)\s*:\s*([^\n:]{3,60})|^\s*(?:inspected|prepared|issued|sold) by:?\s+([A-Z][^\n:]{2,60})", re.I | re.M)


def _money(s: str) -> float | None:
    try:
        return round(float(s.replace(",", "")), 2)
    except ValueError:
        return None


def _all(rx: re.Pattern[str], text: str, group: int = 1) -> list[date]:
    return [d for m in rx.finditer(text) if (d := expiry.parse_date(m.group(group))) and 1990 <= d.year <= 2100]


def kind(text: str, name: str = "") -> tuple[str | None, int]:
    """The document type and how many points it got, or (None, 0) when nothing says enough."""
    pts: dict[str, int] = {}
    head = text[:6000]
    for t, rx, n in TYPES:
        k = len(rx.findall(head))
        if k:
            pts[t] = pts.get(t, 0) + n + min(k - 1, 2)
        if re.search(rx, name.replace("_", " ").replace("-", " ")):
            pts[t] = pts.get(t, 0) + 2
    if pts.get("id", 0) < 6 and re.search(r"registration", head, re.I) and "bill" in pts:
        pts["bill"] += 2                          # a renewal notice is something to pay
    if "receipt" in pts and re.search(r"\btotal\b", head, re.I) and not re.search(r"\bdue\b(?! *0\.00)", re.sub(r"change due", "", head, flags=re.I), re.I):
        pts["receipt"] += 2                       # already paid: a total and nothing due
    if not pts:
        return None, 0
    best = max(pts, key=lambda t: pts[t])
    return (best, pts[best]) if pts[best] >= 4 else (None, pts[best])


def sender(text: str, known: list[str] | None = None) -> str | None:
    """Who it's from: a sender this NAS already has files from, or the name at the top."""
    top = text[:1500].lower()
    for k in known or []:                         # the ones with the most files first
        if len(k) >= 4 and re.search(r"(?<!\w)" + re.escape(k.lower()) + r"(?!\w)", top):
            return k
    if m := _LABEL.search(text[:3000]):
        return _tidy(re.split(r" on \d|, \d", m.group(1) or m.group(2))[0])
    if m := re.search(r"between\s+([A-Z][^,(\n]{2,60}?)\s*(?:\(|,| and )", text[:3000]):
        return _tidy(m.group(1))
    lines = [p for ln in text.splitlines()[:16] for p in [re.split(r"\s{3,}|\t|\||\s[-–—]\s", ln.strip())[0].strip(" -–—*#:")] if p]
    good = [ln for ln in lines if 3 <= len(ln) <= 60 and len(ln.split()) <= 8 and not _NOT_WHO.search(ln) and not re.search(r"[.!?:]\s", ln)
            and sum(c.isalpha() or c == " " for c in ln) >= len(ln) * 0.75]
    if org := next((ln for ln in good if ORG.search(ln)), None):
        return _tidy(org)
    return _tidy(good[0]) if good and good[0] in lines[:2] and len(good[0].split()) <= 5 else None


def _tidy(s: str) -> str | None:
    s = re.sub(r"^\s*(?:administered|prepared|issued|provided|sent|sold) by:?\s+", "", s, flags=re.I)
    s = re.sub(r"\s+(?:parking )?(?:citation|statement|invoice|receipt|estimate|quote|notice|bill)\s*$", "", s, flags=re.I)
    s = re.sub(r"\s*(?:#\s*\d+|\bstore\s+\d+)\s*$", "", re.sub(r"\s+", " ", s), flags=re.I).strip(" ,.-")
    if s.isupper():
        small, keep = ("AND", "OF", "THE", "FOR"), ("LLC", "USA", "AAA", "CVS", "UPS", "HOA", "INC")
        s = " ".join(w if w in keep else w.lower() if w in small else w.capitalize() for w in s.split())
        s = s[:1].upper() + s[1:]
    return s[:100] or None


def amount(text: str, typ: str | None) -> float | None:
    if typ in NO_AMOUNT:
        return None
    for rx in TOTALS:
        if found := [v for m in rx.finditer(text) if (v := _money(m.group(1))) is not None and v > 0]:
            return found[0]
    found = [v for m in TOTAL.finditer(text) if (v := _money(m.group(1))) is not None and v > 0]
    return found[-1] if found else None           # a plain "total" is the last one on the page


def doc_date(text: str, typ: str | None) -> date | None:
    if typ == "resume":
        return None                               # its dates are the jobs'
    soon = date.today() + timedelta(days=366)
    if typ == "bank" and (d := _all(_THROUGH, text, 2)):
        return d[0]
    if typ in ("bank", "statement", "investment", "payroll") and not re.search(r"(?:statement|closing|pay) date", text, re.I) and (d := _all(_RANGE, text[:700], 2)):
        return d[0]                               # "July 1 - September 30": the day it goes up to
    for rx in _WHEN:
        if d := [x for x in _all(rx, text) if x <= soon]:
            return d[0]
    if typ in ("tax", "manual", "warranty", "id", None):
        return None
    d = [x for x in _all(_DATE, text[:700]) if x <= soon]
    return d[0] if d else None


def due(text: str, typ: str | None, made: date | None) -> date | None:
    if typ == "resume":
        return None
    if typ in ("insurance", "warranty") and (d := _all(_COVERED, text, 2)):
        return d[0]
    if typ in ("bank", "medical", "tax", "receipt", "manual", None):
        return expiry.find_expiry(text, made)
    for rx in _DUE:
        if d := [x for x in _all(rx, text) if not made or x >= made]:
            return max(d) if typ in ("lease", "id") else d[0]
    return expiry.find_expiry(text, made)


SAY = {"bill": "Bill", "invoice": "Invoice", "receipt": "Receipt", "statement": "Statement", "bank": "Bank statement", "tax": "Tax document", "lease": "Lease", "insurance": "Insurance document",
       "medical": "Medical document", "contract": "Contract", "warranty": "Warranty", "manual": "Manual", "letter": "Letter", "id": "Identity document", "report": "Report", "resume": "Resume", "other": "Document",
       "payroll": "Pay stub", "investment": "Investment statement", "business filing": "Business filing", "business record": "Business record", "estate": "Estate document",
       "property": "Property document", "vital record": "Vital record", "vehicle": "Vehicle title", "shipping label": "Shipping paper"}


def read(item: dict[str, Any], known: list[str] | None = None) -> dict[str, Any]:
    """The same shape as the AI's answer (addons/ai), with what rules can tell and nothing else."""
    text = item.get("text_content") or ""
    out: dict[str, Any] = {"summary": None, "title": None, "doc_type": None, "correspondent": None, "amount": None, "doc_date": None, "expires": None, "category": None, "tags": [],
                           "suggested_folder": "", "suggested_name": "", "confidence": 0.0, "reason": ""}
    if len(text.strip()) < 40 or item.get("kind") in ("code", "archive", "audio", "video"):
        return out
    typ, _ = kind(text, item.get("name") or "")
    cat = next((c for c, rx in WORDS if rx.search(text[:4000])), None) if typ not in ("tax", "insurance", "manual", "resume") else None
    if cat == "Medical" and typ not in ("medical", "bill", "receipt", "invoice", "letter"):
        cat = None
    cat = cat or CATEGORY.get(typ or "")
    out["category"] = cat if cat in config.CATEGORIES else None
    if typ is None:                               # what kind isn't clear: only what it says in so many words
        said = [x for rx in _WHEN for x in _all(rx, text)] or _all(_DATE, text[:300])
        who = sender(text, known)
        if sum(map(bool, (amount(text, None), said, who and (who in (known or []) or ORG.search(who))))) < 2:
            return out
        typ = "other"
    if typ not in config.DOC_TYPES:
        return out
    # a resume is from the person named at its top, not an employer or a school further down
    who = sender(re.sub(r"^\s*(?:r[eé]sum[eé]|curriculum vitae)\s*\n", "", text, flags=re.I).strip().split("\n")[0]) if typ == "resume" else sender(text, known)
    made = doc_date(text, typ)
    ends = due(text, typ, made)
    amt = amount(text, typ)
    if made and ends and (ends < made or typ in ("bill", "invoice", "statement", "receipt", "payroll", "other") and (ends - made).days > 400):
        ends = None                               # "next vaccine due 2029" isn't when to pay
    what = SAY[typ]
    year = str(made.year) if made else (m.group(1) if typ == "tax" and (m := re.search(r"\b(20[0-3]\d)\b", text[:400])) else "")
    out.update(doc_type=typ, correspondent=who, amount=amt, doc_date=made.isoformat() if made else None, expires=ends.isoformat() if ends else None,
               title=f"Resume - {who}" if typ == "resume" and who else (f"{who}: {what[0].lower() + what[1:]}" if who else what) + (f", {made:%B %Y}" if made else f" {year}" if year else ""),
               tags=[t for t in dict.fromkeys([what.lower(), (who or "").lower()[:40], year]) if t],
               summary=(what + (f" from {who}" if who else "") + (f", {made:%B} {made.day}, {made.year}" if made else "") + (f", {'net pay' if what == 'Pay stub' else 'for'} ${amt:,.2f}" if amt else "")
                        + (f". {'Ends' if typ in ('lease', 'insurance', 'warranty', 'id', 'contract') else 'Due'} {ends:%B} {ends.day}, {ends.year}" if ends else "") + "."))
    return out
