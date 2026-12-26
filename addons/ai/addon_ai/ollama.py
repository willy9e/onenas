"""What OneNAS asks the AI, through Ollama (in the add-on's own container, or on another computer):
summaries, details and a folder for each file, the text of hard scans, a line about a photo, and
whether one is sensitive. The core calls these by the "ai" hook and saves the answers (reading.py)."""
import base64
import json
import logging
import re
import time
from typing import Any

import requests
import urllib3

from onenas import config, doctypes, organize, reading

log = logging.getLogger("onenas.ai")

OllamaDown = reading.AIDown

# The most it may say, in tokens. Now and then a model starts repeating itself and never stops: one picture
# kept a Mac busy ten minutes at a time, over and over, with every file behind it waiting.
MOST = 1200                    # a file's details are about 250
MOST_PAGE = 2500               # a full page of small print is about 1,500
MOST_SENT = 8 << 20            # and in bytes, whatever it's asked: the list of a thousand models is half a megabyte


class Stuck(Exception):
    """This one file is too much for it; the AI itself is fine."""


def _keep() -> str:
    """How long the model stays in memory after the last file: briefly on the NAS itself, which needs it for other things."""
    from . import local
    return "3m" if config.OLLAMA_URL == local.URL else config.OLLAMA_KEEP_ALIVE


def within(seconds: float) -> dict[str, Any]:
    """`hooks` for a request to the AI's address: its answer is read piece by piece, and no longer than this. The time that
    requests itself goes by is only how long an address may be silent. One that never stops sending, a camera's live
    picture say, held up whoever asked for as long as it went on. What it had sent by then is no answer of Ollama's."""
    def read(r: requests.Response, *_args: Any, **_kw: Any) -> None:
        body, until = b"", time.monotonic() + seconds
        try:
            while piece := r.raw.read1(1 << 16, decode_content=True):
                body += piece
                if len(body) > MOST_SENT or time.monotonic() > until:
                    body = b""
                    r.close()
                    break
        except urllib3.exceptions.ReadTimeoutError as e:
            raise requests.ReadTimeout(e, request=r.request) from e
        except urllib3.exceptions.HTTPError as e:           # it hung up in the middle
            raise requests.ConnectionError(e, request=r.request) from e
        r._content = body                                   # where requests puts what it has read, so that r.json() and the rest go on from there
    return {"response": read}


def _said(r: requests.Response) -> dict[str, Any]:
    """What's in an answer of Ollama's, always an object. Nothing, for a page or anything else that another program sends."""
    try:
        said = r.json()
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def _another() -> str:
    return f"something answers at {config.OLLAMA_URL}, but not as Ollama does"


def _post(path, payload, timeout=600):
    if not (config.OLLAMA_URL or "").strip():
        raise OllamaDown("no AI address set")      # AI not set up: search falls back to keywords
    try:
        r = requests.post(f"{config.OLLAMA_URL}{path}", json=payload, timeout=(10, timeout), hooks=within(timeout))      # ten seconds to connect: a sleeping computer is found out at once
    except requests.ReadTimeout as e:
        if path == "/api/chat" and answers():
            raise Stuck(f"the AI didn't finish in {timeout // 60} minutes") from e
        raise OllamaDown(str(e)) from e
    except (requests.RequestException, ValueError) as e:       # nobody there, or it sends in circles. ValueError: an address that can't be one, http://192.168.1..20 say
        raise OllamaDown(str(e)) from e
    data = _said(r)
    if r.ok:
        ollamas = isinstance(data.get("message"), dict) or isinstance(data.get("embeddings"), list)
    else:
        ollamas = alive()                          # its own no (the model isn't there, or no memory) is about what was asked
    if not ollamas:                                # a router's page, say. The AI is away then, and the files wait for it: they failed one after another
        raise OllamaDown(_another())
    r.raise_for_status()
    return data


def there() -> bool | None:
    """Is Ollama there at all? None when nobody is, False when something else answers at its address: Ollama says its
    version. A few seconds at most, and nothing is loaded: asked every minute while it's away."""
    if not (config.OLLAMA_URL or "").strip():
        return None
    try:
        r = requests.get(f"{config.OLLAMA_URL}/api/version", timeout=(3, 5), hooks=within(8))
    except (requests.RequestException, ValueError):
        return None
    return r.ok and "version" in _said(r)


def alive() -> bool:
    return there() is True


def answers(timeout: int = 60) -> bool:
    """Does it answer a question, not only the door? One word, from the model that's used."""
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat", timeout=(5, timeout), hooks=within(timeout), json={
            "model": config.OLLAMA_MODEL, "stream": False, "think": False, "keep_alive": _keep(), "messages": [{"role": "user", "content": "Reply with the word ready."}],
            "options": {"num_ctx": 8192, "num_predict": 4, **_threads()}})
        return r.ok and isinstance(_said(r).get("message"), dict)
    except (requests.RequestException, ValueError):
        return False


def can_embed():
    """The small model on this NAS doesn't come with one for search: OneNAS's own (meaning.py) does that there."""
    from . import local
    return config.OLLAMA_URL != local.URL


def embed(text, kind="document"):
    """kind is 'document' when indexing, 'query' when searching."""
    if config.EMBED_MODEL.startswith("nomic-embed-text"):
        # nomic expects task prefixes for good retrieval quality
        text = ("search_query: " if kind == "query" else "search_document: ") + text
    data = _post("/api/embed", {"model": config.EMBED_MODEL, "input": text[:8000],
                                "keep_alive": _keep()}, timeout=120)
    return data["embeddings"][0]


def system_prompt():
    return ("You organize files on a home NAS. About the owner and their files: "
            + (config.ABOUT or "a household with personal and work documents.") + " Reply with JSON only.")


def build_prompt(item, folders):
    excerpt = (item.get("text_content") or "")[: config.AI_CONTEXT_CHARS]
    meta = json.dumps(item.get("meta") or {}, default=str)[:1500]
    folder_list = "\n".join(folders) if folders else "(none)"
    # The folders come first: they're the same for every file and most of the text, and a model that has just
    # read them for the last file goes on from there. What to answer stays last, where it's followed best
    # (all of it first got 50 of 54 of tests/ai's details right; this way 52, and 53 with nothing reused).
    # The document types are the same for every file too, so they come with the folders.
    return f"""Document types, and what belongs in each:
{doctypes.guide()}

Existing folders on the NAS:
{folder_list}

Classify this file.

Current path: {item['path']}
File name: {item['name']}
Size: {item.get('size')} bytes
Metadata: {meta}
Text excerpt:
\"\"\"
{excerpt or '(no text extracted)'}
\"\"\"

Return JSON with these keys:
- "summary": 1-2 sentences describing what the file is.
- "title": a short human title, e.g. "Electric bill - March 2026" or "Lease - 123 Main St".
- "doc_type": the one document type from the list at the start that fits best, exactly as written there.
  It's what the document is about, not its file format. Choose the most specific one that fits.
- "correspondent": who the document is from (company or person), or "" if unclear.
- "amount": the main total/amount due as a number (no currency sign), or null.
- "doc_date": the document's own date as YYYY-MM-DD, or null.
- "expires": the date something ends or is due as YYYY-MM-DD (lease end, policy expiration,
  payment due date, warranty end, renewal date), or null if none is stated.
- "category": one of {json.dumps(config.CATEGORIES)}.
- "tags": 3-8 short lowercase tags (people, properties, addresses, companies, years, doc type).
- "suggested_folder": the best of the existing folders listed at the start. If none fits, a new
  subfolder path beneath the closest existing folder. Relative path, no leading slash.
- "suggested_name": a clear file name keeping the original extension. Keep the original
  name if it is already clear. Prefix with YYYY-MM-DD when the document has a clear date.
- "confidence": 0 to 1, how sure you are the file belongs in suggested_folder.
- "reason": one short sentence explaining the suggestion.
Only use dates and amounts that actually appear in the text. Never guess them.
"""


def _threads() -> dict[str, int]:
    """How many of this NAS's processor threads the model gets, once that was measured (local.measure)."""
    from . import local
    return local.threads() if config.OLLAMA_URL == local.URL else {}


def before_reading(conn) -> None:
    """The core calls this in the worker before each handful of files."""
    from . import local
    if config.OLLAMA_URL == local.URL:
        local.measure(conn)


def _chat_opts():
    return {**({"think": False} if not config.OLLAMA_THINK else {}), "keep_alive": _keep()}


def filing_model() -> str:
    return getattr(config, "FILING_MODEL", "") or config.OLLAMA_MODEL


def classify(item, folders, model: str | None = None):
    data = _post(
        "/api/chat",
        {
            "model": model or filing_model(),
            "messages": [
                {"role": "system", "content": system_prompt()},
                {"role": "user", "content": build_prompt(item, folders)},
            ],
            "format": "json",
            "stream": False,
            **_chat_opts(),
            "options": {"temperature": 0.1, "num_ctx": 8192, "num_predict": MOST, **_threads()},
        },
    )
    return parse_result(data["message"]["content"])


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
    try:
        confidence = max(0.0, min(1.0, float(out.get("confidence", 0))))
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "summary": (out.get("summary") or "").strip()[:1000] or None,
        "title": (str(out.get("title") or "")).strip()[:160] or None,
        "doc_type": doctypes.named(out.get("doc_type")),
        "correspondent": (str(out.get("correspondent") or "")).strip()[:100] or None,
        "amount": reading.as_amount(out.get("amount")),
        "doc_date": reading.as_date(out.get("doc_date")),
        "expires": reading.as_date(out.get("expires")),
        "category": category,
        "tags": [str(t).lower().strip()[:40] for t in tags if str(t).strip()][:8],
        "suggested_folder": (out.get("suggested_folder") or "").strip(organize.ENDS),        # "Taxes/2024 /" too: the space is no part of its name
        "suggested_name": (out.get("suggested_name") or "").strip(),
        "confidence": confidence,
        "reason": (out.get("reason") or "").strip()[:300],
    }


# ---------------------------------------------------------------- vision OCR
VISION_PROMPT = """Transcribe all the text in this image exactly as written, top to bottom.
Keep numbers, dates, names and amounts exact. Use line breaks like the original.
Output only the text, nothing else. If there is no readable text, output nothing."""


def unrepeated(t: str) -> str:
    """What it said before it began repeating itself (all of it, when it was only long)."""
    m = re.search(r"(.{1,300}?)\1{7,}", t, re.S)
    return t[:m.end(1)].strip() if m else t


def vision_read(path, ext):
    texts = []
    for img in reading.page_images(path, ext):
        data = _post("/api/chat", {
            "model": config.vision_model(),
            "messages": [{"role": "user", "content": VISION_PROMPT, "images": [base64.b64encode(img).decode()]}],
            "stream": False, **_chat_opts(), "options": {"temperature": 0, "num_ctx": 8192, "num_predict": MOST_PAGE, **_threads()},
        }, timeout=600)
        t = (data.get("message") or {}).get("content", "").strip()
        if data.get("done_reason") == "length":
            t = unrepeated(t)
        if t:
            texts.append(t)
    return "\n\n".join(texts).replace("\x00", "")[: config.MAX_TEXT_CHARS] or None


# ---------------------------------------------------------------- photos
CAPTION_PROMPT = ("Describe this photo in one or two plain sentences so it can be found by searching later: "
                  "the main subject, setting, notable objects, any readable text or signs, and the kind of photo "
                  "(receipt, screenshot, document, property, landscape…). Don't guess who people are. No preamble.")

SENSITIVE_PROMPT = """Look at this image and answer with JSON only, no other text:
{"nudity": true or false, "sexual": true or false}
"nudity": exposed genitals, exposed buttocks, or exposed female nipples (not swimwear, underwear ads, or a baby in a bath).
"sexual": sexual activity or a clearly sexual pose.
Answer false when unsure."""


def _look(prompt, jpeg, **more):
    more["options"] = {"num_predict": 400, **more.get("options", {}), **_threads()}
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat", timeout=(10, 300), hooks=within(300), json={
            "model": config.vision_model(), "stream": False, "think": False, "keep_alive": _keep(), **more,
            "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(jpeg).decode()]}]})
    except ValueError as e:             # an address that can't be one, http://192.168.1..20 say: nobody's there, to whoever asked
        raise requests.ConnectionError(str(e)) from e
    r.raise_for_status()
    message = _said(r).get("message")
    if not isinstance(message, dict):       # another program's answer says nothing of the photo: it would have passed as harmless
        raise requests.ConnectionError(_another())
    return message.get("content") or ""


def caption(jpeg):
    return " ".join(_look(CAPTION_PROMPT, jpeg).split())[:600]


def sensitive(jpeg):
    """The model's own words, JSON if it did as asked (sensitive.parse in the core reads them)."""
    return _look(SENSITIVE_PROMPT, jpeg, format="json", options={"temperature": 0})
