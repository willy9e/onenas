"""Shipping labels: tracking numbers, addresses, the Track link, sent or received, and the Shipping add-on. All
names, addresses and numbers here are made up or a carrier's published examples."""
import csv
import io
import json
import os

import pytest
from conftest import client, reset_db

from onenas import shipping

GOOD = {"ups": ["1Z5R89390357567127", "1Z879E930346834440", "1Z 8V9 2A7 03 6720 3024", "1ZXX3150YW44070023"],
        "usps": ["9400 1112 0108 0805 4830 16", "420787459400111206206406260787", "9405803699300124287899", "USPS 0307 1790 0005 2348 3741"],
        "fedex": ["9611020987654312345672", "1001921334250001000300779017972697", "9622001900000000000000776632517510", "FedEx 986578788855", "FedEx 5682 8361 0012 734"],
        "dhl": ["DHL waybill 3318810025", "DHL AWB 84 8713 5506", "JVGL0999999990"], "canadapost": ["Canada Post 0073938000549297"], "purolator": ["Purolator tracking 320595463938"],
        "amazon": ["TBA010000000000"], "ontrac": ["C11031500001879", "D10011354453707", "1LSCXVE005BUEFX"], "royalmail": ["RB123456785GB"], "japanpost": ["RB 1234 5678 5 JP"],
        "yodel": ["Yodel JD0002242617644732"], "yunexpress": ["YT2229521272164446"], "post": ["RB123456785CH"]}
BAD = ["1Z5R89390357567128", "1Z1111111111111111", "FedEx 996578788855", "RB123456786US", "RB123456785XX", "DHL waybill 3318810010", "9434611206206407667131",
       "Canada Post 0073938000549292", "call 555-555-0134 about account 1234567890123", "986578788855", "Total 1,234,567,890.12"]
LABEL = """JANE SAMPLE  12 LBS  1 OF 1
555-555-0134
12 MAPLE AVE  DWT: 10,8,6
SPRINGFIELD IL 62701

SHIP TO:
ACME TOOLS LLC
48 MILL ST
DAYTON OH 45402-1234

OH 454 1-01
UPS GROUND
TRACKING #: 1Z 5R8 939 03 5756 7127
BILLING: 3RD PARTY"""


@pytest.mark.parametrize("key,text", [(k, t) for k, v in GOOD.items() for t in v])
def test_each_carriers_numbers(key, text):
    got = shipping.number(text)
    assert got and got[0] == key and shipping.link(*got).startswith("https://")


@pytest.mark.parametrize("text", BAD)
def test_a_number_that_doesnt_check_out_is_nobodys(text):
    assert shipping.number(text) is None


def test_ocr_slips_are_mended_when_the_check_digit_then_fits():
    assert shipping.number("TRACKING #: IZ 5R8 939 O3 5756 7I27") == ("ups", "1Z5R89390357567127")


def test_a_label():
    s = shipping.read(LABEL, "scan.pdf")
    assert s["label"] and (s["carrier"], s["number"], s["service"], s["weight"]) == ("ups", "1Z5R89390357567127", "Ground", "12 lb")
    assert s["from"] == {"name": "Jane Sample", "street": "12 Maple Ave", "city": "Springfield", "state": "IL", "zip": "62701"}
    assert s["to"] == {"name": "Acme Tools LLC", "street": "48 Mill St", "city": "Dayton", "state": "OH", "zip": "45402-1234"}
    d = shipping.details(s)
    assert d["title"] == "UPS label to Acme Tools LLC, Dayton OH" and d["doc_type"] == "shipping label"
    assert d["tags"] == ["shipping label", "ups", "acme tools llc", "jane sample", "dayton oh"]
    assert shipping.shown(s)["url"] == "https://www.ups.com/track?tracknum=1Z5R89390357567127"


@pytest.mark.parametrize("beside", ["2LBS 1", "2 LBS 1 OF", "2LBS 1OF 1", "2 LB 3 OZ 1OF1"])
def test_the_weight_and_count_beside_a_name_arent_part_of_it(beside):
    s = shipping.read(LABEL.replace("12 LBS  1 OF 1", beside))
    assert s["from"]["name"] == "Jane Sample" and s["from"]["street"] == "12 Maple Ave" and s["weight"].startswith("2 lb")


def test_other_countries_labels():
    s = shipping.read("DHL EXPRESS WORLDWIDE\nFrom: Max Muster\nHauptstrasse 12\n10115 Berlin\nGermany\nTo: Ana Silva\nCalle Mayor 5\n28013 Madrid\nSpain\nWAYBILL 33 1881 0025\n1.5 kg  1 of 1")
    assert (s["from"]["city"], s["from"]["country"], s["to"]["name"], s["to"]["zip"]) == ("Berlin", "Germany", "Ana Silva", "28013")
    s = shipping.read("Royal Mail Tracked 24\nDeliver to:\nMr A Smith\n10 High Street\nLeeds\nLS1 4AP\nRB 1234 5678 5GB\nReturn address:\nShop Ltd\n4 Mill Lane\nYork YO1 7HH\nPostage")
    assert s["to"]["city"] == "Leeds" and s["to"]["zip"] == "LS1 4AP" and s["from"]["name"] == "Shop Ltd"


def test_what_isnt_a_label():
    s = shipping.read("Order confirmation. Dear Sam, order number 55. Your order has shipped with UPS, tracking 1Z5R89390357567127. Subtotal $40.00")
    assert s == {"carrier": "ups", "number": "1Z5R89390357567127", "label": False}                 # about a package, and still an order
    for text in ("INVOICE\nBill to: Bob\n1 Main St\nReno NV 89501\nShip to: Bob\nUPS Ground\nSubtotal 40.00\nTotal 48.00", "UPS (uninterruptible power supply) manual. Weight: 12 lbs.",
                 "Dear neighbor, the FedEx truck blocked the road again.", ""):
        assert shipping.read(text) is None, text


def test_sent_or_received():
    s = shipping.read(LABEL)
    assert shipping.direction(s, shipping.mine({"me.street": "12 Maple Avenue", "me.zip": "62701"})) == "sent"
    assert shipping.direction(s, shipping.mine({"me.addresses": ["Shop, 48 Mill Street, Dayton OH 45402"]})) == "received"
    assert shipping.direction(s, set()) == "" == shipping.direction(s, shipping.mine({"me.addresses": ["12 Maple Ave, Springfield, IL 62701", "48 Mill St, Dayton OH 45402"]}))


def test_every_link_takes_the_number_and_nothing_else():
    for key in shipping.CARRIERS:
        url = shipping.link(key, 'A"/?&#<1>')
        assert url.startswith("https://") and "%22%2F%3F%26%23%3C1%3E" in url


# ---------------------------------------------------------------- with the index
@pytest.fixture
def cl():
    reset_db()
    return client(addons=("shipping", "business"))


def put(name, text, **k):
    from onenas import db
    k = {"path": f"Ship/{name}", "name": name, "ext": os.path.splitext(name)[1], "size": 9, "status": "done", "text_content": text, "doc_date": "2026-05-01", **k}
    with db.connect() as c:
        return c.execute(f"INSERT INTO items ({', '.join(k)}) VALUES ({', '.join(['%s'] * len(k))}) RETURNING id", list(k.values())).fetchone()["id"]


def older():
    from onenas import db
    with db.connect() as c:
        while shipping.older(c):
            pass


def test_files_read_before_are_looked_at_once_and_your_edits_stay(cl):
    a, b = put("label.pdf", LABEL, title="An old title", tags=["misc"]), put("mine.pdf", LABEL.replace("5756 7127", "5756 7127 "), title="My own title", tags=["keep"], locked=True)
    c = put("letter.pdf", "Dear Sam, thank you for the shipping advice about UPS.", title="A letter")
    older()
    x = cl.get(f"/api/items/{a}").json()
    assert x["title"] == "UPS label to Acme Tools LLC, Dayton OH" and "misc" not in x["tags"] and "shipping" not in (x["meta"] or {})
    assert x["shipping"]["url"].endswith("1Z5R89390357567127") and x["shipping"]["direction"] == ""
    y = cl.get(f"/api/items/{b}").json()
    assert y["title"] == "My own title" and y["tags"] == ["keep"] and y["shipping"]["carrier_name"] == "UPS"
    z = cl.get(f"/api/items/{c}").json()
    assert z["title"] == "A letter" and z["shipping"] is None


def test_a_label_isnt_sent_to_the_ai(cl, monkeypatch):
    from onenas import db, reading

    class AI:
        def can_embed(self): return False
        def classify(self, *a): raise AssertionError("asked the AI about a label")
    item = put("new.pdf", LABEL, status="extracted")
    with db.connect() as c:
        rows = c.execute(f"SELECT {reading.COLS} FROM items WHERE id = %s", (item,)).fetchall()
        reading._batch(c, rows, [], AI())
        r = c.execute("SELECT doc_type, status, read_by, meta->'shipping'->>'number' AS n FROM items WHERE id = %s", (item,)).fetchone()
    assert r == {"doc_type": "shipping label", "status": "done", "read_by": "ai", "n": "1Z5R89390357567127"}


def test_a_sideways_label_is_turned_and_read_again(cl, monkeypatch):
    from onenas import photo_text
    monkeypatch.setattr(photo_text, "read_turned", lambda path, ext: ["junk 12", LABEL])
    item = put("2026-03-05---Acme-Tools---1Z5R89390357567127.pdf", "ae 1o |i zz qq", title="An old title")
    older()
    x = cl.get(f"/api/items/{item}").json()
    assert x["shipping"]["to"]["street"] == "48 Mill St" and x["doc_date"] == "2026-03-05" and "ACME TOOLS" in x["text_preview"]
    monkeypatch.setattr(photo_text, "read_turned", lambda path, ext: [])
    s = shipping.look({"kind": "pdf", "name": "2026-03-05---Acme-Tools---1Z5R89390357567127.pdf", "path": "x.pdf", "text_content": "zz"})
    assert s["number"] == "1Z5R89390357567127" and s["to"] == {"name": "Acme Tools"}                # its name says that much


def test_the_way_up_with_the_most_words_wins(monkeypatch):
    from PIL import Image
    from onenas import photo_text, reading
    b = io.BytesIO()
    Image.new("RGB", (40, 20)).save(b, "JPEG")
    monkeypatch.setattr(reading, "page_images", lambda *a: [b.getvalue()])
    seen = []

    def words(path, png):
        with Image.open(io.BytesIO(png)) as im:
            seen.append(im.size)
        return [("junk here", 2), ("upside", 5), ("the label", 30), ("no", 0)][len(seen) - 1]
    monkeypatch.setattr(photo_text, "_words", words)
    assert photo_text.read_turned("x", ".pdf")[0] == "the label" and seen == [(40, 20), (20, 40), (20, 40)]
    seen.clear()
    # The page as it is scores as many words, in a poor order: the reading that makes a whole label is taken
    monkeypatch.setattr(photo_text, "_words", lambda *a: [("SHIP TO: UPS 1Z5R89390357567127 LLC AVE", 40), (LABEL, 40), ("", 0), ("", 0)][seen.append(1) or len(seen) - 1])
    assert len(photo_text.read_turned("x", ".pdf")) == 2
    seen.clear()
    assert shipping.look({"kind": "pdf", "ext": ".pdf", "name": "UPS label.pdf", "path": "x", "text_content": ""})["to"]["street"] == "48 Mill St"


def test_the_shipping_page(cl):
    cl.put("/api/prefs", json={"me.addresses": ["12 Maple Ave, Springfield, IL 62701"]})
    a = put("out.pdf", LABEL + "\nPOSTAGE $9.35")
    put("order.pdf", "Your order number 55 has shipped by UPS, tracking 1Z5R89390357567127")                     # the same package
    back = LABEL.replace("JANE SAMPLE", "=EVIL()").replace("12 MAPLE AVE", "77 OAK RD").replace("62701", "62702").replace("48 MILL ST", "12 Maple Ave").replace("DAYTON OH 45402-1234", "Springfield IL 62701")
    put("in.pdf", back.replace("1Z 5R8 939 03 5756 7127", "1Z 879 E93 03 4683 4440"))
    older()
    d = cl.get("/api/shipping?year=2026").json()
    assert (len(d["packages"]), d["sent"], d["received"], d["postage"], d["has_own"]) == (2, 1, 1, 9.35, True)
    out = next(p for p in d["packages"] if p["direction"] == "sent")
    assert out["item_id"] == a and out["carrier_name"] == "UPS"
    assert {(p["name"], p["sent_to"], p["from_them"]) for p in d["book"]} == {("Acme Tools LLC", 1, 0), ("=evil()", 0, 1)}
    # typed in by hand
    ch = cl.get("/api/shipping/find?number=9400 1112 0108 0805 4830 16").json()["choices"]
    assert [x["carrier"] for x in ch] == ["usps"]
    assert "fedex" in [x["carrier"] for x in cl.get("/api/shipping/find?number=986578788855").json()["choices"]]
    assert cl.get("/api/shipping/find?number=12").json()["choices"] == []
    assert cl.post("/api/shipping", json={"number": ch[0]["number"], "carrier": "dhl"}).status_code == 400
    assert cl.post("/api/shipping", json={"number": ch[0]["number"], "carrier": "usps"}).status_code == 200
    key = ch[0]["number"]
    assert cl.put(f"/api/shipping/{key}", json={"way": "received", "delivered_on": "2026-05-03", "note": "blinds"}).status_code == 200
    from datetime import date
    p = next(x for x in cl.get(f"/api/shipping?year={date.today().year}").json()["packages"] if x["key"] == key)
    assert (p["direction"], p["delivered_on"], p["note"], p["typed"]) == ("received", "2026-05-03", "blinds", True)
    assert cl.put("/api/shipping/nope", json={"note": "x"}).status_code == 404
    rows = list(csv.reader(io.StringIO(cl.get("/api/shipping/report.csv?year=2026").text.lstrip("\ufeff"))))
    assert rows[0][0] == "Date" and "'=evil()" in {r[5] for r in rows}                                          # never a formula
    assert cl.put(f"/api/shipping/{out['key']}", json={"hidden": True}).status_code == 200
    assert not any(x["key"] == out["key"] for x in cl.get("/api/shipping?year=2026").json()["packages"])


def test_small_business_counts_them(cl):
    cl.put("/api/prefs", json={"me.addresses": ["12 Maple Ave, Springfield, IL 62701"]})
    put("out.pdf", LABEL)
    older()
    assert cl.get("/api/business?year=2026").json()["packages"] == {"sent": 1, "received": 0, "all": 1}


def test_labels_are_kept_as_plain_data():
    assert json.loads(json.dumps(shipping.read(LABEL))) == shipping.read(LABEL)
