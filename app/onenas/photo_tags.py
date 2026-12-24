"""Tags for photos (beach, dog, birthday, snow), from the model that searches photos by what's in them
(pictures.py). Each photo's numbers are compared with those of a list of everyday things; the ones that
clearly fit become its tags. Nothing more to download and no AI server. A photo you tagged or edited
yourself is left as it is."""
import logging
from functools import lru_cache

from . import config, pictures

log = logging.getLogger("onenas.photo_tags")

# tag -> how CLIP best knows it. Plain, visible things: nothing about who someone is or what they're like.
THINGS = {
    "beach": "a photo of a beach", "ocean": "a photo of the ocean", "lake": "a photo of a lake", "river": "a photo of a river", "waterfall": "a photo of a waterfall",
    "mountains": "a photo of mountains", "forest": "a photo of a forest", "desert": "a photo of a desert", "snow": "a photo of snow", "sunset": "a photo of a sunset",
    "night sky": "a photo of stars in the night sky", "flowers": "a photo of flowers", "garden": "a photo of a garden", "field": "a photo of an open field",
    "city": "a photo of a city skyline", "street": "a photo of a city street", "building": "a photo of a building", "house": "a photo of the outside of a house", "bridge": "a photo of a bridge", "church": "a photo of a church",
    "kitchen": "a photo of a kitchen", "bathroom": "a photo of a bathroom", "living room": "a photo of a living room", "tools": "a photo of tools",
    "dog": "a photo of a dog", "cat": "a photo of a cat", "bird": "a photo of a bird", "horse": "a photo of a horse", "fish": "a photo of a fish", "cow": "a photo of cows",
    "food": "a photo of a plate of food", "cake": "a photo of a cake", "coffee": "a photo of a cup of coffee", "drinks": "a photo of drinks on a table",
    "birthday": "a photo of a birthday party", "wedding": "a photo of a wedding", "graduation": "a photo of a graduation ceremony", "christmas": "a photo of a christmas tree", "fireworks": "a photo of fireworks", "concert": "a photo of a concert",
    "people": "a photo of a group of people", "portrait": "a close-up portrait photo of a person", "baby": "a photo of a baby",
    "car": "a photo of a car", "truck": "a photo of a pickup truck", "motorcycle": "a photo of a motorcycle", "bicycle": "a photo of a bicycle", "boat": "a photo of a boat", "airplane": "a photo of an airplane", "train": "a photo of a train",
    "sports": "a photo of people playing sports", "swimming": "a photo of a swimming pool", "hiking": "a photo of people hiking", "fishing": "a photo of someone fishing", "playground": "a photo of a playground",
    "receipt": "a photo of a receipt", "document": "a photo of a printed document", "screenshot": "a screenshot of a phone or computer", "sign": "a photo of a sign with text", "book": "a photo of a book", "map": "a picture of a map",
    "toys": "a photo of toys", "clothes": "a photo of clothes", "artwork": "a photo of a painting",
}
# Chosen on 2,500 photos people had described (COCO), then checked on 2,500 others: 97 in 100 tags fit
# what they wrote, and one photo in five gets any. Looser, twice as many do, but one tag in five is wrong.
MIN = 0.25               # cosine: under this it isn't about the picture
CLOSE = 0.01             # a second or third tag counts while it's nearly as good a fit as the best
STANDS_OUT = 0.06        # the best must beat the middle of the list by this much
MOST = 3


@lru_cache(1)
def _things():
    import numpy as np
    return list(THINGS), np.array([pictures.text_vector(p) for p in THINGS.values()])


def tags(vec) -> list[str]:
    import numpy as np
    names, m = _things()
    s = m @ np.asarray(vec, dtype=np.float32)
    best = float(s.max())
    if best < MIN or best - float(np.median(s)) < STANDS_OUT:
        return []
    return [names[i] for i in s.argsort()[::-1][:MOST] if s[i] >= max(MIN, best - CLOSE)]


def next_batch(conn, n: int = 200) -> int:
    if not (config.PHOTO_TAGS and config.PICTURE_SEARCH and pictures.ready()):
        return 0
    rows = conn.execute("""SELECT i.id, i.tags, i.locked, v.embedding::text AS e FROM image_vectors v JOIN items i ON i.id = v.item_id
                           WHERE v.embedding IS NOT NULL AND NOT v.tagged AND i.kind = 'image' AND i.status = 'done' LIMIT %s""", (n,)).fetchall()
    for r in rows:
        if not r["locked"] and (t := tags([float(x) for x in r["e"][1:-1].split(",")])):
            conn.execute("UPDATE items SET tags = %s WHERE id = %s", (list(dict.fromkeys([*(r["tags"] or []), *t]))[:12], r["id"]))
        conn.execute("UPDATE image_vectors SET tagged = true WHERE item_id = %s", (r["id"],))
    return len(rows)


# ---------------------------------------------------------------- a paper, or a snapshot?
# The AI's eyes are for scans and photos of papers. A folder of ordinary photos that isn't one of your photo
# folders was looked at too, twice a picture, a minute each on a NAS. The numbers photo search already has
# for a picture say which it is.
PAPERS = ("a photo of a receipt", "a photo of a printed document", "a scanned document", "a page of text", "a photo of a handwritten note", "a filled-in form",
          "a photo of an invoice", "a photo of an ID card", "a photo of a business card", "a photo of a whiteboard with writing", "a screenshot of a phone or computer",
          "a photo of a sign with text", "a photo of a book", "a certificate", "a label with small print", "a picture of a map")
NOT_THINGS = ("receipt", "document", "screenshot", "sign", "book", "map")
# What the tags' list has no word for: most family photos are simply of someone, somewhere
SCENES = ("a photo of a person", "a photo of a person smiling", "a selfie", "a photo of two people", "a photo of a child", "a photo of a family", "a photo of a room",
          "a photo taken outdoors", "a photo of nature", "a photo of the sky", "a photo taken at night", "a photo of an object")
CLEAR = 0.02             # it's only called a snapshot when something else fits better by this much; when unsure, the AI looks


@lru_cache(1)
def _papers():
    import numpy as np
    return (np.array([pictures.text_vector(p) for p in PAPERS]),
            np.array([pictures.text_vector(p) for p in [*(p for t, p in THINGS.items() if t not in NOT_THINGS), *SCENES]]))


def is_paper(vec) -> bool:
    import numpy as np
    papers_, things = _papers()
    v = np.asarray(vec, dtype=np.float32)
    return float((things @ v).max()) < float((papers_ @ v).max()) + CLEAR


def papers(conn, n: int = 200) -> int:
    """Mark the pictures that wait for the AI (one marked a snapshot is finished by the rules, and Tesseract
    still reads any words in it: with enough of them, the AI gets those)."""
    if not (config.PICTURE_SEARCH and pictures.ready()):
        return 0
    rows = conn.execute("""SELECT i.id, v.embedding::text AS e FROM image_vectors v JOIN items i ON i.id = v.item_id
                           WHERE v.paper IS NULL AND v.embedding IS NOT NULL AND i.kind = 'image'
                             AND (i.status = 'extracted' OR (i.status = 'done' AND i.read_by = 'rules')) LIMIT %s""", (n,)).fetchall()
    for r in rows:
        conn.execute("UPDATE image_vectors SET paper = %s WHERE item_id = %s", (is_paper([float(x) for x in r["e"][1:-1].split(",")]), r["id"]))
    return len(rows)
