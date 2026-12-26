"""Coming up: what's due, ending or worth remembering, from documents, reminders and add-ons."""

from fastapi import APIRouter, Query

from . import accounts, db, sensitive

router = APIRouter()


@router.get("/api/deadlines")
def deadlines(days: int = Query(120, ge=0, le=3650), past: int = Query(60, ge=0, le=3650)):
    """Dated things from documents, home inventory warranties and leases (see expiry.py)."""
    from . import expiry
    with db.connect() as c:
        rows = accounts.visible(expiry.upcoming(c, days, past))      # an add-on's entries have path ""
        # A row shows its file's picture, so the page has to be told which ones are marked sensitive, to blur
        # those. An account that hides them isn't told of them here either.
        ids = [r["id"] for r in rows if r.get("id")]
        marked = {r["id"] for r in c.execute("SELECT id FROM items WHERE id = ANY(%s) AND sensitive", (ids,))}
    if sensitive.hiding():
        return [r for r in rows if r.get("id") not in marked]
    return [{**r, "sensitive": True} if r.get("id") in marked else r for r in rows]
