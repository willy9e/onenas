"""Made-up household documents with their right answers, to see how well a model (or OneNAS's own rules) reads them."""
D = []


def doc(name, text, **want):
    D.append({"path": f"Inbox/{name}", "name": name, "ext": "." + name.rsplit(".", 1)[1], "size": 48211, "meta": {}, "text_content": text.strip(), "want": want})


FOLDERS = ["Documents/Taxes/2025", "Documents/Taxes/2026", "Documents/Insurance", "Documents/Medical", "Documents/Bank", "Documents/Utilities", "Documents/Vehicles",
           "Documents/Home/Repairs", "Documents/Home/Manuals", "Documents/School", "Documents/Travel", "Documents/Receipts", "Work/Pay stubs", "Rentals/41 Maple St", "Rentals/9 Birch Ave", "Recipes"]

doc("scan0012.pdf", """
PIEDMONT POWER & LIGHT                         Account 4471-220-9
Service address: 41 Maple St, Gastonia NC 28052
Statement date  March 4, 2026        Service Jan 30 - Mar 1, 2026
Previous balance                 $131.77
Payment received Feb 18 - thank you  -$131.77
Energy charge 1,012 kWh          $118.34
Basic facilities charge           $14.00
Sales tax                          $9.26
Total amount due                 $141.60
Payment due by  March 27, 2026. A 1% late fee applies after this date.
""", doc_type=["bill", "invoice", "statement"], correspondent="piedmont power", amount=141.60, doc_date="2026-03-04", expires="2026-03-27", folder=["Documents/Utilities", "Rentals/41 Maple St"])

doc("IMG_2231.pdf", """
HARLAN HARDWARE #118
2200 Eastway Dr  Charlotte NC
06/14/2026  10:42 AM  Reg 3
2X4X8 STUD       6 @ 3.98     23.88
EXT SCREW 5LB                 28.97
WOOD FILLER                    7.49
SUBTOTAL                      60.34
TAX 7.25%                      4.37
TOTAL                         64.71
VISA ****4417                 64.71
CHANGE DUE                     0.00
RETURNS WITHIN 90 DAYS WITH RECEIPT
""", doc_type=["receipt"], correspondent="harlan hardware", amount=64.71, doc_date="2026-06-14", folder=["Documents/Receipts", "Documents/Home/Repairs"])

doc("Lease_signed.pdf", """
RESIDENTIAL LEASE AGREEMENT
This Lease is made on August 1, 2025 between Oak Ridge Property Holdings LLC ("Landlord") and Dana Whitfield ("Tenant")
for the premises at 9 Birch Ave, Unit B, Gastonia, North Carolina.
1. TERM. The term begins September 1, 2025 and ends August 31, 2026.
2. RENT. Tenant shall pay $1,275.00 per month, due on the 1st day of each month.
3. SECURITY DEPOSIT. Tenant has paid a security deposit of $1,275.00.
4. NOTICE. Either party must give 60 days written notice before the end of the term.
""", doc_type=["lease", "contract"], correspondent="oak ridge property", doc_date="2025-08-01", expires="2026-08-31", folder=["Rentals/9 Birch Ave"])

doc("statement-0226.pdf", """
CAROLINA FIRST CREDIT UNION          Member statement
Statement period 02/01/2026 through 02/28/2026
Share savings ending in 0091
Beginning balance        $4,210.55
Deposits and credits       $650.00
Withdrawals and debits     $312.18
Dividends paid               $0.94
Ending balance           $4,549.31
""", doc_type=["statement", "bank statement"], correspondent="carolina first credit union", doc_date="2026-02-28", folder=["Documents/Bank"])

doc("document(3).pdf", """
SUMMIT MUTUAL INSURANCE COMPANY
AUTO POLICY DECLARATIONS               Policy number SM-88213-04
Named insured: J. Whitfield            Issued 04/02/2026
Policy period: 05/01/2026 to 11/01/2026 at 12:01 AM
Vehicle 1: 2022 BMW X5
Bodily injury 100,000/300,000   Collision deductible $500
Total six month premium  $814.00
""", doc_type=["insurance", "policy"], correspondent="summit mutual", amount=814.00, doc_date="2026-04-02", expires="2026-11-01", folder=["Documents/Insurance", "Documents/Vehicles"])

doc("W2_2025.pdf", """
Form W-2 Wage and Tax Statement 2025        OMB No. 1545-0008
Employer: Brightwater Analytics Inc, 500 S Tryon St, Charlotte NC
Employee: Jordan Whitfield
1 Wages, tips, other compensation 91,204.18
2 Federal income tax withheld 13,381.02
3 Social security wages 95,404.18
""", doc_type=["tax", "tax form", "tax document"], correspondent="brightwater analytics", folder=["Documents/Taxes/2025"])

doc("eob.pdf", """
BLUE RIDGE HEALTH PLAN     EXPLANATION OF BENEFITS     THIS IS NOT A BILL
Date processed: 07/09/2026   Claim 26-1900442
Patient: Jordan Whitfield    Provider: Gaston Family Dental   Date of service: 06/22/2026
Amount billed $310.00   Plan discount $96.00   Plan paid $171.20   You may owe the provider $42.80
""", doc_type=["medical", "insurance", "statement"], correspondent="blue ridge health plan", doc_date="2026-07-09", folder=["Documents/Medical", "Documents/Insurance"])

doc("Invoice 1187.pdf", """
Reyes Roofing LLC                                INVOICE 1187
Bill to: Oak Ridge Property Holdings LLC
Job: 41 Maple St - replace flashing and 14 shingles
Invoice date: 9/8/2026       Terms: Net 15       Due: 9/23/2026
Labor      5 h @ $85.00      425.00
Materials                    212.40
Subtotal                     637.40
Deposit paid                -200.00
Balance due                 $437.40
""", doc_type=["invoice", "bill"], correspondent="reyes roofing", amount=437.40, doc_date="2026-09-08", expires="2026-09-23", folder=["Rentals/41 Maple St", "Documents/Home/Repairs"])

doc("paystub.pdf", """
Brightwater Analytics Inc    Earnings Statement
Pay period 10/16/2026 - 10/31/2026     Pay date 11/05/2026
Employee: Jordan Whitfield
Regular 80.00 hrs    3,800.17
Gross pay            3,800.17
Federal tax -512.80   Social security -235.61   Medicare -55.10   NC tax -151.90
Net pay              2,844.76
""", doc_type=["pay stub", "paystub", "payslip"], correspondent="brightwater analytics", amount=2844.76, doc_date="2026-11-05", folder=["Work/Pay stubs"])

doc("confirm.pdf", """
Your trip is booked.   Confirmation code  K7QX2M        Issued 12 May 2026
SKYLARK AIR
Fri 17 Jul 2026  CLT 08:15 - LIS 20:40   Flight SK 208
Sun 26 Jul 2026  LIS 11:05 - CLT 15:10   Flight SK 209
Passenger WHITFIELD/JORDAN
Fare 612.00  Taxes and fees 118.42  Total charged to card USD 730.42
""", doc_type=["travel", "ticket", "receipt"], correspondent="skylark air", amount=730.42, doc_date="2026-05-12", folder=["Documents/Travel"])

doc("notes-cornbread.txt", """
Grandma's cornbread
Ingredients: 1 cup cornmeal, 1 cup flour, 1 tbsp baking powder, 1 cup buttermilk, 2 eggs, 1/4 cup butter
Directions: Heat a skillet at 425 F. Mix the dry things, add the wet, pour into the hot buttered skillet. Bake 22 minutes.
""", doc_type=["recipe"], amount=None, doc_date=None, folder=["Recipes"])

doc("DMV.pdf", """
NORTH CAROLINA DIVISION OF MOTOR VEHICLES
VEHICLE REGISTRATION RENEWAL NOTICE
Plate JRW-4417    2022 BMW X5    Notice date 08/15/2026
Your registration expires 10/31/2026
Registration fee 38.75   Gaston County property tax 402.16   Total 440.91
A safety inspection is required within 90 days before renewal.
""", doc_type=["registration", "vehicle", "notice", "bill", "government"], correspondent="motor vehicles", amount=440.91, doc_date="2026-08-15", expires="2026-10-31", folder=["Documents/Vehicles"])

doc("manual_en.pdf", """
Dehumidifier DH-50   Owner's manual
Before first use, let the unit stand upright for 2 hours.
Emptying the bucket ... Cleaning the filter every 2 weeks ... Error codes: E1 humidity sensor, E4 bucket full
Limited warranty: one year from the date of purchase.
""", doc_type=["manual"], amount=None, doc_date=None, folder=["Documents/Home/Manuals"])

doc("letter.pdf", """
Gaston Middle School                                      October 2, 2026
Dear Parent or Guardian,
Conferences are on October 21, 2026 from 3:30 to 7:00 PM. Please return the attached form by October 14, 2026.
Sincerely, M. Okafor, Principal
""", doc_type=["letter", "school", "notice"], correspondent="gaston middle school", amount=None, doc_date="2026-10-02", folder=["Documents/School"])


def score(d, r):
    """(right, asked) for one document, and what was wrong."""
    w, bad, n = d["want"], [], 0
    for k in ("correspondent", "amount", "doc_date", "expires"):
        if k not in w:
            continue
        n += 1
        have = r.get(k)
        ok = (have is None) if w[k] is None else (w[k] in str(have or "").lower()) if k == "correspondent" else \
            abs(float(have or 0) - w[k]) < 0.01 if k == "amount" else have == w[k]
        if not ok:
            bad.append(f"{k}={have!r}")
    if "suggested_folder" in r:
        n += 1
        f = (r.get("suggested_folder") or "").strip("/")
        if not any(f == x or f.startswith(x + "/") for x in w["folder"]):
            bad.append(f"folder={f!r}")
    return n - len(bad), n, bad
