"""In CI, inside the built image: a shipping label scanned sideways is turned and read by the real OCR."""
import os
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, "/app")
from onenas import config, intake, photo_text, shipping  # noqa: E402

config.DATA_ROOT = d = tempfile.mkdtemp()
LINES = ["JANE SAMPLE   2 LBS   1 OF 1", "12 MAPLE AVE", "SPRINGFIELD IL 62701", "", "SHIP TO:", "ACME TOOLS LLC", "48 MILL ST", "DAYTON OH 45402-1234", "", "UPS GROUND",
         "TRACKING #: 1Z 5R8 939 03 5756 7127", "BILLING: 3RD PARTY"]
label = Image.new("RGB", (1100, 900), "white")
for i, t in enumerate(LINES):
    ImageDraw.Draw(label).text((40, 30 + i * 70), t, fill="black", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 44))
bad = []
for turn in (0, 90, 180, 270):
    page = Image.new("RGB", (1700, 2200), "white")                  # a letter page at 200 dpi, as a shipping site prints it
    side = label.rotate(turn, expand=True)
    page.paste(side, (250, 900))
    name = f"UPS label {turn}.pdf"
    page.save(os.path.join(d, name), "PDF", resolution=200)
    s = shipping.look({"kind": "pdf", "ext": ".pdf", "name": name, "path": name, "text_content": "\n".join(LINES) if turn == 0 else "ae zz 1o"})
    print(turn, s)
    s = s or {}
    if not (s.get("label") and s["number"] == "1Z5R89390357567127" and (s.get("to") or {}).get("zip") == "45402-1234" and s["from"]["street"].startswith("12 Maple")):
        bad.append(f"label turned {turn}")
        for t in photo_text.read_turned(os.path.join(d, name), ".pdf"):
            print("   read:", repr(t))
# A sideways scan becomes a searchable PDF with its words in it (OCRmyPDF turns the page)
full = Image.new("RGB", (1700, 2200), "white")
for i in range(28):
    ImageDraw.Draw(full).text((120, 100 + i * 70), "The gutters on Maple Avenue were cleaned on Monday", fill="black", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 40))
full.rotate(90, expand=True).save(f"{d}/side.pdf", "PDF", resolution=200)
intake._ocrmypdf(f"{d}/side.pdf", f"{d}/out.pdf")
words = os.popen(f"pdftotext {d}/out.pdf -").read()
print(repr(words[:80]))
if "gutters on Maple Avenue" not in words:
    bad.append("sideways scan")
# A phone's photo, stored sideways with a note to turn it
ex = Image.Exif()
ex[0x0112] = 6
label.rotate(90, expand=True).save(f"{d}/phone.jpg", exif=ex, quality=92)
text = photo_text.read(f"{d}/phone.jpg")
print(repr(text[:80]))
if "DAYTON" not in text:
    bad.append("phone photo")
assert not bad, bad
