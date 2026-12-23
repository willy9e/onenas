"""Coming up: what's due, ending or worth remembering, from documents, reminders and add-ons.
(Asking questions of your files is the AI add-on's: addons/ai.)"""

from fastapi import APIRouter, Query

from . import accounts, db

router = APIRouter()


@router.get("/api/deadlines")
def deadlines(days: int = Query(120, ge=0, le=3650), past: int = Query(60, ge=0, le=3650)):
    """Dated things from documents, home inventory warranties and leases (see expiry.py)."""
    from . import expiry
    with db.connect() as c:
        return accounts.visible(expiry.upcoming(c, days, past))      # an add-on's entries have path ""
