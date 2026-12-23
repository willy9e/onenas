"""In CI, inside the built image: OneNAS's own way of asking Tika, against the real Tika server."""
import io
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, "/app")
from onenas import extract  # noqa: E402

d = tempfile.mkdtemp()
open(f"{d}/note.txt", "w").write("Gutter cleaning invoice, 4711 Maple Street")
subprocess.run(["soffice", "--headless", "--convert-to", "docx:MS Word 2007 XML", "--outdir", d, f"{d}/note.txt"], check=True, capture_output=True, timeout=120)
subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", d, f"{d}/note.txt"], check=True, capture_output=True, timeout=120)
im = Image.new("RGB", (1400, 500), "white")
ImageDraw.Draw(im).text((60, 180), "Gutter cleaning 4711 Maple", fill="black", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 80))
b = io.BytesIO()
im.save(b, "PDF", resolution=150)                  # a scan: a page that's only a picture, so it needs OCR
open(f"{d}/scan.pdf", "wb").write(b.getvalue())
for f in ("note.docx", "note.pdf", "scan.pdf"):
    text, meta, mime = extract.tika(f"{d}/{f}")
    print(f, mime, repr(text.strip()[:70]))
    assert "4711 Maple" in " ".join(text.split()), f
# Without OCR (mail archives, zips, pictures when OCR is off) the settings travel with the file
assert "4711 Maple" in " ".join(extract.tika(f"{d}/note.pdf", ocr=False)[0].split())
assert "4711" not in (extract.tika(f"{d}/scan.pdf", ocr=False)[0] or "")
# A mail archive far over the 50 MB such a file could be by default, and with more text than it takes
with open(f"{d}/big.mbox", "w") as f:
    for i in range(3000):
        f.write(f"From x@y Mon Mar  2 10:00:00 2026\nFrom: p{i}@example.com\nSubject: Note {i}\nDate: Mon, 02 Mar 2026 10:00:00 -0500\n\nMessage number {i}\n" + "about the lease and the roof\n" * 1000 + "\n")
row = {"path": f"{d}/big.mbox", "ext": ".mbox", "size": extract.os.path.getsize(f"{d}/big.mbox")}
out = extract._work(row)
print("big.mbox", row["size"] // 1_000_000, "MB", out["meta"], len(out["text"]))
assert row["size"] > 80_000_000 and out["meta"]["Messages"] == 3000 and "Message number 1" in out["text"]
