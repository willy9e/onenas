"""Home inventory: what you own, with receipts, photos, serial numbers and warranties, for an
insurance claim; warranties ending show in Coming up."""
from pathlib import Path

from onenas.extras import Extra

from . import inventory

EXTRA = Extra(
    id="inventory",
    routers=[inventory.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["inventory"],
    read=[r"/api/inventory(/export\.csv|/claim\.zip|/from/\d+)?$"],
    edit=[r"/api/inventory(/\d+)?$"],
    hooks={"coming_up": inventory.coming_up},
)
