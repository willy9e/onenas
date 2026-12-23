"""Photo search with its real model, in CI (inside the built image): downloads it, which checks its
checksum, then looks for a few well-known sample photos by describing them."""
import io
import os
import sys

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
vecs = pictures.image_vectors([Image.open(io.BytesIO(requests.get(SRC + n, timeout=60).content)) for n in names])
score = lambda q: [round(sum(a * b for a, b in zip(pictures.text_vector(q), v)), 3) for v in vecs]
bad = 0
for n, qs in WANT.items():
    for q in qs:
        s = score(q)
        ok = names[s.index(max(s))] == n and max(s) >= pictures.BEST_MIN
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
sys.exit(f"{bad} descriptions went wrong" if bad else 0)
