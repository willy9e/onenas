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


# A second set, written after the rules were: how they do on documents they weren't made for
FIRST = len(D)
doc("water_nov.pdf", """
City of Gastonia
Two Rivers Utilities                                    PO Box 1748
ACCOUNT NUMBER  00318842-11      BILL DATE  11/06/26
SERVICE FROM 10/03/26 TO 11/02/26     USAGE 5 CCF
WATER          22.10
SEWER          41.75
STORMWATER      4.75
CURRENT CHARGES                68.60
PAST DUE                        0.00
TOTAL DUE  68.60     DUE DATE 11/28/26
""", doc_type=["bill"], correspondent="gastonia", amount=68.60, doc_date="2026-11-06", expires="2026-11-28", folder=["Documents/Utilities"])
doc("order.txt", """
Order confirmation
Thanks, Jordan! We've got your order #112-884201.
Placed on February 3, 2026
1 x HEPA filter for DH-50 ............ $34.99
1 x Drain hose, 6 ft ................. $11.50
Shipping ............................. $0.00
Estimated tax ........................ $3.37
Order total .......................... $49.86
Arriving Friday, February 6
Everyday Air Supply Co.
""", doc_type=["receipt"], correspondent="everyday air supply", amount=49.86, doc_date="2026-02-03", folder=["Documents/Receipts"])
doc("card stmt.pdf", """
NORTHSTAR REWARDS VISA
Jordan Whitfield   Account ending in 4417
Closing date: Apr 18, 2026
Previous balance $1,022.41   Payments -$1,022.41   Purchases $688.12   Interest $0.00
New balance $688.12     Minimum payment due $35.00     Payment due date May 13, 2026
""", doc_type=["statement", "bank", "bill"], correspondent="northstar", amount=688.12, doc_date="2026-04-18", expires="2026-05-13", folder=["Documents/Bank"])
doc("Whitfield estimate.pdf", """
Delgado Heating & Air
Estimate for: Oak Ridge Property Holdings LLC, 9 Birch Ave Unit B
March 30, 2026
Replace condenser fan motor and capacitor
Parts 318.00  Labor 240.00
Estimate total: $558.00
This estimate is valid for 30 days.
""", doc_type=["invoice", "other", "contract", "bill"], correspondent="delgado heating", amount=558.00, doc_date="2026-03-30", folder=["Rentals/9 Birch Ave", "Documents/Home/Repairs"])
doc("1098.pdf", """
Form 1098 Mortgage Interest Statement       2025
RECIPIENT'S/LENDER'S name: Harbor Home Lending, LLC
PAYER'S/BORROWER'S name: Oak Ridge Property Holdings LLC
1 Mortgage interest received from payer(s) $7,418.66
Address of property securing mortgage: 41 Maple St, Gastonia NC
""", doc_type=["tax"], correspondent="harbor home lending", folder=["Documents/Taxes/2025", "Rentals/41 Maple St"])
doc("HO3.pdf", """
Homeowners Policy Renewal
Prairie Home Assurance Co.
Policy HO-3 55-201-77      Effective 06/15/2026 to 06/15/2027
Dwelling $318,000   Deductible $1,000
Your annual premium is $1,462.00. Your mortgage company will be billed.
Mailed May 1, 2026
""", doc_type=["insurance"], correspondent="prairie home assurance", amount=1462.00, doc_date="2026-05-01", expires="2027-06-15", folder=["Documents/Insurance"])
doc("vet.pdf", """
Eastside Animal Clinic
Invoice for Biscuit (canine)     Client: Whitfield
Visit 8 Jan 2026
Exam 62.00
Rabies vaccine 3 yr 28.00
Heartworm test 45.00
Total 135.00   Paid by card 135.00   Balance 0.00
Next rabies vaccine due 8 Jan 2029
""", doc_type=["invoice", "receipt", "medical"], correspondent="eastside animal clinic", amount=135.00, doc_date="2026-01-08", folder=["Documents/Medical", "Documents/Receipts"])
doc("HOA notice.pdf", """
Willow Creek Homeowners Association
Re: 2027 annual assessment
December 1, 2026
Dear Homeowner,
The annual assessment for 2027 is $420.00 and is payable by January 31, 2027. A $25 fee applies to late payments.
The Board of Directors
""", doc_type=["letter", "bill"], correspondent="willow creek", amount=420.00, doc_date="2026-12-01", expires="2027-01-31", folder=["Documents/Home/Repairs", "Documents/Utilities", "Documents/Home/Manuals", "Documents/Home"])
doc("inspection_41maple.pdf", """
Home inspection report
Property: 41 Maple St, Gastonia NC 28052
Inspected by Keystone Home Inspections on 02/11/2026
Summary of findings: 1. Flashing at chimney is loose. 2. GFCI missing at kitchen sink. 3. Water heater is 14 years old.
Inspection fee $395.00 - paid
""", doc_type=["report"], correspondent="keystone home inspections", doc_date="2026-02-11", folder=["Rentals/41 Maple St"])
doc("tuition.pdf", """
Gaston Community College - Student Account Statement
Student: Avery Whitfield     Term: Spring 2026     Printed 01/12/2026
Tuition 3 credits   228.00
Activity fee         14.50
Total charges       242.50
Financial aid      -100.00
Amount you owe      142.50
Pay by 01/26/2026 to keep your classes
""", doc_type=["statement", "bill", "invoice"], correspondent="gaston community college", amount=142.50, doc_date="2026-01-12", expires="2026-01-26", folder=["Documents/School"])
doc("passport.jpg", """
PASSPORT  UNITED STATES OF AMERICA
Surname WHITFIELD   Given names JORDAN LEE   Nationality UNITED STATES OF AMERICA
Date of birth 14 Feb 1988   Date of issue 03 Mar 2021   Date of expiration 02 Mar 2031
""", doc_type=["id"], doc_date="2021-03-03", expires="2031-03-02", folder=["Documents/Travel"])
doc("meeting.txt", """
Notes from Tuesday
- ask Sam about the fence quote
- order new gutters before March
- Dana moves out end of August, list the unit in July
""", doc_type=["other"], amount=None, doc_date=None, correspondent=None, folder=[""])


# A third set, written last and never tuned for: the score that counts (facts.py is held to it in tests/test_builtin.py)
UNSEEN = len(D)
doc("internet.pdf", """
Foothills Fiber            Your internet bill
Hi Jordan, here's what you owe for August.
Account 99120-4                               Bill issued: Aug 3, 2026
Fiber 500 plan     $65.00
Equipment           $5.00
Taxes & fees        $4.12
This month's total                           $74.12
AutoPay is on. We'll charge your card on Aug 21, 2026.
""", doc_type=["bill"], correspondent="foothills fiber", amount=74.12, doc_date="2026-08-03", expires="2026-08-21", folder=["Documents/Utilities"])
doc("tires.pdf", """
CROSSROADS TIRE & AUTO
W. Franklin Blvd, Gastonia
Work order 55128     Date in: 10/07/2026   2022 BMW X5   Odometer 41,220
4 tires 275/40R20 @ 289.00          1156.00
Mount and balance                     96.00
Alignment                            109.95
Shop supplies                         12.00
Sales tax                             95.46
Total                              $1469.41
Paid - Debit
""", doc_type=["receipt", "invoice"], correspondent="crossroads tire", amount=1469.41, doc_date="2026-10-07", folder=["Documents/Vehicles", "Documents/Receipts"])
doc("rx.pdf", """
Main Street Pharmacy
Patient: Avery Whitfield
Rx 7741882   Amoxicillin 500 mg   Qty 20
Filled 03/19/2026    Refills: 0
Your copay: $8.40    Insurance saved you: $21.15
""", doc_type=["receipt", "medical"], correspondent="main street pharmacy", amount=8.40, doc_date="2026-03-19", folder=["Documents/Medical", "Documents/Receipts"])
doc("gutter quote.pdf", """
Date: May 20, 2026
To: Jordan Whitfield
From: ClearFlow Gutters
Seamless gutters, 160 ft, white          $1,840.00
Downspouts, 5                              $425.00
Haul away old gutters                      $150.00
                                 Total   $2,415.00
50% deposit due at signing
""", doc_type=["other", "invoice", "bill"], correspondent="clearflow gutters", amount=2415.00, doc_date="2026-05-20", folder=["Documents/Home/Repairs"])
doc("401k.pdf", """
Retirement plan quarterly statement
July 1, 2026 - September 30, 2026
Brightwater Analytics 401(k) Plan
Administered by Lakeside Retirement Services
Opening value $58,210.44    Your contributions $1,900.00   Employer match $950.00   Closing value $62,871.09
""", doc_type=["statement", "bank", "report"], correspondent="lakeside retirement", doc_date="2026-09-30", folder=["Documents/Bank", "Work/Pay stubs"])
doc("camp.pdf", """
Pinewood Day Camp
Registration received for: Avery Whitfield
Session 3: July 20-24, 2026
Camp fee 310.00, deposit received 100.00 on 2/2/2026
Remaining balance of $210.00 must be paid by June 15, 2026
""", doc_type=["receipt", "letter", "bill", "invoice"], correspondent="pinewood day camp", amount=210.00, doc_date="2026-02-02", expires="2026-06-15", folder=["Documents/School"])
doc("warranty_washer.pdf", """
Certificate of Protection
Homestead Appliance Care
Covered item: front load washer, model FL-4400   Purchase date: 11/29/2025
Plan starts 11/29/2026 and ends 11/28/2029
Price of plan $129.99
""", doc_type=["warranty", "insurance", "contract"], correspondent="homestead appliance", doc_date="2025-11-29", expires="2029-11-28", folder=["Documents/Home/Manuals", "Documents/Receipts", "Documents/Insurance"])
doc("notice.pdf", """
OAK RIDGE PROPERTY HOLDINGS LLC
Notice to: Dana Whitfield, 9 Birch Ave Unit B
June 24, 2026
Your lease ends on August 31, 2026. If you would like to renew, the new rent will be $1,325.00 per month.
Please reply by July 15, 2026.
""", doc_type=["letter", "lease", "other"], correspondent="oak ridge property", doc_date="2026-06-24", folder=["Rentals/9 Birch Ave"])
doc("parking.pdf", """
CITY OF CHARLOTTE PARKING CITATION
Citation 8830021177    Issued 09/12/2026 2:14 PM
Plate NC JRW-4417   Expired meter
Fine $25.00. If not paid by 10/12/2026 the amount due becomes $50.00.
""", doc_type=["bill", "other", "letter"], correspondent="charlotte", amount=25.00, doc_date="2026-09-12", expires="2026-10-12", folder=["Documents/Vehicles"])
doc("dentist.pdf", """
Gaston Family Dental
Statement of account
Patient      Jordan Whitfield
06/22/2026   Crown, porcelain         1,150.00
07/09/2026   Insurance payment         -690.00
07/09/2026   Plan adjustment           -205.00
Your balance:  $255.00        Please remit within 30 days of 07/15/2026
""", doc_type=["statement", "medical", "bill"], correspondent="gaston family dental", amount=255.00, folder=["Documents/Medical"])
