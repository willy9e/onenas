"""Summaries, tags, filing suggestions and embeddings via Ollama (on the NAS or another computer)."""
import base64
import json
import logging
import os

import requests

from . import automations, config, organize, rules, tasks, tidy

log = logging.getLogger("onenas.ai")


class OllamaDown(Exception):
    pass


def _post(path, payload, timeout=600):
    if not (config.OLLAMA_URL or "").strip():
        raise OllamaDown("no AI address set")      # AI not set up: search falls back to keywords
    try:
        r = requests.post(f"{config.OLLAMA_URL}{path}", json=payload, timeout=timeout)
    except (requests.ConnectionError, requests.Timeout, requests.exceptions.InvalidURL,
            requests.exceptions.MissingSchema, requests.exceptions.InvalidSchema) as e:
        raise OllamaDown(str(e)) from e
    r.raise_for_status()
    return r.json()


def embed(text, kind="document"):
    """kind is 'document' when indexing, 'query' when searching."""
    if config.EMBED_MODEL.startswith("nomic-embed-text"):
        # nomic expects task prefixes for good retrieval quality
        text = ("search_query: " if kind == "query" else "search_document: ") + text
    data = _post("/api/embed", {"model": config.EMBED_MODEL, "input": text[:8000],
                                "keep_alive": config.OLLAMA_KEEP_ALIVE}, timeout=120)
    return data["embeddings"][0]


def system_prompt():
    return ("You organize files on a home NAS. About the owner and their files: "
            + (config.ABOUT or "a household with personal and work documents.") + " Reply with JSON only.")


def build_prompt(item, folders):
    excerpt = (item.get("text_content") or "")[: config.AI_CONTEXT_CHARS]
    meta = json.dumps(item.get("meta") or {}, default=str)[:1500]
    folder_list = "\n".join(folders) if folders else "(none)"
    return f"""Classify this file.

Current path: {item['path']}
File name: {item['name']}
Size: {item.get('size')} bytes
Metadata: {meta}
Text excerpt:
\"\"\"
{excerpt or '(no text extracted)'}
\"\"\"

Existing folders on the NAS:
{folder_list}

Return JSON with these keys:
- "summary": 1-2 sentences describing what the file is.
- "title": a short human title, e.g. "Electric bill - March 2026" or "Lease - 123 Main St".
- "doc_type": one of {json.dumps(config.DOC_TYPES)}.
- "correspondent": who the document is from (company or person), or "" if unclear.
- "amount": the main total/amount due as a number (no currency sign), or null.
- "doc_date": the document's own date as YYYY-MM-DD, or null.
- "expires": the date something ends or is due as YYYY-MM-DD (lease end, policy expiration,
  payment due date, warranty end, renewal date), or null if none is stated.
- "category": one of {json.dumps(config.CATEGORIES)}.
- "tags": 3-8 short lowercase tags (people, properties, addresses, companies, years, doc type).
- "suggested_folder": the best existing folder from the list above. If none fits, a new
  subfolder path beneath the closest existing folder. Relative path, no leading slash.
- "suggested_name": a clear file name keeping the original extension. Keep the original
  name if it is already clear. Prefix with YYYY-MM-DD when the document has a clear date.
- "confidence": 0 to 1, how sure you are the file belongs in suggested_folder.
- "reason": one short sentence explaining the suggestion.
Only use dates and amounts that actually appear in the text. Never guess them.
"""


def _chat_opts():
    return {**({"think": False} if not config.OLLAMA_THINK else {}), "keep_alive": config.OLLAMA_KEEP_ALIVE}


def classify(item, folders):
    data = _post(
        "/api/chat",
        {
            "model": config.OLLAMA_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt()},
                {"role": "user", "content": build_prompt(item, folders)},
            ],
            "format": "json",
            "stream": False,
            **_chat_opts(),
            "options": {"temperature": 0.1, "num_ctx": 8192},
        },
    )
    return parse_result(data["message"]["content"])


def _date(v):
    from datetime import date
    try:
        d = date.fromisoformat(str(v)[:10])
        return d.isoformat() if 1990 <= d.year <= 2100 else None
    except (TypeError, ValueError):
        return None


def _amount(v):
    if v in (None, ""):
        return None
    try:
        a = float(str(v).replace("$", "").replace(",", "").strip())
        return round(a, 2) if abs(a) < 1e11 else None
    except ValueError:
        return None


def parse_result(raw):
    try:
        out = json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        out = json.loads(raw[start : end + 1]) if start >= 0 else {}
    tags = out.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    category = out.get("category")
    if category not in config.CATEGORIES:
        category = "Other" if "Other" in config.CATEGORIES else None
    doc_type: str | None = str(out.get("doc_type") or "").lower().strip()
    if doc_type not in config.DOC_TYPES:
        doc_type = "other" if doc_type else None
    try:
        confidence = max(0.0, min(1.0, float(out.get("confidence", 0))))
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "summary": (out.get("summary") or "").strip()[:1000] or None,
        "title": (str(out.get("title") or "")).strip()[:160] or None,
        "doc_type": doc_type,
        "correspondent": (str(out.get("correspondent") or "")).strip()[:100] or None,
        "amount": _amount(out.get("amount")),
        "doc_date": _date(out.get("doc_date")),
        "expires": _date(out.get("expires")),
        "category": category,
        "tags": [str(t).lower().strip()[:40] for t in tags if str(t).strip()][:8],
        "suggested_folder": (out.get("suggested_folder") or "").strip(),
        "suggested_name": (out.get("suggested_name") or "").strip(),
        "confidence": confidence,
        "reason": (out.get("reason") or "").strip()[:300],
    }


# ---------------------------------------------------------------- vision OCR
VISION_PROMPT = """Transcribe all the text in this image exactly as written, top to bottom.
Keep numbers, dates, names and amounts exact. Use line breaks like the original.
Output only the text, nothing else. If there is no readable text, output nothing."""


def _page_images(path, ext, pages=3):
    """JPEG bytes for up to `pages` pages (PDF) or the image itself, max 1600px."""
    import io
    import subprocess
    import tempfile

    from PIL import Image, ImageOps
    out = []
    if ext == ".pdf":
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["pdftoppm", "-jpeg", "-r", "150", "-scale-to", "1600", "-f", "1", "-l", str(pages),
                            path, os.path.join(td, "p")], check=True, timeout=120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
        im.thumbnail((1600, 1600))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=85)
        out.append(buf.getvalue())
    return out


def vision_read(path, ext):
    texts = []
    for img in _page_images(path, ext):
        data = _post("/api/chat", {
            "model": config.vision_model(),
            "messages": [{"role": "user", "content": VISION_PROMPT, "images": [base64.b64encode(img).decode()]}],
            "stream": False, **_chat_opts(), "options": {"temperature": 0, "num_ctx": 8192},
        }, timeout=600)
        t = (data.get("message") or {}).get("content", "").strip()
        if t:
            texts.append(t)
    return "\n\n".join(texts).replace("\x00", "")[: config.MAX_TEXT_CHARS] or None


def needs_vision(item):
    if item.get("ocr_source") == "vision":
        return False
    if item.get("vision_requested"):
        return item.get("kind") in ("pdf", "image")
    if config.VISION_MODE == "off":
        return False
    return item.get("kind") in ("pdf", "image") and len((item.get("text_content") or "").strip()) < 80


DETAIL_FIELDS = ("title", "doc_type", "correspondent", "amount", "doc_date", "expires")


def process_batch(conn, folders, limit=5):
    """Tag a few items. Returns count processed; raises OllamaDown if Ollama is unreachable."""
    rows = conn.execute(
        "SELECT id, path, name, ext, kind, size, text_content, meta, locked, category, tags, "
        "ocr_source, vision_requested FROM items "
        "WHERE status = 'extracted' ORDER BY vision_requested DESC, mtime DESC NULLS LAST LIMIT %s",
        (limit,),
    ).fetchall()
    for item in rows:
        tasks.note(item["path"])
        try:
            if needs_vision(item):
                text = vision_read(os.path.join(config.DATA_ROOT, item["path"]), item["ext"] or "")
                if text and len(text) > len(item.get("text_content") or ""):
                    item["text_content"] = text
                conn.execute("UPDATE items SET text_content=%s, ocr_source='vision', vision_requested=false "
                             "WHERE id=%s", (item["text_content"], item["id"]))
            result = classify(item, folders)
            rule = rules.first_match(conn, item)
            if rule:
                result = rules.apply_result(rule, result)
            result = automations.after_ai(conn, item["id"], result)
            if item["locked"]:  # you edited this file by hand: keep your tags/category
                result["category"] = item["category"] or result["category"]
                result["tags"] = list(item["tags"] or [])
            emb_text = " ".join(
                filter(None, [result.get("title"), item["name"], result["summary"], result.get("correspondent"),
                              " ".join(result["tags"]), (item.get("text_content") or "")[:2000]])
            )
            vector = embed(emb_text)
            # Locked files keep any details you entered; the AI only fills blanks.
            keep = item["locked"]
            sets = ", ".join(f"{f}=coalesce({f}, %s)" if keep else f"{f}=%s" for f in DETAIL_FIELDS)
            conn.execute(
                f"UPDATE items SET summary=%s, category=%s, tags=%s, embedding=%s::vector, {sets}, "
                "status='done', error=NULL, updated_at=now() WHERE id=%s",
                (result["summary"], result["category"], result["tags"], str(vector),
                 *[result.get(f) for f in DETAIL_FIELDS], item["id"]),
            )
            seen = {**item, **{f: result.get(f) for f in ("doc_date", "correspondent", "doc_type", "title")}}
            if tidy.wanted(seen) and tidy.is_junk(result.get("suggested_name") or item["name"]):
                result["suggested_name"] = tidy.tidy_name(seen) or ""     # a move keeps a tidy name too
            if not organize.propose(conn, item, result):
                tidy.propose(conn, seen)
            conn.execute("UPDATE items SET tidy_checked = true WHERE id = %s", (item["id"],))
        except OllamaDown:
            raise
        except Exception as e:
            log.warning("ai failed for %s: %s", item["path"], e)
            conn.execute(
                "UPDATE items SET status='error', error=%s, vision_requested=false, updated_at=now() WHERE id=%s",
                (f"ai: {e}"[:1000], item["id"]),
            )
    return len(rows)
