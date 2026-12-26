"""Filing rules (match on name, folder or text), applied before/over the AI's guess.

A rule matches a file by name, path, extracted text or any of them, using
'contains' (case-insensitive), 'regex' (case-insensitive) or 'ext'
(comma-separated extensions). A match can set the category, add tags and
send the file to a target folder via the review queue.
"""
import re
import time
from typing import Any

from . import organize

FIELDS = ("any", "name", "path", "text")
MAX_PATTERN = 200
# A repeated group that itself repeats, like (a+)+ or (.*)*: these can take forever on long text
_NESTED = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*(?:[+*]|\{\d*,)")
TYPES = ("contains", "regex", "ext")

_cache: dict[str, Any] = {"at": 0.0, "rules": []}


def load(conn, max_age=30):
    if time.time() - _cache["at"] > max_age:
        _cache["rules"] = conn.execute(
            "SELECT * FROM rules WHERE enabled ORDER BY priority, id").fetchall()
        _cache["at"] = time.time()
    return _cache["rules"]


def invalidate():
    _cache["at"] = 0.0


def one_at_a_time(conn):
    """In a transaction that looks for a rule and stores it if it isn't there. The same request can come twice: its
    first answer got lost, or the button was clicked twice. The second waits here, and then finds the first one's
    rule. (Not an index that allows each rule once: a NAS that has two alike by now couldn't make it.)"""
    conn.execute("LOCK TABLE rules IN SHARE ROW EXCLUSIVE MODE")


def validate(rule):
    if rule.get("field") not in FIELDS:
        raise ValueError("field must be one of " + ", ".join(FIELDS))
    if rule.get("match_type") not in TYPES:
        raise ValueError("match_type must be one of " + ", ".join(TYPES))
    if not (rule.get("pattern") or "").strip():
        raise ValueError("pattern is required")
    if len(rule["pattern"]) > MAX_PATTERN:
        raise ValueError(f"pattern is too long (at most {MAX_PATTERN} characters)")
    if rule["match_type"] == "regex":
        try:
            re.compile(rule["pattern"])
        except re.error as e:
            raise ValueError(f"bad regex: {e}")
        if _NESTED.search(rule["pattern"]):
            raise ValueError("that regex repeats a group that already repeats, like (a+)+, which can take "
                             "forever on long files. Simplify it")
    if rule.get("target_folder") and not organize.safe_rel(rule["target_folder"], exact=True):
        raise ValueError("target folder must be a relative path inside the share")


def _exts(pattern):
    return {("." + e.strip().lstrip(".").lower()) for e in pattern.split(",") if e.strip()}


def matches(rule, item):
    if rule["match_type"] == "ext":
        return (item.get("ext") or "") in _exts(rule["pattern"])
    f = rule["field"]
    hay = []
    if f in ("name", "any"):
        hay.append(item.get("name") or "")
    if f in ("path", "any"):
        hay.append(item.get("path") or "")
    if f in ("text", "any"):
        hay.append((item.get("text_content") or "")[:200000])
    text = "\n".join(hay)
    if rule["match_type"] == "regex":
        return re.search(rule["pattern"], text, re.IGNORECASE) is not None
    return rule["pattern"].lower() in text.lower()


def first_match(conn, item):
    for r in load(conn):
        try:
            if matches(r, item):
                return r
        except re.error:
            continue
    return None


def _like(s):
    return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def sql_where(rule):
    """WHERE fragment selecting the same items `matches` would."""
    p = rule["pattern"]
    if rule["match_type"] == "ext":
        return "ext = ANY(%s)", [list(_exts(p))]
    cols = {"name": ["name"], "path": ["path"], "text": ["text_content"],
            "any": ["name", "path", "text_content"]}[rule["field"]]
    if rule["match_type"] == "regex":
        return "(" + " OR ".join(f"{c} ~* %s" for c in cols) + ")", [p] * len(cols)
    return "(" + " OR ".join(f"{c} ILIKE %s" for c in cols) + ")", [_like(p)] * len(cols)


def apply_result(rule, result):
    """Merge a rule into an AI result dict (category, tags, folder)."""
    if rule.get("set_category"):
        result["category"] = rule["set_category"]
    tags = list(result.get("tags") or [])
    for t in rule.get("add_tags") or []:
        if t not in tags:
            tags.append(t)
    result["tags"] = tags[:12]
    if rule.get("target_folder"):
        result["suggested_folder"], result["by_rule"] = rule["target_folder"], True
        result["suggested_name"] = ""          # keep the file's own name
        result["confidence"] = 1.0
        result["reason"] = f"Rule: {rule['name']}"
    return result


def apply_now(conn, rule, limit=20000):
    """Apply one rule to every indexed file it matches. Returns counts."""
    where, params = sql_where(rule)
    rows = conn.execute(
        f"SELECT id, path, name, ext, locked FROM items WHERE {where} LIMIT %s",
        [*params, limit]).fetchall()
    updated = suggested = 0
    for it in rows:
        if not it["locked"]:
            conn.execute(
                "UPDATE items SET category = coalesce(%s, category), "
                "tags = (SELECT array(SELECT DISTINCT unnest(tags || %s::text[]))), "
                "updated_at = now() WHERE id = %s",
                (rule.get("set_category") or None, list(rule.get("add_tags") or []), it["id"]))
            updated += 1
        if rule.get("target_folder"):
            res = apply_result(rule, {"tags": [], "confidence": 1.0})
            if organize.propose(conn, it, res):
                suggested += 1
    return {"matched": len(rows), "updated": updated, "suggested": suggested}
