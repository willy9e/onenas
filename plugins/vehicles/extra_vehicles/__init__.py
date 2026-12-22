"""Vehicles: registration, insurance and inspection dates, a service log, mileage and reminders."""
from pathlib import Path

from onenas.extras import Extra

from . import vehicles

EXTRA = Extra(
    id="vehicles",
    routers=[vehicles.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["vehicle_reminders", "vehicle_service", "vehicles"],
    read=[r"/api/vehicles(/\d+(/find)?)?$"],
    edit=[r"/api/vehicles(/\d+(/service|/reminders)?)?$", r"/api/vehicle-(service|reminders)/\d+$"],
    hooks={"coming_up": vehicles.coming_up},
)
