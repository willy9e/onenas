"""Recipes: OneNAS looks through documents and photos it has read (including the words in photos)
for anything with an ingredients list and steps, and reads each into a recipe: title, ingredients,
steps, time and servings. Search them by name or ingredient, plan the week's meals, and get one
shopping list for all of them, with the same ingredient from several recipes put together.

Reading is by headings ("Ingredients", then "Directions", "Instructions", "Method" or "Steps"), so a
recipe without those headings isn't found; add it by hand. Anything found that isn't a recipe can
be marked "not a recipe" and won't come back.
"""
import re
from collections import Counter
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from onenas import accounts, db
from onenas.addon_kit import number, text, words

router = APIRouter()
HEAD_ING = re.compile(r"^[ \t#*•-]*(ingredients?|what you(?:'ll| will)? need|you will need)\b[^\n]{0,30}$", re.I | re.M)
HEAD_STEPS = re.compile(r"^[ \t#*•-]*(directions|instructions|method|preparation|steps|how to make(?: it)?)\b[^\n]{0,30}$", re.I | re.M)
HEAD_END = re.compile(r"^[ \t#*•-]*(notes?|nutrition(?: facts)?|tips|storage|serving suggestions?)\b[^\n]{0,30}$", re.I | re.M)
BULLET = re.compile(r"^[\s•*·▢☐□○●-]*(?:\d+[.)]\s+(?=[A-Za-z]))?")
TAGS = ["chicken", "beef", "pork", "fish", "salmon", "shrimp", "turkey", "vegetarian", "vegan", "pasta", "rice", "soup", "salad",
        "bread", "cake", "cookie", "pie", "dessert", "breakfast", "slow cooker", "instant pot", "grill"]
KINDS = ("pdf", "document", "image", "email")
SLOTS = ("breakfast", "lunch", "dinner")
QTY = re.compile(r"^\s*(?:about |approx\.? )?[\d¼½¾⅓⅔⅛/.,\s-]*(?:\([^)]*\)\s*)?(?:(?:cups?|c\.|tbsps?|tablespoons?|tsps?|teaspoons?|oz|ounces?|lbs?|pounds?|g|grams?|kg|ml|l|liters?|"
                 r"pinch(?:es)?|dash(?:es)?|cloves?|cans?|packages?|pkgs?|sticks?|slices?|pieces?|bunch(?:es)?|large|medium|small|whole|handful)\b\.?\s*)*(?:of\s+)?", re.I)


def read(t: str, fallback: str = "") -> dict[str, Any] | None:
    """A recipe from a document's text, or None if it doesn't look like one."""
    t = (t or "").replace("\r", "")
    m1 = HEAD_ING.search(t)
    if not m1:
        return None
    m2 = HEAD_STEPS.search(t, m1.end())
    if not m2:
        return None
    ings = []
    for line in t[m1.end():m2.start()].split("\n"):
        line = BULLET.sub("", line).strip()
        if 2 <= len(line) <= 200 and not HEAD_ING.match(line):
            ings.append(line)
    if len(ings) < 2:
        return None
    rest = t[m2.end():]
    end = HEAD_END.search(rest)
    steps = "\n".join(BULLET.sub("", s).strip() for s in (rest[:end.start()] if end else rest).strip().split("\n") if s.strip())[:8000]
    if len(steps) < 20:
        return None
    before = [s.strip(" #*") for s in t[:m1.start()].split("\n") if s.strip(" #*")]
    title = next((s for s in before if 3 <= len(s) <= 100 and not re.search(r"serves|servings|prep|cook|total|minutes|yield", s, re.I)), "") or fallback
    head = t[:m1.start()] + "\n" + t[m2.end():][:2000]
    mins = 0
    tot = re.search(r"total[^\n]{0,40}", head, re.I)
    for n, unit in re.findall(r"(\d+)\s*(hours?|hrs?|minutes?|mins?)\b", tot.group(0) if tot else head, re.I):
        mins += int(n) * (60 if unit.lower().startswith("h") else 1)
    serv = re.search(r"(?:serves|servings|yield|makes)\s*:?\s*(\d{1,3})", t, re.I)
    low = (title + " " + " ".join(ings)).lower()
    return {"title": text(title, 120) or "Recipe", "ingredients": ings[:80], "steps": steps,
            "minutes": mins if 0 < mins <= 72 * 60 else None, "servings": int(serv.group(1)) if serv and 0 < int(serv.group(1)) <= 100 else None,
            "tags": [g for g in TAGS if re.search(rf"\b{g}s?\b", low)][:6]}


def scan(conn, limit: int = 40) -> int:
    """Read recipes out of documents not looked at yet (the worker runs this)."""
    rows = conn.execute("""SELECT id, title, name, text_content FROM items WHERE NOT recipe_checked AND status = 'done' AND kind = ANY(%s)
                           ORDER BY id LIMIT %s""", (list(KINDS), limit)).fetchall()
    for r in rows:
        rec = read(r["text_content"] or "", r["title"] or re.sub(r"\.\w+$", "", r["name"])) if re.search(r"ingredient", r["text_content"] or "", re.I) else None
        if rec:
            conn.execute("""INSERT INTO recipes (item_id, title, ingredients, steps, tags, minutes, servings) VALUES (%s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (item_id) DO NOTHING""", (r["id"], rec["title"], rec["ingredients"], rec["steps"], rec["tags"], rec["minutes"], rec["servings"]))
        conn.execute("UPDATE items SET recipe_checked = true WHERE id = %s", (r["id"],))
    return len(rows)


def _visible(c, rows):
    """Recipes read from files this account may see (and those typed in)."""
    if accounts.is_owner():
        return rows
    paths = {r["id"]: r["path"] for r in c.execute("SELECT id, path FROM items WHERE id = ANY(%s)", ([x["item_id"] for x in rows if x["item_id"]],))}
    return [r for r in rows if not r["item_id"] or accounts.in_scope(paths.get(r["item_id"], ""))]


COLS = "id, item_id, title, ingredients, tags, minutes, servings"


@router.get("/api/recipes")
def list_recipes(q: str = Query("", max_length=100), tag: str = Query("", max_length=40)):
    sql, args = f"SELECT {COLS} FROM recipes WHERE NOT hidden", []
    if q:
        sql += " AND (title ILIKE %s OR array_to_string(ingredients, ' ') ILIKE %s)"
        args += [f"%{q}%", f"%{q}%"]
    if tag:
        sql += " AND %s = ANY(tags)"
        args.append(tag)
    with db.connect() as c:
        rows = _visible(c, c.execute(sql + " ORDER BY lower(title) LIMIT 1000", args).fetchall())
        n = Counter(t for r in _visible(c, c.execute("SELECT item_id, tags FROM recipes WHERE NOT hidden").fetchall()) for t in r["tags"])
        tags = [{"tag": t, "n": k} for t, k in sorted(n.items(), key=lambda x: (-x[1], x[0]))[:30]]
        left = c.execute("SELECT count(*) AS n FROM items WHERE NOT recipe_checked AND status = 'done' AND kind = ANY(%s)", (list(KINDS),)).fetchone()["n"]
    return {"recipes": rows, "tags": tags, "still_looking": left}


def _get(c, rid: int) -> dict[str, Any]:
    r = c.execute("SELECT r.*, i.path FROM recipes r LEFT JOIN items i ON i.id = r.item_id WHERE r.id = %s", (rid,)).fetchone()
    if not r or (r["path"] and not accounts.in_scope(r["path"])):
        raise HTTPException(404, "No such recipe")
    return r


@router.get("/api/recipes/{rid}")
def recipe(rid: int):
    with db.connect() as c:
        return _get(c, rid)


def _clean(body: dict, new: bool) -> dict[str, Any]:
    v: dict[str, Any] = {}
    if new or "title" in body:
        v["title"] = text(body.get("title"), 120)
        if not v["title"]:
            raise HTTPException(400, "A recipe needs a name")
    if "ingredients" in body:
        raw = body["ingredients"] if isinstance(body["ingredients"], list) else str(body["ingredients"] or "").split("\n")
        v["ingredients"] = [text(x, 200) for x in raw if text(x, 200)][:100]
    if "steps" in body:
        v["steps"] = text(body.get("steps"), 8000)
    if "tags" in body:
        v["tags"] = [w.lower() for w in words(body.get("tags"), 10)]
    for k, hi in (("minutes", 72 * 60), ("servings", 100)):
        if k in body:
            v[k] = number(body.get(k), k, 1, hi)
    if "notes" in body:
        v["notes"] = text(body.get("notes"), 4000)
    return v


@router.post("/api/recipes")
def add_recipe(body: dict = Body(...)):
    v = _clean(body, True)
    with db.connect() as c:
        return c.execute(f"INSERT INTO recipes ({', '.join(v)}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING *", tuple(v.values())).fetchone()


@router.put("/api/recipes/{rid}")
def edit_recipe(rid: int, body: dict = Body(...)):
    v = _clean(body, False)
    with db.connect() as c:
        _get(c, rid)
        return c.execute(f"UPDATE recipes SET {', '.join(f'{k} = %s' for k in v)} WHERE id = %s RETURNING *", (*v.values(), rid)).fetchone() if v else _get(c, rid)


@router.delete("/api/recipes/{rid}")
def delete_recipe(rid: int):
    """A recipe read from a file is hidden ("not a recipe", so it isn't found again); one typed in is deleted."""
    with db.connect() as c:
        r = _get(c, rid)
        if r["item_id"]:
            c.execute("UPDATE recipes SET hidden = true WHERE id = %s", (rid,))
            c.execute("DELETE FROM meal_plan WHERE recipe_id = %s", (rid,))
        else:
            c.execute("DELETE FROM recipes WHERE id = %s", (rid,))
    return {"ok": True}


@router.post("/api/recipes/scan")
def scan_now():
    with db.connect() as c:
        n = 0
        while (k := scan(c, 200)) and n < 5000:
            n += k
    return {"looked_at": n}


def shopping(recs: list[dict]) -> list[dict[str, Any]]:
    """One list for several recipes: the same ingredient (without its amount) put together."""
    out: dict[str, dict] = {}
    for r in recs:
        for line in r["ingredients"]:
            name = QTY.sub("", line).strip(" ,.;").lower()
            name = re.sub(r",.*$|\(.*?\)", "", name).strip() or line.lower()
            e = out.setdefault(name, {"item": name, "lines": [], "recipes": []})
            e["lines"].append(line)
            if r["title"] not in e["recipes"]:
                e["recipes"].append(r["title"])
    return sorted(out.values(), key=lambda e: e["item"])


@router.get("/api/meal-plan")
def meal_plan(start: str = Query("", max_length=10)):
    try:
        s = date.fromisoformat(start) if start else date.today() - timedelta(days=date.today().weekday())
    except ValueError:
        raise HTTPException(400, "start is a date")
    days = [s + timedelta(days=i) for i in range(7)]
    with db.connect() as c:
        rows = c.execute("""SELECT m.day, m.slot, r.id, r.item_id, r.title, r.ingredients, r.tags, r.minutes, r.servings FROM meal_plan m
                             JOIN recipes r ON r.id = m.recipe_id WHERE m.day BETWEEN %s AND %s""", (days[0], days[-1])).fetchall()
        rows = _visible(c, rows)
    by = {(r["day"], r["slot"]): r for r in rows}
    return {"start": s, "slots": list(SLOTS), "days": [{"day": d, "meals": {sl: by.get((d, sl)) for sl in SLOTS}} for d in days],
            "shopping": shopping(rows)}


@router.put("/api/meal-plan")
def plan_meal(body: dict = Body(...)):
    try:
        d = date.fromisoformat(str(body.get("day")))
    except ValueError:
        raise HTTPException(400, "day is a date")
    slot = str(body.get("slot") or "dinner")
    if slot not in SLOTS:
        raise HTTPException(400, "slot is breakfast, lunch or dinner")
    rid = body.get("recipe_id")
    with db.connect() as c:
        if rid:
            _get(c, int(rid))
            c.execute("INSERT INTO meal_plan (day, slot, recipe_id) VALUES (%s, %s, %s) ON CONFLICT (day, slot) DO UPDATE SET recipe_id = EXCLUDED.recipe_id",
                      (d, slot, int(rid)))
        else:
            c.execute("DELETE FROM meal_plan WHERE day = %s AND slot = %s", (d, slot))
    return {"ok": True}
