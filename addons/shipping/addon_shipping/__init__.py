"""Shipping: packages sent and received, tracking, and an address book from the labels."""
from pathlib import Path

from onenas.addons import Addon

from . import packages

ADDON = Addon(
    id="shipping",
    routers=[packages.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["ship_marks", "ship_added"],
)
