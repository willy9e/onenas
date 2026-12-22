"""Family & pets: each person's IDs, medical, vaccine, school and insurance documents, and each pet's vet records, with a printable summary."""
from pathlib import Path

from onenas.addons import Addon

from . import family

ADDON = Addon(
    id="family",
    routers=[family.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["family_records", "family_people"],
    hooks={"coming_up": family.coming_up},
)
