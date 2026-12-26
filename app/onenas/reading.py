"""Reading each file: what it is, who it's from, its date, amount and due date, tags, where it belongs,
and the numbers that let search find it by meaning.

Rules do that for every NAS (facts.py), and files are filed the way the ones most like them already are
(near). With the AI add-on, its answer comes first and the rules fill what it left blank; a file read by
rules alone is read again once there's an AI. Everything a reader found is saved here, in one place.
"""
from __future__ import annotations

import logging
import os
import posixpath
import re
import threading
import time
from collections.abc import Callable
from typing import Any

from . import accounts, addon_kit, addons, automations, config, db, facts, filetypes, locked, meaning, organize, rules, scanner, shipping, tasks, tidy

log = logging.getLogger("onenas.reading")
DETAIL_FIELDS = ("title", "doc_type", "correspondent", "amount", "doc_date", "expires")


class AIDown(Exception):
    """The AI is set up but isn't answering, or nothing here can do what was asked."""


def ai() -> Any:
    """The AI add-on's reader (addon_ai/ollama.py), or None when it isn't added or has no address."""
    return next((x for x in addons.call_all("ai") if x is not None), None)


def _expected(conn) -> bool:
    """An AI should be here but its add-on hasn't loaded yet (just after a start or an update)."""
    return bool(config.OLLAMA_URL) and ("ai" in addons.installed(conn) or not db.get_state(conn, "ai_adopted"))


def embed(text: str, kind: str = "document") -> list[float]:
    """Numbers for a text's meaning: made here if the model was downloaded, else by the AI add-on."""
    if meaning.ready() and config.MEANING_SEARCH:
        return meaning.vector(text, kind)
    a = ai()
    if a is None or not a.can_embed():
        raise AIDown("search by meaning isn't turned on")
    return a.embed(text, kind)


def can_embed() -> bool:
    return (meaning.ready() and config.MEANING_SEARCH) or ((a := ai()) is not None and a.can_embed())


# ---------------------------------------------------------------- values as they're stored (used by the add-on too)
def as_date(v):
    from datetime import date
    try:
        d = date.fromisoformat(str(v)[:10])
        return d.isoformat() if 1990 <= d.year <= 2100 else None
    except (TypeError, ValueError):
        return None


def as_amount(v):
    if v in (None, ""):
        return None
    try:
        a = float(addon_kit.typed_number(v))
        return round(a, 2) if abs(a) < 1e11 else None
    except ValueError:
        return None


class Locked(Exception):
    """A PDF that only opens with a password: nothing in it can be read, by anyone here."""


def page_images(path, ext, pages=3, size=1600):
    """JPEG bytes for up to `pages` pages (PDF) or the image itself, at most `size` pixels."""
    import io
    import subprocess
    import tempfile

    from PIL import Image, ImageOps
    out = []
    if ext == ".pdf":
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run(["pdftoppm", "-jpeg", "-r", "150", "-scale-to", str(size), "-f", "1", "-l", str(pages),
                                path, os.path.join(td, "p")], timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            if r.returncode:
                said = r.stderr.decode(errors="replace").strip()
                if "password" in said.lower():
                    raise Locked("it needs a password to open")
                raise ValueError(f"its pages can't be shown: {said.splitlines()[-1][:200] if said else 'the PDF may be damaged'}")
            for f in sorted(os.listdir(td)):
                out.append(open(os.path.join(td, f), "rb").read())
        return out
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
        try:
            import pillow_jxl  # noqa: F401  (JPEG XL)
        except Exception:
            pass
    except Exception:
        pass
    with Image.open(path) as opened:
        im: Image.Image = ImageOps.exif_transpose(opened)
        im.thumbnail((size, size))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        out.append(buf.getvalue())
    return out


# ---------------------------------------------------------------- where files like it already are
def _unfiled(path: str) -> bool:
    top, inbox = path.split("/")[0].lower(), config.INBOX_FOLDER.strip("/")
    return "/" not in path or bool(inbox and path.startswith(inbox + "/")) or top in ("inbox", "downloads", "scans", "unsorted", "to file")


def near(conn, item: dict[str, Any], vec: list[float], who: str | None, typ: str | None) -> tuple[str, float, str] | None:
    """(folder, how sure, why) from the files most like this one, when most of them are in one place."""
    if not typ or not _unfiled(item["path"]):
        return None
    rows = conn.execute("""SELECT path, doc_type, correspondent, 1 - (embedding <=> %s::vector) AS s FROM items
                           WHERE embedding IS NOT NULL AND id <> %s AND status = 'done' AND kind = ANY(%s) AND doc_type IS NOT NULL
                           ORDER BY embedding <=> %s::vector LIMIT 12""", (str(vec), item["id"], list(tidy.KINDS), str(vec))).fetchall()
    votes: dict[str, float] = {}
    n: dict[str, int] = {}
    total = 0.0
    mine, private = accounts.home_in(item["path"]), accounts.has_homes(conn)
    for r in rows:
        if _unfiled(r["path"]) or r["s"] < 0.72 or (private and accounts.home_in(r["path"]) != mine):     # it couldn't go there (organize.allowed)
            continue
        w = (r["s"] - 0.6) * (2.0 if who and r["correspondent"] and r["correspondent"].lower() == who.lower() else 1.0) * (1.5 if r["doc_type"] == typ else 0.7)
        d = posixpath.dirname(r["path"])
        votes[d], n[d], total = votes.get(d, 0.0) + w, n.get(d, 0) + 1, total + w
    if not votes:
        return None
    best = max(votes, key=lambda d: votes[d])
    share = votes[best] / total
    if n[best] < 3 or share < 0.6:
        return None
    return best, round(min(0.95, 0.62 + share * 0.3), 2), f"{n[best]} files like this one are in {best}"


_known: tuple[float, list[str]] = (0.0, [])


def _senders(conn) -> list[str]:
    """Senders this NAS has files from already, the ones with the most first."""
    global _known
    if time.time() - _known[0] > 600:
        _known = (time.time(), [r["correspondent"] for r in conn.execute(
            "SELECT correspondent FROM items WHERE correspondent IS NOT NULL GROUP BY 1 HAVING count(*) >= 2 ORDER BY count(*) DESC LIMIT 400")])
    return _known[1]


# ---------------------------------------------------------------- reading and saving
# Pictures that are drawn, not scanned or photographed (icons, logos, animations): never a paper for the AI's
# eyes. A backup of a laptop has thousands, and an .svg can't even be opened as a picture.
NOT_SCANS = (".svg", ".ico", ".gif")


def _needs_vision(item: dict[str, Any]) -> bool:
    if item.get("ocr_source") == "vision" or item.get("pdf_lock") or (item.get("ext") or "").lower() in NOT_SCANS:
        return False
    if item.get("vision_requested"):
        return item.get("kind") in ("pdf", "image")
    if item.get("paper") is False:
        return False
    return config.VISION_MODE != "off" and item.get("kind") in ("pdf", "image") and len((item.get("text_content") or "").strip()) < 80


def _filled(result: dict[str, Any], plain: dict[str, Any]) -> dict[str, Any]:
    """The AI's answer, with what it left blank filled from the rules (they only state what the paper says outright)."""
    for f in ("title", "correspondent", "amount", "doc_date", "expires"):
        if result.get(f) in (None, "") and plain.get(f) not in (None, ""):
            result[f] = plain[f]
    if result.get("doc_type") in (None, "other") and plain.get("doc_type") not in (None, "other"):
        result["doc_type"] = plain["doc_type"]
    return result


_waited = 0.0


def process_batch(conn, folders, limit: int = 5) -> int:
    """Read a few files. Returns how many; raises AIDown while an AI that should be here isn't."""
    global _waited
    a = ai()
    if a is None and _expected(conn):
        addons.load_installed(conn)
        a = ai()
        if a is None:
            _waited = _waited or time.time()
            if time.time() - _waited < 1800:
                raise AIDown("the AI add-on is still being fetched")
            # Half an hour and it still isn't here (GitHub out of reach?): rules meanwhile. The AI reads them again later.
    if a is not None:
        _waited = 0.0
    cols = COLS
    if a is None:
        with _plain:                      # (the quick loop's process_plain takes the same files: one at a time)
            rows = conn.execute(f"SELECT {cols} FROM items WHERE status = 'extracted' ORDER BY vision_requested DESC, mtime DESC NULLS LAST LIMIT %s", (limit * 10,)).fetchall()
            return _batch(conn, rows, folders, None)
    # With an AI: only what it can make something of. A file with nothing to read in it, or of no kind
    # OneNAS knows (a backup's settings and caches), gets the rules, which take a moment, instead of a
    # model's ten seconds each. A backup of a laptop is tens of thousands of those.
    worth, args = _worth()
    n = process_plain(conn, folders)
    if hasattr(a, "before_reading"):
        a.before_reading(conn)
    rows = conn.execute(
        f"SELECT {cols} FROM items WHERE ((status = 'extracted' AND {worth}) OR (status = 'done' AND read_by = 'rules' AND kind = ANY(%s) AND {worth}))"
        f"{scanner.reachable_sql(conn)} "
        "ORDER BY (status = 'extracted') DESC, vision_requested DESC, mtime DESC NULLS LAST LIMIT %s",
        [*args, list(tidy.KINDS), *args, limit]).fetchall()
    return n + _batch(conn, rows, folders, a)


COLS = "id, path, name, ext, kind, size, text_content, meta, locked, category, tags, ocr_source, vision_requested, read_by, pdf_lock, (SELECT v.paper FROM image_vectors v WHERE v.item_id = items.id) AS paper"
_plain = threading.Lock()


def process_plain(conn, folders, limit: int = 200) -> int:
    """The files with nothing in them for an AI, by the rules. The worker's quick loop calls this too, for
    a stretch of time each turn: up to 0.23.9 they were only done here, 200 before each handful for the
    AI, so a laptop's backup (58,000 of them on one NAS) moved at the AI's pace, 18 hours instead of
    minutes, and not at all while the AI's computer was asleep. One thread at a time: the other skips."""
    if not _plain.acquire(blocking=False):
        return 0
    try:
        worth, args = _worth()
        if db.get_state(conn, "ai_ok") == "0" and can_embed() and not (meaning.ready() and config.MEANING_SEARCH):
            # The numbers for their meaning are the AI's to give, and it's away: those that get some wait for it (_read), the rest don't
            worth, args = f"({worth} OR kind <> ALL(%s))", [*args, list(NO_AI_KINDS)]
        rows = conn.execute(f"SELECT {COLS} FROM items WHERE status = 'extracted' AND NOT {worth} LIMIT %s", [*args, limit]).fetchall()
        return _batch(conn, rows, folders, None)
    finally:
        _plain.release()


NO_AI_KINDS = ("other", "sidecar")


def _worth() -> tuple[str, list[Any]]:
    """SQL for "the AI has something to go on": text to read and a kind it knows, or a scan or picture of
    a document for its eyes (as _needs_vision): not one that photo search knows is a snapshot (photo_tags.papers). octet_length reads a stored text's size without unpacking it."""
    size = "octet_length(coalesce(text_content, ''))"
    return (f"((kind <> ALL(%s) AND {size} >= 40) OR (ocr_source IS DISTINCT FROM 'vision' AND pdf_lock IS NULL AND kind IN ('pdf', 'image') "
            f"AND lower(coalesce(ext, '')) <> ALL(%s) AND (vision_requested OR (%s AND {size} < 80 "
            "AND NOT EXISTS (SELECT 1 FROM image_vectors v WHERE v.item_id = items.id AND NOT v.paper)))))",
            [list(NO_AI_KINDS), list(NOT_SCANS), config.VISION_MODE != "off"])


def waiting_sql() -> tuple[str, list[Any]]:
    """What's waiting for the AI (the AI page's count)."""
    worth, args = _worth()
    return f"((status = 'extracted' AND {worth}) OR (status = 'done' AND read_by = 'rules' AND kind = ANY(%s) AND {worth}))", [*args, list(tidy.KINDS), *args]


def _failed(conn, item, e) -> None:
    log.warning("couldn't read %s: %s", item["path"], e)
    if _needs_vision(item) and scanner.moved_on(conn, item):
        return
    conn.execute("UPDATE items SET status='error', error=%s, vision_requested=false, updated_at=now() WHERE id=%s",
                 (f"ai: {e}"[:1000], item["id"]))


def _look(item: dict[str, Any], a) -> dict[str, Any]:
    """What the AI's eyes read in it: {"vision": text or None, "locked": it needs a password (pdf_password.py)}."""
    try:
        return {"vision": a.vision_read(os.path.join(config.DATA_ROOT, item["path"]), item["ext"] or ""), "locked": False}
    except Locked:
        return {"vision": None, "locked": True}


def _nothing(item: dict[str, Any], locked: bool) -> bool:
    """It was looked at and there's only its name to go on (a photo without words, a PDF with a password):
    asking the AI what it is would be a second question for nothing. The rules read names too."""
    if item.get("vision_requested") and not locked:
        return False                                    # you asked for this one: the AI has its say
    return (locked or item.get("kind") == "image") and len(re.findall(r"\w{2,}", item.get("text_content") or "")) < 3


def _folders_for(item: dict[str, Any], folders, shut=()) -> list[str]:
    """The folders the AI may choose from, where there are accounts: a private file's own home folder and those in it but the
    locked ones (`shut`), and nobody's home for the rest. Nothing is filed anywhere else (organize.allowed)."""
    home = accounts.home_in(item["path"])
    if not home:
        return [f for f in folders if not (f + "/").startswith(config.HOMES_FOLDER + "/")]
    skip = {f[len(home) + 1:] for f in shut if f.startswith(home + "/")}
    return [home, *(f"{home}/{f}" for f in scanner.list_folders(os.path.join(config.DATA_ROOT, home), limit=100, skip=skip))]


def _places(conn, folders) -> Callable[[dict[str, Any]], list[str]]:
    """The folders the AI is told of for each file of a batch. The list is from the last scan: a folder that was locked since
    isn't named any more. The folders of a home are looked up once."""
    shut = locked.folders(conn)
    folders = [f for f in folders if not locked.is_locked(conn, f, shut)]
    if not accounts.has_homes(conn):
        return lambda item: folders             # Users is a folder like the others
    known: dict[str | None, list[str]] = {}

    def told(item):
        home = accounts.home_in(item["path"])
        if home not in known:
            known[home] = _folders_for(item, folders, shut)
        return known[home]
    return told


def _ask(item: dict[str, Any], folders, a) -> dict[str, Any]:
    """What the AI says of one file: only the asking, nothing written, so several can be asked at once."""
    out: dict[str, Any] = {}
    if _needs_vision(item):
        out = _look(item, a)
        if out["vision"] and len(out["vision"]) > len(item.get("text_content") or ""):
            item = {**item, "text_content": out["vision"]}
        if _nothing(item, out["locked"]):
            return out
    if shipping.is_label(item):
        return out                                      # the rules know these for certain (shipping.py)
    out["result"] = a.classify(item, folders)
    return out


def _batch(conn, rows, folders, a) -> int:
    many = min(config.AI_PARALLEL, len(rows)) if a else 1
    told = _places(conn, folders) if a else lambda item: []
    if many > 1:
        # Asked together (AI_PARALLEL at a time), written one by one: the database connection is this thread's
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(many, thread_name_prefix="ask") as pool:
            answers = [pool.submit(_ask, dict(item), told(item), a) for item in rows]
        down = None
        for item, ans in zip(rows, answers):
            tasks.note(item["path"])
            try:
                _read(conn, item, told(item), a, ans.result())
            except AIDown as e:
                down = e
            except Exception as e:
                _failed(conn, item, e)
        if down:
            raise down
        return len(rows)
    for item in rows:
        tasks.note(item["path"])
        try:
            _read(conn, item, told(item), a)
        except AIDown:
            raise
        except Exception as e:
            _failed(conn, item, e)
    return len(rows)


def _read(conn, item: dict[str, Any], folders, a, asked: dict[str, Any] | None = None) -> None:
    """asked: what the AI already said of it (_ask), when several were asked at once."""
    locked, had_ai = False, a is not None
    if a and _needs_vision(item):
        looked = asked if asked is not None else _look(item, a)
        if scanner.moved_on(conn, item):
            return
        text, locked = looked["vision"], looked["locked"]
        if text and len(text) > len(item.get("text_content") or ""):
            item["text_content"] = text
        conn.execute("UPDATE items SET text_content=%s, ocr_source='vision', vision_requested=false WHERE id=%s", (item["text_content"], item["id"]))
        if _nothing(item, locked):
            a = None                                    # the rules finish it
        if locked:
            item["pdf_lock"] = "ask"
            conn.execute("UPDATE items SET pdf_lock = 'ask' WHERE id = %s", (item["id"],))
    before = item.get("text_content")
    ship = shipping.look(item)
    shipping.save(conn, item["id"], ship)
    label = bool(ship and ship["label"])
    if label:
        a = None                                        # its tracking number fits its carrier: nothing to ask
        if item.get("text_content") != before:          # it was sideways, and has been read the right way up
            conn.execute("UPDATE items SET text_content = %s WHERE id = %s", (item["text_content"], item["id"]))
    plain = shipping.details(ship) if ship and label else facts.read(item, _senders(conn))
    if item.get("pdf_lock") in ("ask", "skip") and not a:
        plain["summary"] = "This PDF needs a password to open, so it's filed by its name."
    result = _filled(asked["result"] if asked is not None else a.classify(item, folders), plain) if a else plain
    if not a and not result["category"]:
        result["category"] = item["category"]           # what its reader said (a RAW photo is Media)
    if not a:
        result["tags"] = list(dict.fromkeys([*(item["tags"] or []), *result["tags"]]))[:12]
    filetypes.fill(item["name"], result)
    rule = rules.first_match(conn, item)
    if rule:
        result = rules.apply_result(rule, result)
    vec = None
    # Files of no kind OneNAS knows (a backup's settings and caches) get no numbers for their meaning: there's
    # only a name to go on, they're never compared with anything (near, embed_older), and each cost a
    # run of the model and 3 kB in the index. A laptop's backup is tens of thousands of them.
    if item.get("kind") not in NO_AI_KINDS and can_embed():
        vec = embed(" ".join(filter(None, [result.get("title"), item["name"], result["summary"], result.get("correspondent"),
                                           " ".join(result["tags"]), (item.get("text_content") or "")[:2000]])))
        if not a and not rule and (at := near(conn, item, vec, result.get("correspondent"), result.get("doc_type"))):
            result.update(suggested_folder=at[0], confidence=at[1], reason=at[2])
    result = automations.after_ai(conn, item["id"], result)
    if item["locked"]:  # you edited this file by hand: keep your tags/category
        result["category"] = item["category"] or result["category"]
        result["tags"] = list(item["tags"] or [])
    # Locked files keep any details you entered; only blanks are filled.
    sets = ", ".join(f"{f}=coalesce({f}, %s)" if item["locked"] else f"{f}=%s" for f in DETAIL_FIELDS)
    conn.execute(f"UPDATE items SET summary=%s, category=%s, tags=%s, embedding=%s::vector, {sets}, read_by=%s, status='done', error=NULL, updated_at=now() WHERE id=%s",
                 (result["summary"], result["category"], result["tags"], str(vec) if vec else None,
                  *[result.get(f) for f in DETAIL_FIELDS], "ai" if a or (label and had_ai) else "rules", item["id"]))
    seen = {**item, **{f: result.get(f) for f in ("doc_date", "correspondent", "doc_type", "title")}}
    if tidy.wanted(seen) and tidy.is_junk(organize.with_ending(result.get("suggested_name") or item["name"], item["name"])):
        result["suggested_name"] = tidy.tidy_name(seen) or ""     # a move keeps a tidy name too
    if not organize.propose(conn, item, result):
        tidy.propose(conn, seen)
    conn.execute("UPDATE items SET tidy_checked = true WHERE id = %s", (item["id"],))


def embed_older(conn, n: int = 20) -> int:
    """Files read before search by meaning was turned on."""
    if not (meaning.ready() and config.MEANING_SEARCH):
        return 0
    rows = conn.execute(f"""SELECT id, name, title, summary, correspondent, tags, left(text_content, 2000) AS t {meaning.TODO}
                            ORDER BY mtime DESC NULLS LAST LIMIT %s""", (list(tidy.KINDS), n)).fetchall()
    for r in rows:
        v = meaning.vector(" ".join(filter(None, [r["title"], r["name"], r["summary"], r["correspondent"], " ".join(r["tags"] or []), r["t"]])))
        conn.execute("UPDATE items SET embedding = %s::vector WHERE id = %s", (str(v), r["id"]))
    return len(rows)
