"""Rentals: rental properties, their units, leases and rent roll, bank transactions matched to
receipts, and each property's year by Schedule E line."""
from pathlib import Path

from onenas.addons import Addon

from . import bank, properties, schemas, units

ADDON = Addon(
    id="rentals",
    routers=[properties.router, units.router, bank.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["bank_accounts", "bank_payees", "bank_txns", "bank_files", "units", "properties"],
    read=[r"/api/properties(/\d+)?(/(export|report))?$", r"/api/properties/\d+/units$"],
    edit=[r"/api/properties/\d+/units(/find)?$", r"/api/units/\d+$"],
    activity=[("POST", r"^/api/properties$", "settings", "Added a property"),
              ("DELETE", r"^/api/properties/(\d+)$", "settings", "Deleted a property (#{0})"),
              ("GET", r"^/api/properties/(\d+)/export$", "download", "Exported a property's documents (#{0})")],
    routes=schemas.ROUTES,
    hooks={"coming_up": units.coming_up, "worker": bank.backfill,
           "tax_rentals": properties.tax_rentals, "tax_zip": properties.tax_zip},
)
