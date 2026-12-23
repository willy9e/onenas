"""Household: what you own (with receipts, photos, serial numbers and warranties, for an insurance claim)
and upkeep (the jobs that come round again). Warranties ending and upkeep due show in Coming up.
Until 0.23.1 its id was "inventory", the name it had before upkeep joined it; a NAS that has it under that
name is moved over at its next start (addons.RENAMED). Its tables and pages keep their names."""
from pathlib import Path

from onenas.addons import Addon

from . import inventory, upkeep

ADDON = Addon(
    id="household",
    routers=[inventory.router, upkeep.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["home_task_log", "home_tasks", "inventory"],
    read=[r"/api/inventory(/export\.csv|/claim\.zip|/from/\d+)?$", r"/api/upkeep(/\d+/log)?$"],
    edit=[r"/api/inventory(/\d+)?$", r"/api/upkeep(/\d+(/done)?)?$", r"/api/upkeep-log/\d+$"],
    hooks={"coming_up": lambda conn, days, past: inventory.coming_up(conn, days, past) + upkeep.coming_up(conn, days, past)},
)
