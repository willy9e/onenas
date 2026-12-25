"""Document types: what a paper is about, whatever its file format. Each has a line saying what belongs in it,
which the AI is given with the list. The groups are headings on screen only. "other" (shown as Uncategorized)
is for what fits none of them.

Add-ons look for words in a type ("receipt", "insurance"), so keep the names that are here, and don't name one
with a word that means something else to them: "policies" isn't "policy", which they take for insurance.
"""
from __future__ import annotations

import re

GROUPS: list[tuple[str, dict[str, str]]] = [
    ("Money", {
        "invoice": "a request for payment for specific work or goods, usually numbered",
        "receipt": "proof something was paid for, order confirmations",
        "bill": "utilities, phone, tuition, fines and other charges to pay",
        "statement": "credit card and other account summaries",
        "bank": "checking and savings statements, other bank paperwork",
        "tax": "W-2, 1099, 1098, tax returns, property tax notices",
        "payroll": "pay stubs, direct deposit forms, timesheets",
        "investment": "brokerage, retirement, 401(k), stock and crypto records",
        "loan": "mortgages, car and student loans, promissory notes, payoff letters",
        "quote": "estimates, bids and proposals for work not yet done",
        "purchase order": "an order a business sends to a supplier",
        "benefits": "Social Security, unemployment, VA and workplace benefits",
        "donation": "charity receipts and acknowledgments",
        "budget": "budgets, forecasts, expense trackers",
    }),
    ("Business and legal", {
        "contract": "signed agreements, purchase agreements, statements of work, NDAs",
        "lease": "rental agreements, their renewals and addenda",
        "business filing": "articles of organization or incorporation, state annual reports, EIN letters, DBAs, dissolution",
        "business record": "operating agreements, bylaws, minutes, resolutions, ownership records",
        "court": "complaints, summonses, subpoenas, motions, judgments, evictions, divorce decrees",
        "estate": "wills, trusts, powers of attorney, health care directives, probate",
        "property": "deeds, closing papers, surveys, liens, easements, HOA records",
        "permit": "building permits, zoning, business and professional licenses",
        "intellectual property": "patents, trademarks, copyrights",
        "policies": "rules, terms, privacy policies, compliance documents (not insurance)",
        "legal": "affidavits, demand letters, releases, notarized papers that fit no other legal type",
    }),
    ("Personal", {
        "insurance": "policies, declarations pages, proof of coverage",
        "medical": "lab results, visit summaries, prescriptions, explanations of benefits",
        "id": "passports, driver's licenses, ID and Social Security cards",
        "vital record": "birth, marriage and death certificates, adoption, name changes",
        "certificate": "diplomas, awards, training certificates",
        "immigration": "visas, green cards, naturalization, USCIS notices",
        "military": "DD-214, orders, service records",
        "vehicle": "titles, registrations, service history, accident reports",
        "travel": "itineraries, boarding passes, tickets for a trip, reservations",
        "pet": "vet records, vaccinations, adoption, pet licenses",
    }),
    ("Work and school", {
        "employment": "offer letters, reviews, HR forms, terminations",
        "resume": "resumes, CVs, cover letters",
        "school": "quizzes, homework, syllabi, lecture slides, class notes, transcripts",
        "research": "academic papers, studies, theses",
        "report": "inspections, appraisals, annual and progress reports",
        "presentation": "slide decks and pitch decks",
        "marketing": "flyers, brochures, ads, listings",
        "notes": "meeting notes, to-do lists, drafts, journals",
    }),
    ("General paperwork", {
        "letter": "letters and notices that fit nothing more specific",
        "form": "applications and questionnaires that fit nothing more specific",
        "shipping label": "shipping labels, packing slips, tracking, customs forms",
        "email": "saved emails and message threads",
        "event": "invitations, event tickets, programs, schedules",
        "manual": "owner's manuals, instructions, setup guides",
        "warranty": "warranty certificates, protection plans",
    }),
    ("Creative and reference", {
        "photo": "a picture of people, places or things (a photo of a paper gets the paper's type)",
        "screenshot": "a screen capture",
        "design": "logos, artwork, mockups",
        "plan": "blueprints, floor plans, CAD drawings, maps",
        "book": "books, e-books, comics",
        "article": "news, magazine pieces, saved web pages",
        "recipe": "recipes, meal plans",
        "music": "sheet music, lyrics, scripts",
    }),
    ("Digital", {
        "data": "exports, contact lists, inventories, logs",
        "code": "source code, settings files",
        "credentials": "license keys, recovery codes, account details",
    }),
]
OTHER = "other"
DOC_TYPES = [t for _, types in GROUPS for t in types] + [OTHER]

# Too general to name a file after: its title says more
VAGUE = {OTHER, "letter", "legal", "form", "notes", "data", "email", "article", "photo", "screenshot", "design"}

# What a model says when it means one of the above
ALSO = {
    "pay stub": "payroll", "paystub": "payroll", "payslip": "payroll", "timesheet": "payroll", "estimate": "quote", "proposal": "quote", "bid": "quote",
    "mortgage": "loan", "promissory note": "loan", "brokerage": "investment", "retirement": "investment", "tax form": "tax", "tax document": "tax", "tax return": "tax",
    "bank statement": "bank", "credit card statement": "statement", "agreement": "contract", "nda": "contract", "rental agreement": "lease",
    "articles of organization": "business filing", "articles of incorporation": "business filing", "business": "business record", "bylaws": "business record",
    "operating agreement": "business record", "will": "estate", "trust": "estate", "power of attorney": "estate", "deed": "property", "real estate": "property",
    "license": "permit", "patent": "intellectual property", "trademark": "intellectual property", "terms": "policies", "terms of service": "policies",
    "passport": "id", "identification": "id", "birth certificate": "vital record", "marriage certificate": "vital record", "diploma": "certificate", "award": "certificate",
    "visa": "immigration", "registration": "vehicle", "itinerary": "travel", "boarding pass": "travel", "veterinary": "pet", "cv": "resume", "cover letter": "resume",
    "quiz": "school", "exam": "school", "homework": "school", "assignment": "school", "syllabus": "school", "transcript": "school", "academic": "school",
    "research paper": "research", "thesis": "research", "slides": "presentation", "flyer": "marketing", "brochure": "marketing", "note": "notes",
    "application": "form", "questionnaire": "form", "shipping": "shipping label", "packing slip": "shipping label", "customs form": "shipping label", "invitation": "event", "guide": "manual", "instructions": "manual",
    "image": "photo", "picture": "photo", "artwork": "design", "logo": "design", "blueprint": "plan", "floor plan": "plan", "map": "plan", "ebook": "book", "comic": "book",
    "news": "article", "sheet music": "music", "lyrics": "music", "log": "data", "dataset": "data", "source code": "code", "configuration": "code",
}


def named(said: object) -> str | None:
    """The type a model means: one from the list, "other" when it isn't one, None when it said nothing."""
    t = re.sub(r"[\s_-]+", " ", str(said or "")).strip().lower()
    if not t or t in ("none", "null"):
        return None
    for x in (t, t.removesuffix("s")):
        if x in DOC_TYPES:
            return x
        if x in ALSO:
            return ALSO[x]
    return OTHER


def guide() -> str:
    """The list as the AI reads it, a line each."""
    return "\n".join(f"- {t}: {what}" for _, types in GROUPS for t, what in types.items()) + f"\n- {OTHER}: only when none of the above fits"


def grouped() -> list[dict[str, object]]:
    """The list as the page shows it: a heading and its types."""
    return [{"label": label, "types": list(types)} for label, types in GROUPS]
