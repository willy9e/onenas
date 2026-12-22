"""Emergency binder: who to call, where things are, accounts (where their sign-ins are kept, never
the passwords), insurance, medical and wishes, with the key documents; pulls in Family & pets and
Home when they're there. Printable, and saved as a folder to share. The owner's only."""
from pathlib import Path

from onenas.addons import Addon

from . import binder

ADDON = Addon(
    id="binder",
    routers=[binder.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["binder_entries"],
)
