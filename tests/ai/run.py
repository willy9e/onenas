import base64, io, os, re, sys, time
sys.path[:0] = ["/app", os.path.dirname(__file__)]
import docs, requests
from onenas import ai, config
M = os.environ["MODEL"]; config.OLLAMA_URL = "http://localhost:11434"; config.OLLAMA_MODEL = M
print("types", config.DOC_TYPES)
right = asked = 0; ts = []; types = []
for i, d in enumerate(docs.D):
    t = time.time()
    try: r = ai.classify(d, docs.FOLDERS)
    except Exception as e: r = {"suggested_folder": "", "error": repr(e)[:100]}
    ts.append(time.time() - t); a, n, bad = docs.score(d, r); right += a; asked += n
    print("DOC", M, d["name"], f"{ts[-1]:.0f}s", f"{a}/{n}", "type", r.get("doc_type"), bad, "|", (r.get("summary") or r.get("error") or "")[:140], flush=True)
s = requests.get("http://localhost:11434/api/ps").json()["models"]
print("RESULT", M, f"{right}/{asked} right = {100*right/asked:.0f}%", f"first {ts[0]:.0f}s, then {sum(ts[1:])/len(ts[1:]):.0f}s each", "size in memory", [round(x["size"]/1e9, 1) for x in s], flush=True)
from PIL import Image, ImageDraw, ImageFilter, ImageFont
im = Image.new("RGB", (1000, 640), (238, 234, 224)); g = ImageDraw.Draw(im); f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
g.multiline_text((60, 50), docs.D[1]["text_content"][:330], fill=(70, 66, 60), font=f, spacing=9); im = im.rotate(3, fillcolor=(120, 110, 100)).filter(ImageFilter.GaussianBlur(1.1))
im.save("/tmp/r.jpg", quality=60); config.VISION_MODEL = M; t = time.time()
try: x = ai.vision_read("/tmp/r.jpg", ".jpg") or ""
except Exception as e: x = repr(e)[:200]
print("SCAN", M, f"{time.time()-t:.0f}s", [w in x for w in ("HARLAN", "06/14/2026", "64.71", "28.97", "SUBTOTAL")], repr(x[:160]), flush=True)
