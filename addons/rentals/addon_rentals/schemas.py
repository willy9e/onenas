"""The Rentals add-on's replies (see app/onenas/schemas.py for how these are used)."""
from typing import Any, Literal, NotRequired, TypedDict

from onenas.schemas import ISODate, ISOTime, Item


# ---------------------------------------------------------------- properties
class Property(TypedDict):
    id: int
    name: str
    address: str | None
    folders: list[str]
    keywords: list[str]
    created_at: NotRequired[ISOTime]
    # the list adds what it found
    n: NotRequired[int]
    year_total: NotRequired[float]
    next_date: NotRequired[ISODate | None]
    year: NotRequired[int]


class PropertyYear(TypedDict):
    year: int
    n: int
    total: float
    by: dict[str, float]


class PropertyBucket(TypedDict):
    key: str
    label: str
    n: int
    total: float
    items: list[Item]


class PropertyDetail(TypedDict):
    """A property's documents for a year, sorted into buckets."""
    property: Property
    year: int | None
    years: list[PropertyYear]
    buckets: list[PropertyBucket]
    upcoming: list[Item]
    total: int
    labels: dict[str, str]


class ReportLine(TypedDict):
    line: str
    label: str
    kind: Literal["income", "expense"]
    total: float
    items: list[Item]


class PropertyReport(TypedDict):
    """A property's year by Schedule E line."""
    property: Property
    year: int
    lines: list[ReportLine]
    income: float
    expenses: float
    net: float
    no_amount: list[Item]
    unsorted: list[Item]
    documents: int



# ---------------------------------------------------------------- bank transactions
class BankTxn(TypedDict):
    """A transaction from a bank export. Money out is negative."""
    id: int
    account: str
    posted: ISODate
    amount: float
    payee: str
    memo: str
    property_id: int | None
    property: str | None
    line: str | None                # a Schedule E line, or "personal" / "transfer"
    line_label: str | None
    tagged_by: Literal["auto", "you"] | None
    receipt_id: int | None
    receipt_by: Literal["auto", "you"] | None
    receipt: str | None
    no_receipt: bool
    needs_receipt: bool
    file_id: int | None             # the export it came from


class BankAccount(TypedDict):
    account: str
    n: int
    first: ISODate
    last: ISODate
    property_id: int | None


class BankLine(TypedDict):
    line: str
    label: str
    kind: Literal["income", "expense", "skip"]


class BankCounts(TypedDict):
    all: int
    untagged: int
    receipt: int


class BankList(TypedDict):
    rows: list[BankTxn]
    total: int
    counts: BankCounts
    accounts: list[BankAccount]
    lines: list[BankLine]
    files: int


class BankUpdate(TypedDict):
    txn: BankTxn
    also: int                       # other transactions of the same payee tagged with it


class ReceiptCandidate(TypedDict):
    id: int
    path: str
    name: str
    title: str | None
    correspondent: str | None
    amount: float
    doc_date: ISODate
    ext: str | None
    kind: str | None
    score: int


class BankReportLine(TypedDict):
    line: str
    label: str
    kind: Literal["income", "expense"]
    total: float
    txns: list[BankTxn]


class BankReport(TypedDict):
    """A property's year by Schedule E line, from its bank transactions."""
    property: Property
    year: int
    lines: list[BankReportLine]
    income: float
    expenses: float
    net: float
    untagged: list[BankTxn]
    missing_receipts: list[BankTxn]
    txns: int


ROUTES: dict[tuple[str, str], Any] = {
    ("GET", "/api/properties"): list[Property],
    ("GET", "/api/properties/{pid}"): PropertyDetail,
    ("GET", "/api/properties/{pid}/report"): PropertyReport,
    ("GET", "/api/bank"): BankList,
    ("POST", "/api/bank/{tid}"): BankUpdate,
    ("GET", "/api/bank/{tid}/receipts"): list[ReceiptCandidate],
    ("GET", "/api/bank/report"): BankReport,
}
