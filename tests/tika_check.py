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
