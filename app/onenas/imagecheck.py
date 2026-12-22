"""Tries the programs inside the image OneNAS runs in: python -m onenas.imagecheck

The updater runs it in a freshly built image before switching to it (updater/updater.sh), so a
broken ffmpeg or LibreOffice from a system refresh never reaches the running OneNAS. It needs no
database and changes nothing outside a temporary folder.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

RUN = {"PDF tools (poppler)": ["pdftoppm", "-v"], "OCR (tesseract)": ["tesseract", "--version"], "Ghostscript": ["gs", "--version"],
       "pngquant": ["pngquant", "--version"], "SVG (librsvg)": ["rsvg-convert", "--version"], "rclone": ["rclone", "version"], "OCRmyPDF": ["ocrmypdf", "--version"]}


def main() -> int:
    bad = []

    def step(name, fn):
        try:
            fn()
            print("ok  ", name)
        except Exception as e:
            bad.append(name)
            print("FAIL", name, f"{type(e).__name__}: {e}", getattr(e, "stderr", b"") or "")

    def run(cmd, **kw):
        subprocess.run(cmd, check=True, capture_output=True, timeout=240, **kw)

    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "HOME": d}

        def video():
            run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", f"{d}/v.mp4"])
            run(["ffprobe", "-v", "error", f"{d}/v.mp4"])

        def office():
            with open(f"{d}/a.txt", "w") as f:
                f.write("OneNAS image check 4711")
            run(["soffice", f"-env:UserInstallation=file://{d}/lo", "--headless", "--convert-to", "pdf", "--outdir", d, f"{d}/a.txt"], env=env)
            text = subprocess.run(["pdftotext", f"{d}/a.pdf", "-"], check=True, capture_output=True, text=True, timeout=60).stdout
            if "4711" not in text:
                raise RuntimeError("the PDF it made has no text")

        def app():
            import onenas.api  # noqa: F401  (every module, and the packages they need)

        def pictures():
            from PIL import Image

            from onenas import faces, thumbs
            Image.new("RGB", (900, 600), "teal").save(f"{d}/p.jpg")
            with Image.open(f"{d}/p.jpg") as im:
                thumbs._save(im, f"{d}/t.jpg", 320)
            if not faces.available():
                raise RuntimeError("the face models are missing")

        step("OneNAS itself", app)
        step("Pictures", pictures)
        step("Video (ffmpeg)", video)
        step("Word, Excel, PowerPoint (LibreOffice)", office)
        for name, cmd in RUN.items():
            step(name, lambda cmd=cmd: run(cmd))
    print("all good" if not bad else "failed: " + ", ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
