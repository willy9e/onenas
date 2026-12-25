"""Photo search with its real model, in CI (inside the built image): downloads it, which checks its
checksum, then looks for a few well-known sample photos by describing them."""
import io
import os
import sys
import time

import requests
from PIL import Image

sys.path.insert(0, "/app")
from onenas import photo_tags, pictures  # noqa: E402

SRC = "https://raw.githubusercontent.com/scikit-image/scikit-image/v0.24.0/skimage/data/"
WANT = {"chelsea.png": ["cat", "a sleepy orange cat"], "coffee.png": ["cup of coffee", "espresso on a table"],
        "rocket.jpg": ["rocket launch", "rocket at night"], "astronaut.png": ["astronaut", "woman in a space suit"]}
NOTHING = ["dog on the beach", "red sports car", "birthday cake", "receipt from a store", "snowy mountain"]

pictures.download()
assert pictures.ready()
names = list(WANT)


def photo(name):
    for wait in (5, 15, 30, 60, 0):                       # the site turns a busy address away now and then
        r = requests.get(SRC + name, timeout=60)
        if r.ok:
            return Image.open(io.BytesIO(r.content))
        time.sleep(wait)
    raise SystemExit(f"couldn't download {name}: {r.status_code}")


photos = [photo(n) for n in names]
bad = 0
small = pictures.image_vectors(photos)

# The model a graphics chip gets (the same one, not shrunk to 8-bit), run here on the processor. Its photos
# sit beside the small model's in one index, so they have to be found by the same words at the same scores.
pictures._fetch(*pictures.CHIP_MODEL, {})
assert pictures.chip_ready()
pictures._chip_providers = lambda: ["CPUExecutionProvider"]
pictures._chip["use"] = True
pictures._sessions.clear()
whole = pictures.image_vectors(photos)
# The chip's own test, all of it, on the real models, with the processor standing in for the chip (0.23.10's
# made-up pictures had 224 colors: the stand-in models in the other tests took them, the real ones don't)
import onnxruntime as ort
_have, _got = ort.get_available_providers, ort.InferenceSession.get_providers
ort.get_available_providers = lambda: [*_have(), "OpenVINOExecutionProvider"]
ort.InferenceSession.get_providers = lambda self: [*_got(self), "OpenVINOExecutionProvider"]
t = pictures.chip_test()
ort.get_available_providers, ort.InferenceSession.get_providers = _have, _got
print("the chip's test:", t)
bad += bool(t.get("error")) or t["same"] is None or t["same"] < pictures.SAME
pictures._chip["use"] = False
pictures._sessions.clear()
alike = [round(sum(a * b for a, b in zip(x, y)), 3) for x, y in zip(small, whole)]
print("the chip's model against the small one, photo by photo:", dict(zip(names, alike)))
bad += min(alike) < 0.9

for label, vecs in (("the small model", small), ("the chip's model", whole)):
    print(label)
    score = lambda q: [round(sum(a * b for a, b in zip(pictures.text_vector(q), v)), 3) for v in vecs]
    for n, qs in WANT.items():
        for q in qs:
            s = score(q)
            # the right photo is the best, or level with it: "astronaut" also fits the rocket photo, and the two
            # models put them 0.003 apart and dead level
            ok = s[names.index(n)] >= max(s) - 0.003 and max(s) >= pictures.BEST_MIN
            bad += not ok
            print("ok " if ok else "BAD", f"{q:28}", dict(zip(names, s)))
    for q in NOTHING:
        s = score(q)
        print("   ", f"{q:28}", dict(zip(names, s)), "(would show something)" if max(s) >= pictures.BEST_MIN else "")
        bad += max(s) >= pictures.BEST_MIN
    TAG = {"chelsea.png": "cat", "coffee.png": "coffee"}                      # tags are sparse on purpose: a photo may get none
    for n, v in zip(names, vecs):
        t = photo_tags.tags(v)
        print("tags", n, t)
        bad += TAG.get(n, "") not in [*t, ""] or n not in TAG and any(x not in ("portrait", "people", "airplane", "fireworks", "night sky") for x in t)
# A paper, or a snapshot? A paper must never be called a snapshot: the AI wouldn't read it. The other way round
# only costs time, so only the clearest two have to be told apart; the rest are printed.
def drawn(lines, size=(600, 900), tilt=0, table=(94, 66, 44)):
    from PIL import ImageDraw, ImageFont
    im = Image.new("RGB", size, "white")
    ImageDraw.Draw(im).multiline_text((40, 40), "\n".join(lines), fill="black", font=ImageFont.load_default(24), spacing=12)
    if tilt:                                        # photographed on a table, not scanned
        im = im.rotate(tilt, expand=True, fillcolor=table)
        back = Image.new("RGB", (im.width + 500, im.height + 300), table)
        back.paste(im, (250, 150))
        im = back
    return im


sample = lambda n: Image.open(io.BytesIO(requests.get(SRC + n, timeout=60).content)).convert("RGB")
RECEIPT = ["HOME DEPOT #3627", "2x4 STUD  8 @ 3.98   31.84", "DECK SCREWS         12.47", "SUBTOTAL            44.31", "SALES TAX            3.10", "TOTAL              $47.41", "VISA 6411", "THANK YOU"]
LETTER = ["Piedmont Power & Light", "", "Dear customer,", "Your statement for March 2026", "is ready. The amount due is", "$141.60, payable by March 27.", "", "Sincerely,", "Customer Service"]
for n, im, want in [("chelsea.png", photos[0], False), ("coffee.png", photos[1], False), ("rocket.jpg", photos[2], None), ("astronaut.png", photos[3], None),
                    ("page.png", sample("page.png"), True), ("text.png", sample("text.png"), True), ("a receipt", drawn(RECEIPT, (520, 700)), True),
                    ("a letter", drawn(LETTER), True), ("a receipt on a table", drawn(RECEIPT, (520, 700), 12), True), ("a letter on a table", drawn(LETTER, tilt=-8), True),
                    ("a letter, sideways", drawn(LETTER).rotate(90, expand=True), True)]:
    v = pictures.image_vectors([im])[0]
    p, t = photo_tags._papers()
    got = photo_tags.is_paper(v)
    print("paper   " if got else "snapshot", n, "as a paper %.3f, as a thing %.3f" % (max(p @ v), max(t @ v)), "WRONG" if want is not None and got != want else "")
    bad += want is not None and got != want
sys.exit(f"{bad} descriptions went wrong" if bad else 0)
