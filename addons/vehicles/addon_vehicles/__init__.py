"""Vehicles: registration, insurance and inspection dates, a service log, mileage and reminders."""
from pathlib import Path

from onenas.addons import Addon

from . import vehicles

ADDON = Addon(
    id="vehicles",
    routers=[vehicles.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["vehicle_reminders", "vehicle_service", "vehicles"],
    read=[r"/api/vehicles(/\d+(/find)?)?$"],
    edit=[r"/api/vehicles(/\d+(/service|/reminders)?)?$", r"/api/vehicle-(service|reminders)/\d+$"],
    hooks={"coming_up": vehicles.coming_up},
)
