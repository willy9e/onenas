"""One file: its details and edits, opening it, its thumbnail, reading it again; and the inbox."""
import os
import time

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from .. import accounts, config, db, delivery, intake, mail, organize, prefs, reading, sensitive, shipping, thumbs
from .common import ITEM_COLS, _ids, _like_prefix, _live_pairs, conn

router = APIRouter()

@router.get("/api/items/{item_id}")
def item(item_id: int):
    with conn() as c:
        row = c.execute(
            f"SELECT {ITEM_COLS}, meta, error, mime, ocr_state, ocr_error, pdf_lock, left(text_content, 8000) AS text_preview, "
            "length(text_content) AS text_len FROM items WHERE id=%s", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404)
        accounts.check_path(row["path"])
        sensitive.check_details(c, item_id)
        row["copies"] = []
        if row["hash"] and row["size"]:      # not for an empty file: they all have the same in them, and aren't each other's copies (Duplicates counts none either)
            sc, sp = accounts.scope_sql()
            row["copies"] = c.execute(
                f"SELECT id, path FROM items WHERE hash=%s AND id<>%s {sc}{sensitive.sql()} LIMIT 10",
                (row["hash"], item_id, *sp)).fetchall()
        # The newest only: once that one's original is back, one from before is of another scan that had this name
        row["conversion"] = c.execute(
            "SELECT id, path, original, at FROM (SELECT * FROM conversions WHERE item_id=%s ORDER BY id DESC LIMIT 1) newest WHERE restored_at IS NULL",
            (item_id,)).fetchone()
        # Its original is kept under the folder the file was in then, which may be a private one: `path` says whose that is, also
        # when the account has another name since (accounts._past_follows). Only the owner puts it back.
        if row["conversion"] and not accounts.in_view(c, row["conversion"].pop("path")):
            row["conversion"] = None
        sc, sp = accounts.view_sql(c, "from_path", "to_path")      # it may point into someone else's private folder
        row["suggestion"] = c.execute(
            f"SELECT id, to_path FROM suggestions WHERE item_id=%s AND status='pending'{sc}",
            (item_id, *sp)).fetchone()
        _live_pairs(c, [row])
        # The file as it is now counts as one, also when that one isn't kept (not yet, or it isn't a document: the binder's
        # page). The web app lists them from two on.
        row["versions"] = c.execute("SELECT count(*) + (count(*) > 0 AND NOT coalesce(bool_or(hash = %s), false))::int AS n "
                                    "FROM file_versions WHERE item_id = %s", (row["hash"], item_id)).fetchone()["n"]
        row["shipping"] = shipping.shown((row["meta"] or {}).pop("shipping", None))
        if row["shipping"]:
            row["shipping"]["direction"] = shipping.direction(row["shipping"], shipping.mine(prefs.effective(c)))
        row["damaged"] = bool(c.execute("SELECT 1 FROM integrity_issues WHERE item_id = %s AND resolved IS NULL", (item_id,)).fetchone())
    row["has_thumb"] = thumbs.can_thumb(row)
    return row


@router.patch("/api/items/{item_id}")
def edit_item(item_id: int, body: dict = Body(...)):
    sets, params = [], []
    if "category" in body:
        cat = body["category"] or None
        if cat and cat not in config.CATEGORIES:
            raise HTTPException(400, "unknown category")
        sets.append("category=%s"); params.append(cat)
    if "tags" in body:
        tags = sorted({str(t).strip().lower()[:40] for t in body["tags"] if str(t).strip()})
        sets.append("tags=%s"); params.append(tags)
    if "summary" in body:
        sets.append("summary=%s"); params.append((body["summary"] or "")[:1000] or None)
    for f in ("title", "correspondent"):
        if f in body:
            sets.append(f"{f}=%s"); params.append((str(body[f] or "")).strip()[:160] or None)
    if "doc_type" in body:
        dt = body["doc_type"] or None
        if dt and dt not in config.DOC_TYPES:
            raise HTTPException(400, "unknown document type")
        sets.append("doc_type=%s"); params.append(dt)
    if "amount" in body:
        a = reading.as_amount(body["amount"])
        if body["amount"] not in (None, "") and a is None:
            raise HTTPException(400, "amount must be a number")
        sets.append("amount=%s"); params.append(a)
    for f in ("doc_date", "expires"):
        if f in body:
            d = reading.as_date(body[f]) if body[f] else None
            if body[f] and not d:
                raise HTTPException(400, f"{f} must be a date (YYYY-MM-DD)")
            sets.append(f"{f}=%s"); params.append(d)
    if not sets:
        raise HTTPException(400, "nothing to change")
    with conn() as c:
        # The checks come before the change: each statement is saved as it runs, so a refusal after it undoes nothing
        row = c.execute("SELECT path FROM items WHERE id=%s", (item_id,)).fetchone()
        if not row:
            raise HTTPException(404)
        accounts.check_path(row["path"])
        accounts.need("organize", row["path"])
        sensitive.check_details(c, item_id)
        c.execute(f"UPDATE items SET {', '.join(sets)}, locked=true, updated_at=now() WHERE id=%s",
                  [*params, item_id])
    return item(item_id)


@router.post("/api/items/bulk")
def bulk_edit(body: dict = Body(...)):
    ids = _ids(body, "ids")
    if not ids:
        raise HTTPException(400, "no ids")
    add = [str(t).strip().lower()[:40] for t in body.get("add_tags") or [] if str(t).strip()]
    remove = [str(t).strip().lower() for t in body.get("remove_tags") or [] if str(t).strip()]
    cat = body.get("category") or None
    if cat and cat not in config.CATEGORIES:
        raise HTTPException(400, "unknown category")          # before the tags are saved, not after
    with conn() as c:
        at = {r["id"]: r["path"] for r in c.execute("SELECT id, path FROM items WHERE id = ANY(%s)", (accounts.seen(c, ids),))}
        ids = [i for i, path in at.items() if accounts.may("organize", path)]
        if at and not ids:
            accounts.need("organize", *at.values())
        if add or remove:
            c.execute("UPDATE items SET tags = (SELECT coalesce(array_agg(DISTINCT t ORDER BY t), '{}') "
                      "FROM unnest(tags || %s::text[]) t WHERE NOT t = ANY(%s::text[])), "
                      "locked=true, updated_at=now() WHERE id = ANY(%s)", (add, remove, ids))
        if "category" in body:
            c.execute("UPDATE items SET category=%s, locked=true, updated_at=now() WHERE id = ANY(%s)",
                      (cat, ids))
    return {"updated": len(ids)}


@router.post("/api/items/{item_id}/vision")
def request_vision(item_id: int):
    with conn() as c:
        row = c.execute("SELECT kind, ext, pdf_lock FROM items WHERE id=%s", (item_id,)).fetchone()
        if not row or row["kind"] not in ("pdf", "image"):
            raise HTTPException(400, "Only PDFs and images on the NAS can be read with vision")
        if (row.get("ext") or "") in config.RAW_EXT:
            raise HTTPException(400, "RAW photos aren't documents, so they aren't read with vision")
        if row["pdf_lock"]:
            raise HTTPException(409, "This PDF needs a password, so the AI can't look at it")
        c.execute("UPDATE items SET vision_requested=true, ocr_source=NULL, status='extracted' WHERE id=%s", (item_id,))
    return {"ok": True}


@router.post("/api/items/{item_id}/searchable")
def request_searchable(item_id: int):
    with conn() as c:
        row = c.execute("SELECT ext FROM items WHERE id=%s", (item_id,)).fetchone()
        if not row or row["ext"] != ".pdf":
            raise HTTPException(400, "Only PDFs on the NAS can be made searchable")
        c.execute("UPDATE items SET ocr_state='queued', ocr_error=NULL WHERE id=%s", (item_id,))
    return {"ok": True}


@router.post("/api/searchable/all")
def searchable_all():
    """Queue every PDF not checked yet. The intake container skips the ones that already have text."""
    with conn() as c:
        n = c.execute("UPDATE items SET ocr_state='queued' WHERE ext='.pdf' AND ocr_state IS NULL "
                      "AND path NOT LIKE '\\_%%'").rowcount
    return {"queued": n}


@router.post("/api/conversions/{cid}/restore")
def restore_conversion(cid: int):
    with conn() as c:
        try:
            final = intake.restore(c, cid)
        except (organize.MoveError, OSError) as e:
            raise HTTPException(409, str(e))
    return {"ok": True, "path": final}


@router.get("/api/intake")
def intake_status():
    with conn() as c:
        st = {k: db.get_state(c, k) for k in ("intake_alive", "mail_last")}
        st["mail_error"] = mail.problem(c, accounts.runs_it())         # which emails can't be read is said to the owner alone
        own, op = accounts.scope_items()
        q = {r["ocr_state"]: r["n"] for r in c.execute(
            f"{own}SELECT ocr_state, count(*) AS n FROM items WHERE ocr_state IS NOT NULL GROUP BY 1", op)}
        unchecked = c.execute(f"{own}SELECT count(*) AS n FROM items WHERE ext='.pdf' "
                              "AND ocr_state IS NULL", op).fetchone()["n"]
        # who wrote to the owner and what about is the owner's alone, as the connection to the mailbox is
        recent = c.execute("SELECT sender, subject, files, at FROM mail_imports ORDER BY at DESC LIMIT 8").fetchall() if accounts.runs_it() else []
        mail_total = c.execute("SELECT count(*) AS n, coalesce(sum(jsonb_array_length(files)),0) AS files "
                               "FROM mail_imports").fetchone()
        # Why the ones that couldn't be made searchable couldn't. A locked PDF you've since typed the password of
        # has its words in the index, so it's no longer something that went wrong.
        failed = c.execute(f"""{own}SELECT id, name, path, pdf_lock AS lock, coalesce(ocr_error, '') AS why FROM items
                               WHERE ocr_state = 'failed' AND pdf_lock IS DISTINCT FROM 'open'
                               ORDER BY pdf_lock IS NULL, name, id LIMIT 200""", op).fetchall()
        inbox = intake.inbox_rel()
        waiting = c.execute(f"{own}SELECT count(*) AS n FROM items WHERE path LIKE %s",
                            (*op, _like_prefix(inbox))).fetchone()["n"] if inbox else 0
    alive = st["intake_alive"] and time.time() - int(st["intake_alive"]) < 120
    return {"online": bool(alive), "inbox": inbox, "in_inbox": waiting, "auto_file": config.AUTO_FILE,
            "mail_enabled": config.MAIL_ENABLED, "mail_last": st["mail_last"], "mail_error": st["mail_error"],
            "mail_recent": recent, "mail_emails": mail_total["n"], "mail_files": int(mail_total["files"]),
            "ocr": q, "ocr_failed": failed, "pdf_unchecked": unchecked}


@router.post("/api/mail/check")
def mail_check():
    with conn() as c:
        db.set_state(c, "mail_requested", "1")
    return {"ok": True}


@router.post("/api/reprocess")
def reprocess(body: dict = Body(default={})):
    """Queue files for another AI pass (e.g. to extract key details from older files)."""
    scope = body.get("scope", "missing_details")
    docs = "kind IN ('pdf','document','spreadsheet','presentation','email')"
    where = {"missing_details": f"status='done' AND doc_type IS NULL AND {docs}",
             "documents": f"status='done' AND {docs}",
             "uncategorized": "status='done' AND NOT locked AND doc_type = 'other'",
             "errors": "status='error'"}.get(scope)
    if not where:
        raise HTTPException(400, "unknown scope")
    with conn() as c:
        n = c.execute(f"UPDATE items SET status='extracted', error=NULL WHERE {where}").rowcount
    return {"queued": n}


# ---------------------------------------------------------------- files & previews
def _nas_file(item_id):
    with conn() as c:
        row = c.execute("SELECT path, name FROM items WHERE id=%s", (item_id,)).fetchone()
        if row:
            sensitive.check_item(c, item_id)
    if not row:
        raise HTTPException(404)
    accounts.check_path(row["path"])
    root = os.path.realpath(config.DATA_ROOT)
    full = os.path.realpath(os.path.join(root, row["path"]))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        raise HTTPException(404)
    return full, row["name"]


@router.get("/api/file/{item_id}")
def open_file(item_id: int, request: Request, download: bool = False):
    full, name = _nas_file(item_id)
    return delivery.file_reply(request, full, filename=name,
                               content_disposition_type="attachment" if download else delivery.shown(name),
                               headers={"X-Content-Type-Options": "nosniff"})


@router.get("/api/thumb/{item_id}")
def thumb(item_id: int, size: str = "", why: str = ""):
    with conn() as c:
        row = c.execute("SELECT id, path, ext, mtime, kind, title, sensitive, left(text_content, 6000) AS text FROM items WHERE id=%s",
                        (item_id,)).fetchone()
    if not row or (row["sensitive"] and sensitive.hiding()):
        raise HTTPException(404)
    accounts.check_path(row["path"])
    px = thumbs.LARGE if size == "large" else thumbs.SIZE
    out = thumbs.get(row, px)
    if not out:
        if why:     # what went wrong, for a person checking (the file's own name isn't in it)
            return JSONResponse({"thumbnail": False, "type_supported": thumbs.can_thumb(row), "why": thumbs.why(row, px)}, status_code=404)
        raise HTTPException(404)
    return FileResponse(out, media_type=thumbs.media_type(out), headers={"Cache-Control": "private, max-age=604800"})
