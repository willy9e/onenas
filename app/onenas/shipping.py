"""Shipping labels and tracking numbers: which carrier, the number, who it's from and to, and the carrier's
own page to follow it on. Rules, not AI: a tracking number has a shape, and most have a check digit, so a
number that fits is that carrier's and a wrong guess is rare. Nothing is looked up anywhere: the link opens in
your browser when you click it.

What's found is kept in the item's meta["shipping"]: {carrier, number, service, label, from, to, weight,
postage, shipped}. label says the paper is the label itself; without it, the paper only mentions a package (an
order confirmation). Number formats and check digits follow the MIT-licensed tracking_number_data
(github.com/jkeen/tracking_number_data) and the UPU's S10 standard, which the world's posts share.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Any
from urllib.parse import quote

from . import accounts, config, db, expiry

log = logging.getLogger("onenas.shipping")
DOC_TYPE = "shipping label"
MANY = "https://t.17track.net/en#nums={}"          # follows any carrier: for those without a page that takes a number

# key: (name, how it's written on paper, its tracking page)
CARRIERS: dict[str, tuple[str, str, str]] = {
    "ups": ("UPS", r"\bUPS\b|united parcel", "https://www.ups.com/track?tracknum={}"),
    "fedex": ("FedEx", r"\bfed ?ex\b", "https://www.fedex.com/fedextrack/?trknbr={}"),
    "usps": ("USPS", r"\bUSPS\b|u\.?s\.? postage|united states postal|priority mail|ground advantage|certified mail", "https://tools.usps.com/go/TrackConfirmAction?tLabels={}"),
    "dhlecommerce": ("DHL eCommerce", r"dhl e-?commerce|dhl global mail", "https://webtrack.dhlecs.com/orders?trackingNumber={}"),
    "dhl": ("DHL", r"\bDHL\b", "https://www.dhl.com/us-en/home/tracking.html?tracking-id={}&submit=1"),
    "amazon": ("Amazon", r"amazon logistics|\bAMZL\b|\bTB[ACM]\d", "https://track.amazon.com/tracking/{}"),
    "ontrac": ("OnTrac", r"\bon ?trac\b|laser ?ship", "https://www.ontrac.com/tracking/?number={}"),
    "tnt": ("TNT", r"\bTNT\b", MANY),
    "olddominion": ("Old Dominion", r"old dominion|\bODFL\b", "https://www.odfl.com/us/en/tools/trace-track-ltl-freight/trace.html?proNumbers={}"),
    # Canada
    "canadapost": ("Canada Post", r"canada post|postes canada|xpresspost", "https://www.canadapost-postescanada.ca/track-reperage/en#/search?searchFor={}"),
    "purolator": ("Purolator", r"purolator", "https://www.purolator.com/en/shipping/tracker?pin={}"),
    # Europe
    "royalmail": ("Royal Mail", r"royal mail|parcelforce", "https://www.royalmail.com/track-your-item#/tracking-results/{}"),
    "evri": ("Evri", r"\bevri\b|\bhermes\b", "https://www.evri.com/track/parcel/{}"),
    "yodel": ("Yodel", r"\byodel\b", "https://www.yodel.co.uk/tracking/{}"),
    "dpd": ("DPD", r"\bDPD\b", "https://www.dpdgroup.com/nl/mydpd/my-parcels/track?lang=en&parcelNumber={}"),
    "gls": ("GLS", r"\bGLS\b", "https://gls-group.eu/EU/en/parcel-tracking?match={}"),
    "inpost": ("InPost", r"\binpost\b|paczkomat", "https://inpost.pl/en/find-parcel?number={}"),
    "deutschepost": ("Deutsche Post", r"deutsche post", "https://www.deutschepost.de/de/s/sendungsverfolgung.html?piececode={}"),
    "laposte": ("La Poste", r"la poste|colissimo", "https://www.laposte.fr/outils/suivre-vos-envois?code={}"),
    "chronopost": ("Chronopost", r"chronopost", "https://www.chronopost.fr/tracking-no-cms/suivi-page?listeNumerosLT={}"),
    "postnl": ("PostNL", r"\bpost ?nl\b", MANY),
    "bpost": ("bpost", r"\bbpost\b", "https://track.bpost.cloud/btr/web/#/search?itemCode={}&lang=en"),
    "postnord": ("PostNord", r"\bpostnord\b", "https://tracking.postnord.com/en/tracking?id={}"),
    "correos": ("Correos", r"\bcorreos\b", "https://www.correos.es/es/en/tools/tracker/items/details?tracking-number={}"),
    "anpost": ("An Post", r"\ban post\b", "https://www.anpost.com/Post-Parcels/Track/History?item={}"),
    # Asia and the Pacific
    "sf": ("SF Express", r"\bSF[ -]?express\b|顺丰|順豐", "https://www.sf-express.com/us/en/dynamic_function/waybill/#search/bill-number/{}"),
    "yamato": ("Yamato", r"yamato|kuroneko|ヤマト", MANY),
    "sagawa": ("Sagawa", r"sagawa|佐川", "https://k2k.sagawa-exp.co.jp/p/web/okurijosearch.do?okurijoNo={}"),
    "japanpost": ("Japan Post", r"japan post|ゆうパック|日本郵便", "https://trackings.post.japanpost.jp/services/srv/search/direct?reqCodeNo1={}&locale=en"),
    "koreapost": ("Korea Post", r"korea post|우체국", "https://service.epost.go.kr/trace.RetrieveEmsRigiTraceList.comm?POST_CODE={}&displayHeader=N"),
    "singpost": ("SingPost", r"\bsingpost\b|singapore post", "https://www.singpost.com/track-items?trackingid={}"),
    "auspost": ("Australia Post", r"australia post|\bauspost\b|startrack", "https://auspost.com.au/mypost/track/details/{}"),
    "nzpost": ("NZ Post", r"\bnz ?post\b|new zealand post", "https://www.nzpost.co.nz/tools/tracking?trackid={}"),
    "delhivery": ("Delhivery", r"delhivery", "https://www.delhivery.com/track-v2/package/{}"),
    "bluedart": ("Blue Dart", r"blue ?dart", "https://www.bluedart.com/trackdartresultthirdparty?trackFor=0&trackNo={}"),
    "aramex": ("Aramex", r"\baramex\b", "https://www.aramex.com/us/en/track/results?ShipmentNumber={}"),
    "jt": ("J&T Express", r"\bJ ?& ?T\b", MANY),
    "cainiao": ("Cainiao", r"cainiao|菜鸟|aliexpress standard", "https://global.cainiao.com/newDetail.htm?mailNoList={}"),
    "yunexpress": ("YunExpress", r"yun ?express", "https://www.yuntrack.com/parcelTracking?id={}"),
    "4px": ("4PX", r"\b4PX\b", "https://track.4px.com/#/result/0/{}"),
    # Any other country's post, known by the last two letters of an S10 number
    "post": ("Postal service", r"\bEMS\b", MANY),
}
WORDS = {k: re.compile(v[1], re.I) for k, v in CARRIERS.items()}
POSTS = {"US": "usps", "GB": "royalmail", "CA": "canadapost", "AU": "auspost", "NZ": "nzpost", "DE": "deutschepost", "FR": "laposte", "NL": "postnl", "BE": "bpost",
         "SE": "postnord", "DK": "postnord", "ES": "correos", "IE": "anpost", "JP": "japanpost", "KR": "koreapost", "SG": "singpost"}
COUNTRIES = {"AR": "Argentina", "AT": "Austria", "BR": "Brazil", "CH": "Switzerland", "CL": "Chile", "CN": "China", "CZ": "Czechia", "EE": "Estonia", "FI": "Finland", "GR": "Greece",
             "HK": "Hong Kong", "HU": "Hungary", "ID": "Indonesia", "IL": "Israel", "IN": "India", "IT": "Italy", "LT": "Lithuania", "LV": "Latvia", "MX": "Mexico", "MY": "Malaysia",
             "NO": "Norway", "PH": "Philippines", "PL": "Poland", "PT": "Portugal", "RO": "Romania", "RU": "Russia", "SA": "Saudi Arabia", "SI": "Slovenia", "SK": "Slovakia",
             "TH": "Thailand", "TR": "Turkey", "TW": "Taiwan", "UA": "Ukraine", "AE": "United Arab Emirates", "VN": "Vietnam", "ZA": "South Africa"}


# ---------------------------------------------------------------- check digits
def _alternate(s: str, even: int, odd: int) -> int:
    """The usual mod 10: digits times one number and the next, turn about (a letter counts as UPS has it)."""
    t = sum((int(ch) if ch.isdigit() else (ord(ch) - 3) % 10) * (odd if i % 2 else even) for i, ch in enumerate(s))
    return -t % 10


def _ups(s: str) -> bool:
    return s[-1].isdigit() and _alternate(s[2:-1], 1, 2) == int(s[-1])


def _fedex(s: str) -> bool:
    """The last 12 or 14 digits: weights 1, 3, 7 from the right."""
    return sum(int(d) * (1, 3, 7)[i % 3] for i, d in enumerate(reversed(s[:-1]))) % 11 % 10 == int(s[-1])


def _mod10(s: str) -> bool:
    return _alternate(s[:-1][::-1], 3, 1) == int(s[-1])


def _mod7(s: str) -> bool:
    return int(s[:-1]) % 7 == int(s[-1])


def _luhn(s: str) -> bool:
    return sum(sum(divmod(int(d) * (2 if i % 2 else 1), 10)) for i, d in enumerate(reversed(s))) % 10 == 0


def _s10(s: str) -> bool:
    c = 11 - sum(int(d) * w for d, w in zip(s[2:10], (8, 6, 4, 2, 3, 5, 9, 7))) % 11
    return s[11:] in {**POSTS, **COUNTRIES} and int(s[10]) == {10: 0, 11: 5}.get(c, c)


def _any(s: str) -> bool:
    return True


def _spaced(pattern: str) -> re.Pattern[str]:
    """A number's shape, where it may be printed in groups ("1Z 5R8 939 03 5756 7127")."""
    parts = re.findall(r"(\[[^\]]+\]|\\d|[A-Z0-9])(?:\{(\d+)\})?", pattern)
    return re.compile(r"(?<![A-Z0-9])" + r"[ ]?".join(r"[ ]?".join([p] * int(n or 1)) for p, n in parts) + r"(?![A-Z0-9])")


# Shapes that say whose they are by themselves: (carrier, shape, check)
SHAPES: list[tuple[str, re.Pattern[str], Callable[[str], bool]]] = [(k, _spaced(p), ok) for k, p, ok in (
    ("ups", r"1Z[A-Z0-9]{15}\d", _ups),
    ("amazon", r"TB[ACM]\d{12}", _any),
    ("s10", r"[A-Z][A-Z]\d{9}[A-Z][A-Z]", _s10),
    ("ontrac", r"C\d{14}", lambda s: _alternate("4" + s[1:-1], 1, 2) == int(s[-1])),
    ("ontrac", r"D\d{14}", lambda s: _alternate("5" + s[1:-1], 1, 2) == int(s[-1])),
    ("ontrac", r"1LS[A-Z0-9]{12}", _any),
    ("yunexpress", r"YT\d{16}", _any),
    ("sf", r"SF\d{13}", _any),
    ("sf", r"SF\d{12}", _any),
    ("cainiao", r"LP\d{14}", _any),
    ("4px", r"4PX\d{13}CN", _any),
    ("dhl", r"JVGL\d{10}", _any),
    ("jjd", r"JJD\d{18}", _any),
    ("jjd", r"JJD\d{16}", _any),
    ("jjd", r"JD\d{16}", _any),
)]
# Plain digits, which only mean something beside the carrier's name: (carrier, how many, check, also a word like "tracking" close by)
DIGITS: list[tuple[str, tuple[int, ...], Callable[[str], bool], bool]] = [
    ("fedex", (12,), _fedex, False), ("fedex", (15,), _mod10, False),
    ("usps", (20,), _mod10, False),
    ("canadapost", (16,), _mod10, False), ("purolator", (12,), _luhn, True),
    ("dhl", (10, 11), _mod7, True),
    ("yamato", (12,), _mod7, True), ("sagawa", (12,), _mod7, True), ("japanpost", (11, 12), _any, True),
    ("evri", (16,), _any, True), ("dpd", (14,), _any, True), ("gls", (11, 12, 14), _any, True), ("inpost", (24,), _any, False),
    ("sf", (12,), _any, True), ("aramex", (10, 11, 12), _any, True), ("tnt", (9,), _any, True), ("jt", (12, 13), _any, True),
    ("delhivery", (12, 13, 14), _any, True), ("bluedart", (11,), _any, True), ("olddominion", (11,), _any, True),
]
_RUN = re.compile(r"(?<![A-Z0-9$.,])\d(?:[ ]?\d){8,33}(?![A-Z0-9]|[.,]\d)")
_SAYS = re.compile(r"track|\bTRK\b|waybill|\bAWB\b|consignment|parcel (?:no|number|id)|shipment (?:no|number|id)|\bPRO\b|追跡|单号", re.I)


def _digits(s: str, text: str, at: int) -> tuple[str, str] | None:
    """(carrier, number) for a run of plain digits, or None."""
    n = len(s)
    if s.startswith("420") and n in (30, 34):         # the ZIP code it's going to comes first in a USPS bar code
        s, n = s[-22:], 22
    if n in (22, 26) and s[:2] in ("91", "92", "93", "94", "95") and _mod10(s):
        return "usps", s
    if n == 34 and (s[:2] == "96" or s[0] == "1") and _fedex(s[-14:]):
        return "fedex", s[-12:]
    if n == 22 and s[:2] == "96" and _mod10(s[-15:]):
        return "fedex", s[-15:]
    for key, sizes, ok, near in DIGITS:
        if n in sizes and WORDS[key].search(text) and ok(s) and (not near or _SAYS.search(text[max(0, at - 90):at + n + 20])):
            return key, s
    return None


def number(text: str) -> tuple[str, str] | None:
    """(carrier, tracking number) of the first tracking number in a text."""
    up = text.upper()
    for key, rx, ok in SHAPES:
        for m in rx.finditer(up):
            s = m.group(0).replace(" ", "")
            if ok(s):
                if key == "s10":
                    return POSTS.get(s[11:], "post"), s
                if key == "jjd":
                    return ("yodel" if WORDS["yodel"].search(text) else "dhl"), s
                return key, s
    # OCR takes a 1 for an I and a 0 for an O: right when the check digit then fits
    for m in re.finditer(r"(?<![A-Z0-9])[1IL|] ?Z(?: ?[A-Z0-9]){16}(?![A-Z0-9])", up):
        s = "1Z" + m.group(0).replace(" ", "")[2:]
        for t in (s, s[:8] + s[8:].translate(str.maketrans("OQILSB", "001158")), "1Z" + s[2:].translate(str.maketrans("OQIL", "0011"))):
            if _ups(t):
                return "ups", t
    for m in _RUN.finditer(up):
        whole = m.group(0)
        for s in dict.fromkeys([whole.replace(" ", ""), *(w for w in whole.split() if len(w) >= 9)]):
            if hit := _digits(s, text, m.start()):
                return hit
    return None


def carrier(text: str) -> str | None:
    """The carrier a paper names most, or None."""
    found = {k: len(rx.findall(text)) for k, rx in WORDS.items() if k != "post"}
    best = max(found, key=lambda k: found[k])
    return best if found[best] else None


def link(key: str, num: str) -> str:
    return CARRIERS.get(key, CARRIERS["post"])[2].format(quote(num, safe=""))


# ---------------------------------------------------------------- addresses
US = ("AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|PR|GU|VI|AA|AE|AP")
_CITY = r"(?P<city>[^\W\d][^\d,:|]{1,34}?)"
_ENDS = [(c, re.compile(p, re.I)) for c, p in (
    ("US", rf"^{_CITY}[,.]?\s+(?P<state>{US})[.,]?\s+(?P<zip>\d{{5}}(?:\s?-\s?\d{{4}})?)(?!\d)"),
    ("CA", rf"^{_CITY}[,.]?\s+(?P<state>AB|BC|MB|NB|NL|NS|NT|NU|ON|PE|QC|SK|YT)[.,]?\s+(?P<zip>[A-Z]\d[A-Z]\s?\d[A-Z]\d)\b"),
    ("AU", rf"^{_CITY}[,.]?\s+(?P<state>NSW|VIC|QLD|SA|WA|TAS|NT|ACT)[.,]?\s+(?P<zip>\d{{4}})(?!\d)"),
    ("GB", rf"^(?:{_CITY}[,.]?\s+)?(?P<zip>(?:GIR|[A-Z]{{1,2}}\d[A-Z\d]?)\s?\d[A-Z]{{2}})$"),
    ("", rf"^(?:[A-Z]{{1,2}}-)?(?P<zip>\d{{4}}\s?[A-Z]{{2}}|\d{{2}}-\d{{3}}|\d{{3}}\s\d{{2}}|\d{{4,5}})\s+{_CITY}$"))]
_TO = r"ship(?:ping|ped)?\s*to|deliver(?:y|ed)?\s*(?:to|address)|consignee|recipient|receiver|empf[aä]nger|destinataire|destinatario|to"
_FROM = r"ship(?:ped|ping)?\s*from|from|sender|shipper|return\s*(?:to|address)|absender|exp[eé]diteur|remitente"
_TAG = re.compile(rf"^\W*(?:(?P<to>{_TO})|(?P<from>{_FROM}))\s*(?:[:.]\s*|$)|^\W*(?:(?P<to2>ship to|deliver to)|(?P<from2>ship from))\s+", re.I)
# What a label prints around an address, on its lines or between them
_NOISE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:lbs?|kgs?|oz)\b\.?(?:\s+\d{1,2}(?:\s*of)?\s*$)?|\b\d+\s*of\s*\d+\b|\bDWT:?\s*[\d, x]+|\b(?:tel|phone|ph)\b\W*[\d() +-]{7,}|\(?\b\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b|\bSHP\s*(?:#|WT|DWT)\W*[\w ]*|\bact\s?wgt\b.*$|\bcad:.*$|\bdims:.*$", re.I)
_SKIP = re.compile(r"track|billing|postage|priority mail|ground advantage|ups ground|\bref\b|reference|invoice|\bservice\b|^https?:|@|barcode|\bdate\b|\bweight\b|pirate ?ship|\bzone\b|signature|^\W*$|^[\W\d]+$|^\w$", re.I)
_STREET = re.compile(r"^\d+[A-Z]?[\s,-]|^p\.?\s*o\.?\s*box|^(?:unit|apt|suite|ste|flat|floor)\b|\s\d+\s?[a-z]?$|\b(?:street|st|road|rd|avenue|ave|blvd|drive|dr|lane|ln|way|court|ct|hwy|highway|pkwy|straße|strasse|rue)\b\.?(?:\s+(?:n|s|e|w|ne|nw|se|sw|\W*\w+))?$", re.I)
_COUNTRY = re.compile(r"^(?:usa|u\.s\.a\.|united states.*|canada|united kingdom|great britain|uk|australia|" + "|".join(v.lower() for v in COUNTRIES.values())
                      + r"|germany|deutschland|france|netherlands|belgium|spain|sweden|denmark|ireland|japan|south korea|singapore|new zealand)$", re.I)


def nice(s: str) -> str:
    """A label's CAPITALS as one would write them: "KLM TOOLS LLC" is KLM Tools LLC."""
    s = re.sub(r"\s+", " ", s).strip(" ,.;:-|_")
    if not s.isupper():
        return s
    keep = {"LLC", "INC", "USA", "UPS", "PO", "NE", "NW", "SE", "SW", "II", "III"}
    return " ".join(w if w.strip(".,") in keep or (len(w) <= 4 and not re.search(r"[AEIOUY]", w) and w not in ("ST", "RD", "DR", "LN", "CT", "MR", "MRS", "MS", "PKWY", "BLVD"))
                    or re.search(r"\d", w) else "-".join(p.capitalize() for p in w.split("-")) for w in s.split())


def addresses(text: str) -> list[dict[str, Any]]:
    """Every postal address in a text, in order: {tag: "to" | "from" | "", name, company, street, city, state, zip, country}."""
    lines = [re.sub(r"[ \t]+", " ", _NOISE.sub(" ", ln)).strip(" |") for ln in text.splitlines()]
    for i, ln in enumerate(lines):                     # UPS prints SHIP above TO:, in front of two lines of the address
        if re.match(r"SHIP\b(?!\s*(?:TO|FROM|DATE|PING))", ln, re.I) and (j := next((j for j in range(i + 1, min(i + 4, len(lines))) if lines[j]), 0)) and re.match(r"TO:", lines[j], re.I):
            lines[i], lines[j] = "SHIP TO: " + ln[4:].strip(), re.sub(r"^TO:\s*", "", lines[j], flags=re.I)
    out: list[dict[str, Any]] = []
    start = 0
    for i, ln in enumerate(lines):
        m, country = None, ""
        said = bool(_TAG.match(ln))
        body = _TAG.sub("", ln, count=1) if said else ln
        for c, rx in _ENDS:
            if (m := rx.match(body)):
                country = c
                break
        if not m:
            continue
        after = next((x for x in lines[i + 1:i + 3] if x), "")
        abroad = after if _COUNTRY.match(after) else ""
        got: list[str] = []
        tag = ""
        for j in range(i - 1, start - 1, -1):
            x = lines[j]
            t = _TAG.match(x)
            if t:
                tag = "to" if t.group("to") or t.group("to2") else "from"
                x = x[t.end():].strip()
            if x and not _SKIP.search(x) and not _COUNTRY.match(x) and not _RUN.search(x.upper()):
                got.insert(0, x)
            if t or len(got) >= 5:
                break
        streets = [x for x in got if _STREET.search(x)]
        if country in ("", "GB") and not (abroad or tag) or not streets and not tag:
            continue                                   # digits and a word: not an address without more to say so
        start = i + 1
        who = [x for x in got if x not in streets]
        city = m.group("city") or ""
        if not city and who and country == "GB" and got[-1] not in streets:
            city = who.pop()
        out.append({"tag": tag, "name": nice(who[0])[:80] if who else "", "company": nice(who[1])[:80] if len(who) > 1 else "", "street": nice(", ".join(streets))[:120],
                    "city": nice(city)[:40], "state": (m.groupdict().get("state") or "").upper(), "zip": re.sub(r"\s?-\s?", "-", m.group("zip")).upper(),
                    "country": nice(abroad) or {"CA": "Canada", "AU": "Australia", "GB": "United Kingdom"}.get(country, "")})
    return out


def _from_to(text: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    found = addresses(text)
    to = next((a for a in found if a["tag"] == "to"), None)
    sender = next((a for a in found if a["tag"] == "from"), None)
    rest = [a for a in found if not a["tag"]]
    if not sender and rest and (to or len(rest) > 1):
        sender = rest.pop(0)                           # a label has the sender at the top
    if not to and rest:
        to = rest[0]
    return tuple({k: v for k, v in a.items() if k != "tag" and v} if a else None for a in (sender, to))  # type: ignore[return-value]


# ---------------------------------------------------------------- a whole paper
SERVICES = [(re.compile(p, re.I), n) for p, n in (
    (r"ups next day air early", "Next Day Air Early"), (r"(?:ups )?next day air saver", "Next Day Air Saver"), (r"(?:ups )?next day air", "Next Day Air"), (r"(?:ups )?(?:2nd|second) day air", "2nd Day Air"),
    (r"(?:ups )?3 day select", "3 Day Select"), (r"ups sure ?post|ground saver", "Ground Saver"), (r"ups (?:worldwide )?express", "Express"), (r"ups standard", "Standard"), (r"ups ground", "Ground"),
    (r"fedex (?:home delivery)|home delivery", "Home Delivery"), (r"fedex ground economy|smartpost", "Ground Economy"), (r"(?:first|priority) overnight", "Overnight"), (r"standard overnight", "Standard Overnight"),
    (r"fedex 2 ?day|\b2 ?day\b", "2Day"), (r"express saver", "Express Saver"), (r"fedex ground", "Ground"), (r"international (?:priority|economy)", "International"),
    (r"priority mail express", "Priority Mail Express"), (r"priority mail", "Priority Mail"), (r"ground advantage", "Ground Advantage"), (r"media mail", "Media Mail"), (r"certified mail", "Certified Mail"),
    (r"first[- ]class", "First-Class"), (r"express worldwide", "Express Worldwide"), (r"tracked 24", "Tracked 24"), (r"tracked 48", "Tracked 48"), (r"special delivery", "Special Delivery"), (r"expedited parcel", "Expedited Parcel"))]
UPS_SERVICE = {"01": "Next Day Air", "02": "2nd Day Air", "03": "Ground", "12": "3 Day Select", "13": "Next Day Air Saver", "15": "Next Day Air Early", "YW": "Ground Saver"}
CUES = [re.compile(p, re.I | re.M) for p in (
    r"\bship\s*to\b|^\W*to:|deliver to|consignee", r"tracking\s*(?:#|no|number|id)|\btrk\b|usps tracking|waybill|\bawb\b", r"\b\d+(?:\.\d+)?\s*(?:lbs?|kgs?|oz)\b|\bweight\b", r"\b\d+\s*of\s*\d+\b",
    r"\bpostage\b|\bbilling:|bill sender|bill (?:third|3rd)", r"pirate ?ship|stamps\.com|shipstation|shippo|easypost|sendle|return label|shipping label|\breturn service requested\b", r"\bship(?:ping)? date\b|\bact ?wgt\b|\bdims\b")]
_BILL = re.compile(r"\binvoice\b|\bsub ?total\b|order (?:number|confirm|summary|total|#)|\breceipt\b|amount due|total due|\bqty\b|\bdear\b", re.I)
_NAMED = re.compile(r"^(\d{4}-\d{2}-\d{2})---(.+?)---", re.I)           # how Pirate Ship names a label: the date, to whom, the number
SHORT = 2500           # letters: a label has few words


def read(text: str, name: str = "") -> dict[str, Any] | None:
    """The package a paper is about, or None. name: the file's, which often has the number in it."""
    stem = re.sub(r"[_.-]+", " ", os.path.splitext(name)[0])
    named = number(stem)
    hit = number(text[:20000]) or named
    who = hit[0] if hit else carrier(text[:SHORT])
    if not who:
        return None
    cues = sum(1 for rx in CUES if rx.search(text)) + (1 if re.search(r"\blabel\b", stem, re.I) else 0)
    few, bill = len(text) < SHORT, bool(_BILL.search(text))
    label = few and (cues >= 2 if hit else cues >= 3) and (not bill or cues >= 4) or bool(named) and len(text) < 1500 and not bill
    if not label and not hit:
        return None
    if not label:                                      # a letter with a long number in it isn't about a package
        if not _SAYS.search(text) and not re.search(r"\bship(?:ped|ping|ment)\b|\bdeliver", text, re.I):
            return None
        return {"carrier": who, "number": hit[1] if hit else "", "label": False}
    sender, to = _from_to(text)
    out: dict[str, Any] = {"carrier": who, "number": hit[1] if hit else "", "label": True, "from": sender, "to": to}
    if m := _NAMED.match(name):
        out["shipped"] = m.group(1)
        if not to:
            out["to"] = {"name": m.group(2).replace("-", " ").strip()[:80]}
    out["service"] = (UPS_SERVICE.get(out["number"][8:10]) if who == "ups" and out["number"] else None) or next((n for rx, n in SERVICES if rx.search(text)), None)
    if m := re.search(r"\b(\d+(?:\.\d+)?)\s*(lbs?|kgs?|oz)\b(?:\s+(\d+(?:\.\d+)?)\s*(oz)\b)?", text, re.I):
        out["weight"] = " ".join(x for x in (m.group(1), m.group(2).lower().rstrip("s"), m.group(3), (m.group(4) or "").lower()) if x)
    if m := re.search(r"postage(?: paid| and fees paid)?\D{0,24}\$\s*(\d{1,4}\.\d{2})\b", text, re.I):
        out["postage"] = float(m.group(1))
    if not out.get("shipped") and (d := _shipped(text)):
        out["shipped"] = d.isoformat()
    return {k: v for k, v in out.items() if v not in (None, "")}


def _shipped(text: str) -> date | None:
    m = re.search(r"(?:ship(?:ping|ped)?|mail(?:ed|ing)?|label)\s*date\W{0,3}(\d{1,2}\s?[a-z]{3}\s?\d{2,4}|" + expiry.DATE.strip() + ")", text, re.I)
    if not m:
        return None
    s = re.sub(r"\s", "", m.group(1))
    for f in ("%d%b%y", "%d%b%Y"):                     # 24SEP26, as FedEx has it
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return expiry.parse_date(m.group(1))


def place(a: dict[str, Any] | None) -> str:
    return " ".join(x for x in ((a or {}).get("city"), (a or {}).get("state") or (a or {}).get("country")) if x)


def details(ship: dict[str, Any]) -> dict[str, Any]:
    """What a label's file is called and tagged, in the shape reading.py saves."""
    what = CARRIERS[ship["carrier"]][0]
    sender, to = ship.get("from") or {}, ship.get("to") or {}
    to_name, from_name = (a.get("name") or a.get("company") or "" for a in (to, sender))
    title = f"{what} label" + (f" to {to_name or place(to)}" if to_name or place(to) else "") + (f", {place(to)}" if to_name and place(to) else "")
    says = [f"{what}{' ' + ship['service'] if ship.get('service') else ''} shipping label" + (f", tracking number {ship['number']}" if ship.get("number") else "")]
    for word, a, n in (("From", sender, from_name), ("To", to, to_name)):
        if n or a.get("street"):
            says.append(f"{word} " + ", ".join(x for x in (n, a.get("street"), place(a), a.get("zip")) if x))
    if ship.get("weight"):
        says.append(ship["weight"][:1].upper() + ship["weight"][1:])
    return {"title": title[:160], "summary": ". ".join(says) + ".", "doc_type": DOC_TYPE, "correspondent": from_name or None, "amount": ship.get("postage"),
            "doc_date": ship.get("shipped"), "expires": None, "category": None,
            "tags": [t for t in dict.fromkeys(x.lower()[:40] for x in (DOC_TYPE, what, to_name, from_name, place(to))) if t],
            "suggested_folder": "", "suggested_name": "", "confidence": 0.0, "reason": ""}


def shown(ship: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a page shows: with the carrier's name and its tracking page."""
    if not isinstance(ship, dict) or ship.get("carrier") not in CARRIERS:
        return None
    name, _, page = CARRIERS[ship["carrier"]]
    num = ship.get("number") or ""
    if ship["carrier"] == "post" and num:
        name = f"{COUNTRIES.get(num[11:], '')} post".strip().capitalize() if num[11:] in COUNTRIES else name
    return {**ship, "number": num, "carrier_name": name, "url": link(ship["carrier"], num) if num else None, "direct": page != MANY}


# ---------------------------------------------------------------- sent or received
def _key(street: str, code: str) -> tuple[str, str] | None:
    n = re.search(r"\d+", street or "")
    z = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    return (n.group(0), z[:5] if z.isdigit() else z) if n and z else None


def mine(p: dict[str, Any]) -> set[tuple[str, str]]:
    """An account's own addresses (its details, and more in me.addresses), as house number and postal code."""
    keys = {_key(p.get("me.street") or "", p.get("me.zip") or "")}
    for a in p.get("me.addresses") or []:
        codes = re.findall(r"\b(?:\d{5}(?:-\d{4})?|[A-Z]\d[A-Z] ?\d[A-Z]\d|[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}|\d{4})\b", str(a).upper())
        keys.add(_key(str(a), codes[-1]) if codes else None)
    return {k for k in keys if k}


def direction(ship: dict[str, Any], own: set[tuple[str, str]]) -> str:
    """"sent", "received", or "" when neither address (or both) is yours."""
    a, b = ((x.get("street", ""), x.get("zip", "")) for x in (ship.get("from") or {}, ship.get("to") or {}))
    sent, got = _key(*a) in own, _key(*b) in own
    return "" if sent == got else "sent" if sent else "received"


# ---------------------------------------------------------------- the index
def look(item: dict[str, Any]) -> dict[str, Any] | None:
    """The package a file is about. A label scanned or saved sideways is turned and read again (that takes some
    seconds, so only a file that shows signs of being a label)."""
    text, name = item.get("text_content") or "", item.get("name") or ""
    if item.get("kind") not in ("pdf", "image", "document", "email"):
        return None
    ship = read(text, name)
    if item["kind"] not in ("pdf", "image") or item.get("pdf_lock") or len(text) > 1500 or (ship and (not ship["label"] or (ship.get("to") or {}).get("street"))):
        return ship
    if not ship and not carrier(text) and not re.search(r"\b(?:shipping|label|postage|waybill)\b", re.sub(r"[_.-]+", " ", name), re.I):
        return None
    from . import photo_text
    best, words = ship, ""
    for turned in photo_text.read_turned(os.path.join(config.DATA_ROOT, item["path"]), item.get("ext") or ""):
        better = read(turned, name)
        if better and better["label"] and (not best or _worth(better) > _worth(best)):
            best, words = better, turned
    if words:
        item["text_content"] = words                   # the words the right way up, for search too
    return best


def _worth(ship: dict[str, Any]) -> tuple[int, int]:
    """How much a reading of a label says: whole addresses first."""
    return sum(1 for side in ("to", "from") for k in ("street", "zip") if (ship.get(side) or {}).get(k)), len(ship)


def is_label(item: dict[str, Any]) -> bool:
    return bool((s := read(item.get("text_content") or "", item.get("name") or "")) and s["label"])


def save(conn, item_id: int, ship: dict[str, Any] | None) -> None:
    if ship:
        conn.execute("UPDATE items SET meta = coalesce(meta, '{}'::jsonb) || jsonb_build_object('shipping', %s::jsonb) WHERE id = %s", (json.dumps(ship), item_id))
    else:
        conn.execute("UPDATE items SET meta = meta - 'shipping' WHERE id = %s AND meta ? 'shipping'", (item_id,))


def apply(conn, item: dict[str, Any]) -> bool:
    """Look at a file that was read before, and save what's found. One you edited keeps its details."""
    before = item.get("text_content")
    ship = look(item)
    save(conn, item["id"], ship)
    if ship and ship["label"]:
        d = details(ship)
        conn.execute("""UPDATE items SET title = %s, summary = %s, doc_type = %s, correspondent = %s, amount = %s, doc_date = coalesce(%s::date, doc_date), expires = NULL,
                               tags = %s, updated_at = now() WHERE id = %s AND NOT locked""",
                     (d["title"], d["summary"], d["doc_type"], d["correspondent"], d["amount"], d["doc_date"], d["tags"], item["id"]))
        if item.get("text_content") != before:
            conn.execute("UPDATE items SET text_content = %s WHERE id = %s", (item["text_content"], item["id"]))
    return bool(ship)


SIGNS = r"\m1Z ?[0-9A-Z]{3}|tracking|waybill|ship ?to|postage|\m(ups|usps|fedex|dhl|dpd|gls|evri|aramex|purolator|ontrac|yodel|inpost|tnt)\M|canada post|royal mail|\m[A-Z]{2}[0-9]{9}[A-Z]{2}\M"
STEP = 400


def older(conn) -> int:
    """Files read before OneNAS knew shipping labels, a few hundred at a time, once. Returns how many it looked at."""
    done = int(db.get_state(conn, "shipping_upto") or 0)
    ids = conn.execute("SELECT id FROM items WHERE id > %s ORDER BY id LIMIT %s", (done, STEP)).fetchall()
    if not ids:
        return 0
    last = ids[-1]["id"]
    for r in conn.execute("""SELECT id, path, name, ext, kind, pdf_lock, text_content FROM items WHERE id > %s AND id <= %s AND status = 'done' AND kind IN ('pdf', 'image', 'document', 'email')
                             AND NOT coalesce(meta, '{}'::jsonb) ? 'shipping' AND path NOT LIKE '\\_to\\_delete/%%' AND path NOT LIKE '\\_originals/%%'
                             AND (left(text_content, 20000) ~* %s OR replace(replace(name, '_', ' '), '-', ' ') ~* %s)""", (done, last, SIGNS, SIGNS)).fetchall():
        try:
            apply(conn, dict(r))
        except Exception as e:                         # one odd file never holds up the rest
            log.info("couldn't look for a label in %s: %s", r["path"], e)
    db.set_state(conn, "shipping_upto", str(last))
    return len(ids)


# ---------------------------------------------------------------- for the add-ons (Shipping, Small business)
def packages(conn, own: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """The packages found in the files this account may see: one for each tracking number, its label before a paper
    that only mentions it."""
    sc, sp = accounts.scope_sql()
    rows = conn.execute(f"""SELECT id, name, title, coalesce(doc_date, mtime::date, current_date) AS date, meta->'shipping' AS ship FROM items
                            WHERE meta ? 'shipping' AND path NOT LIKE '\\_to\\_delete/%%' AND path NOT LIKE '\\_originals/%%'{sc}
                            ORDER BY coalesce((meta->'shipping'->>'label')::boolean, false) DESC, id""", sp).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        s = shown(r["ship"])
        if not s:
            continue
        key = s["number"] or f"file:{r['id']}"
        if key not in out:
            out[key] = {**s, "key": key, "item_id": r["id"], "title": r["title"] or r["name"], "date": as_day(s.get("shipped")) or r["date"], "direction": direction(s, own)}
    return list(out.values())


def as_day(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)) if v else None
    except ValueError:
        return None


def place_key(a: dict[str, Any]) -> tuple[str, str] | None:
    return _key(a.get("street") or "", a.get("zip") or "")


def line(a: dict[str, Any], name: bool = True) -> str:
    """An address on one line."""
    end = " ".join(x for x in (a.get("state"), a.get("zip")) if x)
    return ", ".join(x for x in ((a.get("name") if name else ""), a.get("street"), a.get("city"), end, a.get("country")) if x)


def whose(num: str) -> list[dict[str, Any]]:
    """The carriers a tracking number typed by hand could belong to."""
    s = re.sub(r"[^A-Z0-9]", "", num.upper())
    if hit := number(s):
        found = [hit]
    else:
        found = [h for k, v in CARRIERS.items() if k != "post" and (h := number(f"{v[0]} tracking {s}")) and h[0] == k] if s.isdigit() else []
    return [x for k, n in found if (x := shown({"carrier": k, "number": n}))]
