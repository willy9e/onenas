"""Bank transactions, read from the bank exports on the NAS (.ofx .qfx .qbo, and bank .csv files).

Each transaction can be tagged to a property and a Schedule E line, and paired with its receipt
(a document whose amount and date match). OneNAS tags and pairs what it can by itself: a payee you
tagged before, an account that's all one property's, a property's words (its street address) in
the payee, and a receipt with the same amount a few days earlier. A property's year can then be
reported from the bank, and money out that has no receipt is easy to find.
"""
import csv
import hashlib
import io
import logging
import os
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import Response

from onenas import accounts, activity, config, db, formats
from onenas.addon_kit import typed_number
from . import properties

log = logging.getLogger("onenas.bank")
router = APIRouter()

BANK_EXT = (".ofx", ".qfx", ".qbo")
CSV_MAX = 10 * 1024 * 1024
SKIP_LINES = {"personal": "Not a rental cost", "transfer": "Transfer between accounts"}
NO_RECEIPT_NEEDED = {"12"}            # mortgage interest: the lender's statement is the record
LINES = [{"line": k, "label": label, "kind": kind} for k, label, kind, _ in properties.SCHED_E] + \
        [{"line": k, "label": v, "kind": "skip"} for k, v in SKIP_LINES.items()]
LINE_LABEL = {x["line"]: x["label"] for x in LINES}
KIND = {k: kind for k, _, kind, _ in properties.SCHED_E}


# ---------------------------------------------------------------- reading exports
def _amount(v) -> Decimal | None:
    s = str(v or "")
    s = s.strip("".join(ch for ch in s if ch.isspace() or unicodedata.category(ch) == "Sc"))    # around it: inside, "12€50" isn't 1250
    neg = s.startswith("(") and s.endswith(")")         # money out, as some write it: "(45.00)", or a spreadsheet "$(45.00)"
    try:
        d = Decimal(typed_number(s.strip("()")))
    except (ValueError, InvalidOperation):
        return None
    return -d if neg else d


def _made_id(posted, amount, payee, n):
    """An id for a row the bank gave none: the same row in two overlapping exports gets the same one."""
    return "row:" + hashlib.blake2b(f"{posted}|{amount}|{payee.lower()}|{n}".encode(), digest_size=10).hexdigest()


def read_ofx(full) -> tuple[str, list[dict[str, Any]]]:
    with open(full, "r", errors="ignore") as f:
        data = f.read(20 * 1024 * 1024)
    org = formats._ofx_val(data, "ORG") or formats._ofx_val(data, "FID") or "Bank"
    acct = formats._ofx_val(data, "ACCTID") or ""
    last4 = re.sub(r"\D", "", acct)[-4:]
    kind = (formats._ofx_val(data, "ACCTTYPE") or ("credit card" if "<CCSTMTRS>" in data.upper() else "account")).lower()
    account = f"{org} {kind}" + (f" ending {last4}" if last4 else "")
    out: list[dict[str, Any]] = []
    seen: dict[tuple, int] = {}
    for t in re.finditer(r"<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|</BANKTRANLIST>)", data, re.S | re.I):
        b = t.group(1)
        posted = formats._ofx_date(formats._ofx_val(b, "DTPOSTED"))
        amount = _amount(formats._ofx_val(b, "TRNAMT"))
        if posted is None or amount is None:
            continue
        payee = (formats._ofx_val(b, "NAME") or formats._ofx_val(b, "PAYEE") or "").strip()[:200]
        memo = (formats._ofx_val(b, "MEMO") or "").strip()[:300]
        fitid = (formats._ofx_val(b, "FITID") or "").strip()[:100]
        if not fitid:
            k = (posted, amount, payee.lower())
            seen[k] = seen.get(k, 0) + 1
            fitid = _made_id(posted, amount, payee, seen[k])
        out.append({"fitid": fitid, "posted": posted, "amount": amount, "payee": payee, "memo": memo})
    return account, out


DATE_COLS = ("date", "posted date", "posting date", "transaction date", "trans. date", "post date")
DESC_COLS = ("description", "payee", "name", "merchant", "details", "transaction description")
MEMO_COLS = ("memo", "notes", "category", "type")
AMOUNT_COLS = ("amount", "transaction amount")
DEBIT_COLS = ("debit", "withdrawal", "withdrawals", "money out", "debit amount")
CREDIT_COLS = ("credit", "deposit", "deposits", "money in", "credit amount")


def _pick(cols, names):
    for n in names:
        if n in cols:
            return cols[n]
    return None


def _csv_date(s) -> date | None:
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%Y/%m/%d", "%m-%d-%Y", "%b %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s[:len(datetime.now().strftime(fmt)) + 2].strip(), fmt).date()
        except ValueError:
            continue
    return None


def read_csv(full, name) -> tuple[str, list[dict[str, Any]]] | None:
    """A bank's CSV export (a date, a description, and an amount or debit/credit columns), or None."""
    if os.path.getsize(full) > CSV_MAX:
        return None
    with open(full, "r", errors="ignore", newline="") as f:
        text = f.read()
    rows = list(csv.reader(io.StringIO(text)))
    head_at = next((i for i, r in enumerate(rows[:15]) if r and any(c.strip().lower() in DATE_COLS for c in r)), None)
    if head_at is None:
        return None
    cols = {c.strip().lower(): i for i, c in enumerate(rows[head_at])}
    di, pi = _pick(cols, DATE_COLS), _pick(cols, DESC_COLS)
    ai, dbi, cri, mi = _pick(cols, AMOUNT_COLS), _pick(cols, DEBIT_COLS), _pick(cols, CREDIT_COLS), _pick(cols, MEMO_COLS)
    if di is None or pi is None or (ai is None and dbi is None and cri is None):
        return None
    stem = re.sub(r"[\d_\-\s.]+", " ", os.path.splitext(name)[0]).strip() or "Bank CSV"
    account = f"{stem} (CSV)"
    out: list[dict[str, Any]] = []
    seen: dict[tuple, int] = {}
    for r in rows[head_at + 1:]:
        def cell(i):
            return r[i] if i is not None and i < len(r) else ""
        posted = _csv_date(cell(di))
        if ai is not None:
            amount = _amount(cell(ai))
        else:
            dr, cr = _amount(cell(dbi)), _amount(cell(cri))
            amount = (cr or Decimal(0)) - abs(dr or Decimal(0)) if (dr is not None or cr is not None) else None
        if posted is None or amount is None:
            continue
        payee = cell(pi).strip()[:200]
        memo = cell(mi).strip()[:300]
        k = (posted, amount, payee.lower())
        seen[k] = seen.get(k, 0) + 1
        out.append({"fitid": _made_id(posted, amount, payee, seen[k]), "posted": posted, "amount": amount, "payee": payee, "memo": memo})
    return (account, out) if out else None


# ---------------------------------------------------------------- tagging and pairing
def payee_key(payee: str) -> str:
    """A payee's name without the parts that change each time (card numbers, dates, reference ids)."""
    s = re.sub(r"[#*]\S*|\b\d[\d/\-.]*\b|\bx{2,}\d*\b", " ", (payee or "").lower())
    s = re.sub(r"[^a-z&' ]+", " ", s)
    return " ".join(s.split()[:4])


def _props(conn):
    return conn.execute("SELECT id, name, address, keywords FROM properties").fetchall()


def _prop_for(text: str, props) -> int | None:
    """The property whose words (street address, keywords) are in the text, if exactly one is."""
    low = text.lower()
    hits = set()
    for p in props:
        words = [w for w in (p["keywords"] or []) if len(w) >= 4]
        street = (p["address"] or "").split(",")[0].strip()
        if len(street) >= 6:
            words.append(street)
        if any(w.lower() in low for w in words):
            hits.add(p["id"])
    return hits.pop() if len(hits) == 1 else None


def _guess_line(text, amount, prop) -> str | None:
    """The Schedule E line the payee's words point to. Money in for a property is rent."""
    line, kind = properties.sched_line({"title": text})
    if amount > 0 and kind != "income":
        return "3" if prop else None
    if amount < 0 and kind == "income":
        return None
    return line


def auto_tag(conn, ids: list[int] | None = None) -> int:
    """Tag untagged transactions from what's known: your choice for the payee, the account's
    property, a property's words in the payee or memo; the line from the payee's words."""
    rows = conn.execute("""SELECT t.id, t.account, t.payee, t.memo, t.amount, a.property_id AS acct_prop
                           FROM bank_txns t LEFT JOIN bank_accounts a ON a.account = t.account
                           WHERE t.tagged_by IS DISTINCT FROM 'you' AND t.property_id IS NULL AND t.line IS NULL"""
                        + (" AND t.id = ANY(%s)" if ids is not None else ""), ((ids,) if ids is not None else ())).fetchall()
    if not rows:
        return 0
    props, learned = _props(conn), {r["payee_key"]: r for r in conn.execute("SELECT * FROM bank_payees")}
    n = 0
    for r in rows:
        text = f"{r['payee']} {r['memo']}"
        known = learned.get(payee_key(r["payee"]))
        prop = (known or {}).get("property_id") or r["acct_prop"] or _prop_for(text, props)
        line = (known or {}).get("line") or _guess_line(text, r["amount"], prop)
        if prop or line:
            conn.execute("UPDATE bank_txns SET property_id = %s, line = %s, tagged_by = 'auto' WHERE id = %s", (prop, line, r["id"]))
            n += 1
    return n


def receipt_candidates(conn, t, limit=8) -> list[dict[str, Any]]:
    """Documents that could be this payment's receipt: the same amount, dated up to 10 days before
    or 5 after, most alike in name first. Bank statements themselves don't count."""
    if t["amount"] >= 0:
        return []
    amt = -Decimal(t["amount"])
    sc, sp = accounts.scope_sql()
    rows = conn.execute(f"""SELECT id, path, name, title, correspondent, amount, doc_date, ext, kind FROM items
                           WHERE amount IS NOT NULL AND abs(amount - %s) < 0.005
                             AND doc_date BETWEEN %s::date - 10 AND %s::date + 5
                             AND coalesce(doc_type, '') NOT IN ('statement', 'investment', 'payroll') AND coalesce(ext, '') <> ALL(%s)
                             AND NOT EXISTS (SELECT 1 FROM bank_txns o WHERE o.receipt_id = items.id AND o.id <> %s){sc}
                           LIMIT 40""", (amt, t["posted"], t["posted"], list(BANK_EXT) + [".csv"], t["id"], *sp)).fetchall()
    words = set(payee_key(t["payee"]).split())
    for r in rows:
        have = set(payee_key(f"{r['correspondent'] or ''} {r['title'] or ''} {r['name']}").split())
        r["score"] = len(words & have) * 10 - abs((r["doc_date"] - t["posted"]).days)
    rows.sort(key=lambda r: -r["score"])
    return rows[:limit]


def auto_pair(conn, ids: list[int] | None = None) -> int:
    """Pair money out with its receipt when one document clearly is it."""
    rows = conn.execute("SELECT id, posted, amount, payee FROM bank_txns WHERE amount < 0 AND receipt_id IS NULL AND NOT no_receipt"
                        + (" AND id = ANY(%s)" if ids is not None else "") + " ORDER BY posted DESC LIMIT 2000",
                        ((ids,) if ids is not None else ())).fetchall()
    n = 0
    for t in rows:
        c = receipt_candidates(conn, t, limit=2)
        if len(c) == 1 or (len(c) == 2 and c[0]["score"] >= 10 > c[1]["score"]):
            conn.execute("UPDATE bank_txns SET receipt_id = %s, receipt_by = 'auto' WHERE id = %s", (c[0]["id"], t["id"]))
            n += 1
    return n


# ---------------------------------------------------------------- reading the NAS's exports
def ingest(conn, item) -> int:
    """Read one export into transactions (new rows only; a row seen before keeps its tags)."""
    full = os.path.join(config.DATA_ROOT, item["path"])
    ext = (item["ext"] or "").lower()
    got = read_ofx(full) if ext in BANK_EXT else read_csv(full, item["name"]) if ext == ".csv" else None
    account, txns = got if got else (None, [])
    new_ids = []
    for t in txns:
        r = conn.execute("""INSERT INTO bank_txns (item_id, account, fitid, posted, amount, payee, memo)
                            VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (account, fitid) DO NOTHING RETURNING id""",
                         (item["id"], account, t["fitid"], t["posted"], t["amount"], t["payee"], t["memo"])).fetchone()
        if r:
            new_ids.append(r["id"])
    conn.execute("""INSERT INTO bank_files (item_id, hash, account, txns, read_at) VALUES (%s, %s, %s, %s, now())
                    ON CONFLICT (item_id) DO UPDATE SET hash = EXCLUDED.hash, account = EXCLUDED.account, txns = EXCLUDED.txns, read_at = now()""",
                 (item["id"], item["hash"], account, len(txns)))
    if new_ids:
        auto_tag(conn, new_ids)
        auto_pair(conn, new_ids)
    return len(new_ids)


def backfill(conn, limit=20) -> int:
    """Read bank exports OneNAS hasn't read yet (or that changed). Runs in the worker's loop."""
    rows = conn.execute("""SELECT i.id, i.path, i.name, i.ext, i.hash FROM items i LEFT JOIN bank_files b ON b.item_id = i.id
                           WHERE i.status = 'done' AND i.hash IS NOT NULL AND (lower(i.ext) = ANY(%s) OR lower(i.ext) = '.csv')
                             AND (b.item_id IS NULL OR b.hash IS DISTINCT FROM i.hash)
                           ORDER BY i.id LIMIT %s""", (list(BANK_EXT), limit)).fetchall()
    n = 0
    for it in rows:
        try:
            n += ingest(conn, it)
        except Exception as e:                       # one odd file shouldn't stop the rest
            log.info("couldn't read %s as a bank export: %s", it["path"], e)
            conn.execute("""INSERT INTO bank_files (item_id, hash, txns) VALUES (%s, %s, 0)
                            ON CONFLICT (item_id) DO UPDATE SET hash = EXCLUDED.hash, txns = 0, read_at = now()""", (it["id"], it["hash"]))
    if n:
        log.info("read %d new bank transactions", n)
    return len(rows)


# ---------------------------------------------------------------- the API
TXN_SQL = """SELECT t.id, t.account, t.posted, t.amount::float AS amount, t.payee, t.memo, t.property_id, p.name AS property,
                    t.line, t.tagged_by, t.receipt_id, t.receipt_by, coalesce(r.title, r.name) AS receipt, t.no_receipt, t.item_id AS file_id
             FROM bank_txns t LEFT JOIN properties p ON p.id = t.property_id LEFT JOIN items r ON r.id = t.receipt_id"""


def _needs_receipt(r):
    return (r["amount"] < 0 and r["property_id"] is not None and r["line"] not in SKIP_LINES and r["line"] not in NO_RECEIPT_NEEDED
            and r["receipt_id"] is None and not r["no_receipt"])


def _out(r):
    r["line_label"] = LINE_LABEL.get(r["line"]) if r["line"] else None
    r["needs_receipt"] = _needs_receipt(r)
    return r


def _filters(property_id, account, show, q, year):
    w, p = ["true"], []
    if property_id == -1:
        w.append("t.property_id IS NULL")
    elif property_id:
        w.append("t.property_id = %s"); p.append(property_id)
    if account:
        w.append("t.account = %s"); p.append(account)
    if year:
        w.append("extract(year FROM t.posted) = %s"); p.append(year)
    if q.strip():
        w.append("(t.payee ILIKE %s OR t.memo ILIKE %s)"); p += [f"%{q.strip()}%"] * 2
    if show == "untagged":
        w.append("t.property_id IS NULL AND t.line IS NULL")
    elif show == "receipt":
        w.append("""t.amount < 0 AND t.property_id IS NOT NULL AND coalesce(t.line, '') <> ALL(%s)
                    AND t.receipt_id IS NULL AND NOT t.no_receipt""")
        p.append(list(SKIP_LINES) + list(NO_RECEIPT_NEEDED))
    return " AND ".join(w), p


@router.get("/api/bank")
def list_txns(property_id: int = 0, account: str = Query("", max_length=300), show: str = "all",
              q: str = Query("", max_length=200), year: int = Query(0, ge=0, le=2200),
              limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0, le=1_000_000)):
    """Transactions, newest first. show: all, untagged (no property or line yet) or receipt
    (money out for a property with no receipt)."""
    w, p = _filters(property_id, account, show, q, year)
    with db.connect() as c:
        rows = c.execute(f"{TXN_SQL} WHERE {w} ORDER BY t.posted DESC, t.id DESC LIMIT %s OFFSET %s", (*p, limit, offset)).fetchall()
        total = c.execute(f"SELECT count(*) AS n FROM bank_txns t WHERE {w}", p).fetchone()["n"]
        counts = {}
        for k in ("all", "untagged", "receipt"):
            ww, pp = _filters(0, "", k, "", 0)
            counts[k] = c.execute(f"SELECT count(*) AS n FROM bank_txns t WHERE {ww}", pp).fetchone()["n"]
        accts = c.execute("""SELECT t.account, count(*) AS n, min(t.posted) AS first, max(t.posted) AS last, a.property_id
                             FROM bank_txns t LEFT JOIN bank_accounts a ON a.account = t.account
                             GROUP BY t.account, a.property_id ORDER BY t.account""").fetchall()
        files = c.execute("SELECT count(*) AS n FROM bank_files WHERE txns > 0").fetchone()["n"]
    return {"rows": [_out(r) for r in rows], "total": total, "counts": counts, "accounts": accts, "lines": LINES, "files": files}


def _txn(c, tid):
    r = c.execute(f"{TXN_SQL} WHERE t.id = %s", (tid,)).fetchone()
    if not r:
        raise HTTPException(404, "no such transaction")
    return r


@router.post("/api/bank/reread")
def reread(request: Request):
    """Read every bank export again (new rows only; your tags stay)."""
    with db.connect() as c:
        n = c.execute("UPDATE bank_files SET hash = NULL").rowcount
    activity.log("system", "Asked to read the bank exports again", request)
    return {"queued": n}


@router.post("/api/bank/{tid}")
def update_txn(tid: int, body: dict = Body(...)):
    """{"property_id", "line", "remember", "receipt_id", "no_receipt"}: what you set wins over what
    OneNAS guessed. remember (on by default) uses the property and line for this payee from now on,
    and for its other transactions not yet tagged."""
    also = 0
    with db.connect() as c:
        t = _txn(c, tid)
        if "property_id" in body or "line" in body:
            prop = body.get("property_id", t["property_id"])
            prop = int(prop) if prop not in (None, "", 0) else None
            if prop is not None and not c.execute("SELECT 1 FROM properties WHERE id = %s", (prop,)).fetchone():
                raise HTTPException(400, "no such property")
            line = body.get("line", t["line"]) or None
            if line is not None and line not in LINE_LABEL:
                raise HTTPException(400, "not a Schedule E line")
            c.execute("UPDATE bank_txns SET property_id = %s, line = %s, tagged_by = 'you' WHERE id = %s", (prop, line, tid))
            key = payee_key(t["payee"])
            if body.get("remember", True) and key:
                c.execute("""INSERT INTO bank_payees (payee_key, property_id, line) VALUES (%s, %s, %s)
                             ON CONFLICT (payee_key) DO UPDATE SET property_id = EXCLUDED.property_id, line = EXCLUDED.line, updated_at = now()""",
                          (key, prop, line))
                others = [r["id"] for r in c.execute("SELECT id, payee FROM bank_txns WHERE id <> %s AND tagged_by IS DISTINCT FROM 'you'", (tid,))
                          if payee_key(r["payee"]) == key]
                if others:
                    also = c.execute("UPDATE bank_txns SET property_id = %s, line = %s, tagged_by = 'auto' WHERE id = ANY(%s)",
                                     (prop, line, others)).rowcount
        if "receipt_id" in body:
            rid = body.get("receipt_id")
            if rid is not None and not accounts.seen(c, [int(rid)]):
                raise HTTPException(400, "no such file")
            c.execute("UPDATE bank_txns SET receipt_id = %s, receipt_by = 'you', no_receipt = false WHERE id = %s",
                      (int(rid) if rid is not None else None, tid))
        if "no_receipt" in body:
            c.execute("UPDATE bank_txns SET no_receipt = %s WHERE id = %s", (bool(body["no_receipt"]), tid))
        return {"txn": _out(_txn(c, tid)), "also": also}


@router.get("/api/bank/{tid}/receipts")
def receipts(tid: int):
    """Documents that could be this payment's receipt."""
    with db.connect() as c:
        t = c.execute("SELECT id, posted, amount, payee FROM bank_txns WHERE id = %s", (tid,)).fetchone()
        if not t:
            raise HTTPException(404, "no such transaction")
        rows = receipt_candidates(c, t)
    for r in rows:
        r["amount"] = float(r["amount"])
    return rows


@router.put("/api/bank/accounts")
def set_account(body: dict = Body(...)):
    """{"account", "property_id"}: every transaction in this account is for that property (or, with
    null, isn't). Tags the account's untagged transactions now."""
    account = str(body.get("account") or "")[:300]
    prop = body.get("property_id")
    with db.connect() as c:
        if not c.execute("SELECT 1 FROM bank_txns WHERE account = %s LIMIT 1", (account,)).fetchone():
            raise HTTPException(404, "no such account")
        if prop in (None, "", 0):
            c.execute("DELETE FROM bank_accounts WHERE account = %s", (account,))
            return {"also": 0}
        c.execute("INSERT INTO bank_accounts (account, property_id) VALUES (%s, %s) ON CONFLICT (account) DO UPDATE SET property_id = EXCLUDED.property_id",
                  (account, int(prop)))
        rows = c.execute("""UPDATE bank_txns SET property_id = %s, tagged_by = 'auto'
                            WHERE account = %s AND property_id IS NULL AND tagged_by IS DISTINCT FROM 'you'
                            RETURNING id, payee, memo, amount, line""", (int(prop), account)).fetchall()
        for r in rows:
            if r["line"] is None:
                c.execute("UPDATE bank_txns SET line = %s WHERE id = %s",
                          (_guess_line(f"{r['payee']} {r['memo']}", r["amount"], int(prop)), r["id"]))
    return {"also": len(rows)}


def bank_report(c, pid: int, year: int) -> dict[str, Any]:
    p = properties._get(c, pid)
    rows = c.execute(f"{TXN_SQL} WHERE t.property_id = %s AND extract(year FROM t.posted) = %s ORDER BY t.posted", (pid, year)).fetchall()
    lines: dict[str, dict[str, Any]] = {}
    untagged, missing = [], []
    for r in rows:
        _out(r)
        if r["line"] in SKIP_LINES:
            continue
        if not r["line"]:
            untagged.append(r)
            continue
        kind = KIND[r["line"]]
        L = lines.setdefault(r["line"], {"line": r["line"], "label": LINE_LABEL[r["line"]], "kind": kind, "total": 0.0, "txns": []})
        L["total"] += r["amount"] if kind == "income" else -r["amount"]
        L["txns"].append(r)
        if r["needs_receipt"]:
            missing.append(r)
    order = [k for k, _, _, _ in properties.SCHED_E]
    out = sorted(lines.values(), key=lambda L: order.index(L["line"]))
    for L in out:
        L["total"] = round(L["total"], 2)
    income = sum(L["total"] for L in out if L["kind"] == "income")
    expenses = sum(L["total"] for L in out if L["kind"] == "expense")
    return {"property": p, "year": year, "lines": out, "income": round(income, 2), "expenses": round(expenses, 2),
            "net": round(income - expenses, 2), "untagged": untagged[:200], "missing_receipts": missing[:200], "txns": len(rows)}


@router.get("/api/bank/report")
def report(property_id: int, year: int = Query(..., ge=1900, le=2200), format: str = "json"):
    """A property's year by Schedule E line, from the transactions tagged to it. format=csv gives a spreadsheet."""
    with db.connect() as c:
        rep = bank_report(c, property_id, year)
    if format != "csv":
        return rep
    p = rep["property"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"{p['name']}: income and expenses for {year}, from the bank"])
    w.writerow(["Made by OneNAS from the bank transactions tagged to this property. Check each line before using it."])
    w.writerow([])
    w.writerow(["Schedule E line", "Category", "Total"])
    for L in rep["lines"]:
        w.writerow([L["line"], L["label"], f"{L['total']:.2f}"])
    w.writerow(["", "Total income", f"{rep['income']:.2f}"])
    w.writerow(["", "Total expenses", f"{rep['expenses']:.2f}"])
    w.writerow(["", "Net", f"{rep['net']:.2f}"])
    w.writerow([])
    w.writerow(["Line", "Category", "Date", "Payee", "Memo", "Amount", "Account", "Receipt"])
    for L in rep["lines"]:
        for t in L["txns"]:
            w.writerow([L["line"], L["label"], t["posted"].isoformat(), t["payee"], t["memo"], f"{t['amount']:.2f}", t["account"],
                        t["receipt"] or ("not needed" if t["no_receipt"] else "")])
    safe = re.sub(r'[\\/:*?"<>|]+', "-", p["name"]).strip(" .") or "Property"
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{safe} {year} from the bank.csv"'})


def counts(conn) -> dict[str, int]:
    """For Home and the weekly email."""
    ww, pp = _filters(0, "", "receipt", "", 0)
    need = conn.execute(f"SELECT count(*) AS n FROM bank_txns t WHERE {ww}", pp).fetchone()["n"]
    ww, pp = _filters(0, "", "untagged", "", 0)
    untagged = conn.execute(f"SELECT count(*) AS n FROM bank_txns t WHERE {ww}", pp).fetchone()["n"]
    return {"needs_receipt": need, "untagged": untagged}

