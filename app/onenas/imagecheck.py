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

        def private(control=False):
            """Files made to pull someone's private picture, words or video into their own preview."""
            from PIL import Image

            from onenas import formats, thumbs
            p, s = f"{d}/top/Users/Ann", f"{d}/top/Shared"
            os.makedirs(p, exist_ok=True)
            os.makedirs(s, exist_ok=True)
            Image.new("RGB", (320, 240), (255, 0, 0)).save(f"{p}/red.png")
            run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=320x240:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "5",
                 "-movflags", "+frag_keyframe+empty_moov+default_base_moof", f"{p}/red.mp4"])
            ns = " ".join(f'xmlns:{k}="urn:oasis:names:tc:opendocument:xmlns:{v}:1.0"' for k, v in (
                ("office", "office"), ("text", "text"), ("table", "table"), ("draw", "drawing"), ("svg", "svg-compatible"))) + ' xmlns:xlink="http://www.w3.org/1999/xlink"'

            def doc(path, kind, body):
                with open(path, "w") as f:
                    f.write(f'<?xml version="1.0"?><office:document {ns} office:version="1.2" office:mimetype="application/vnd.oasis.opendocument.{kind}">'
                            f'<office:body><office:{kind}>{body}</office:{kind}></office:body></office:document>')
            doc(f"{p}/words.fodt", "text", "<text:p>secret4712</text:p>")
            doc(f"{p}/sheet.fods", "spreadsheet", '<table:table table:name="A"><table:table-row><table:table-cell office:value-type="string"><text:p>secret4712</text:p>'
                "</table:table-cell></table:table-row></table:table>")
            doc(f"{s}/picture.fodt", "text", '<text:p>shown<draw:frame svg:width="8cm" svg:height="6cm" text:anchor-type="as-char">'
                f'<draw:image xlink:href="file://{p}/red.png" xlink:type="simple"/></draw:frame></text:p>')
            doc(f"{s}/words.fodt", "text", f'<text:p>shown</text:p><text:section text:name="S"><text:section-source xlink:href="file://{p}/words.fodt" xlink:type="simple"/></text:section>')
            doc(f"{s}/sheet.fods", "spreadsheet", '<table:table table:name="B"><table:table-row><table:table-cell office:value-type="string"><text:p>shown</text:p></table:table-cell>'
                f"""<table:table-cell table:formula="of:=['file://{p}/sheet.fods'#$A.A1]"/></table:table-row></table:table>""")
            with open(f"{d}/top/picture.svg", "w") as f:
                f.write('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="320" height="240">'
                        '<image width="320" height="240" xlink:href="Users/Ann/red.png"/></svg>')
            with open(f"{s}/video.mp4", "w") as f:
                f.write('<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT2S" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011">'
                        '<Period><AdaptationSet mimeType="video/mp4"><Representation id="1" bandwidth="1000" codecs="avc1.64000d" width="320" height="240">'
                        f"<BaseURL>file://{p}/red.mp4</BaseURL></Representation></AdaptationSet></Period></MPD>")
            with open(f"{s}/list.mp4", "w") as f:
                f.write(f"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\nfile://{p}/red.mp4\n#EXT-X-ENDLIST\n")

            def red(im):
                return im is not None and any(r > 200 and g < 60 and b < 60 for r, g, b in im.convert("RGB").resize((60, 60)).getdata())
            bad = []
            if not red(formats.video_frame(f"{p}/red.mp4")):
                raise RuntimeError("an ordinary video wasn't drawn")
            if control:                                     # what the same files do without OneNAS's precautions
                formats.MEDIA_ONLY[:] = []
            bad += [n for n in ("video", "list") if red(formats.video_frame(f"{s}/{n}.mp4"))]
            if control:
                r = subprocess.run(["rsvg-convert", "-b", "white", f"{d}/top/picture.svg"], capture_output=True, timeout=30)
                import io
                bad += ["drawing"] if r.stdout and red(Image.open(io.BytesIO(r.stdout))) else []
            else:
                bad += ["drawing"] if red(formats.thumbnail(f"{d}/top/picture.svg", ".svg")) else []
            for name in ("picture.fodt", "words.fodt", "sheet.fods"):
                with tempfile.TemporaryDirectory() as td:
                    pdf = thumbs.office_pdf("soffice", f"{s}/{name}", td, *(['<oor:items xmlns:oor="http://openoffice.org/2001/registry"/>'] if control else []))
                    if not pdf:
                        raise RuntimeError(f"{name} wasn't drawn")
                    words = subprocess.run(["pdftotext", pdf, "-"], capture_output=True, text=True, timeout=60).stdout
                    run(["pdftoppm", "-png", "-r", "50", "-singlefile", pdf, f"{td}/p"])
                    if "shown" not in words:
                        raise RuntimeError(f"{name} was drawn without its own words")
                    if "4712" in words or red(Image.open(f"{td}/p.png")):
                        bad.append(name)
            if control:
                print("     without the precautions these would show a private file:", ", ".join(bad) or "none")
            elif bad:
                raise RuntimeError("shows a private file: " + ", ".join(bad))

        step("OneNAS itself", app)
        step("Pictures", pictures)
        step("Video (ffmpeg)", video)
        step("Word, Excel, PowerPoint (LibreOffice)", office)
        step("Previews show nothing from other files", private)
        for name, cmd in RUN.items():
            step(name, lambda cmd=cmd: run(cmd))
        if os.environ.get("ONENAS_CHECK_CONTROL"):           # ci.yml: shows that the check above can tell
            step("The same without the precautions", lambda: private(True))
    print("all good" if not bad else "failed: " + ", ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
