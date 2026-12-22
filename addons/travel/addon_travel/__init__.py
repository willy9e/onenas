"""Travel: trips with their bookings (found among the documents and emails on the NAS), a passport
check for each traveler, and trip dates in Coming up."""
from pathlib import Path

from onenas.addons import Addon

from . import travel

ADDON = Addon(
    id="travel",
    routers=[travel.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["travel_bookings", "travel_trips"],
    read=[r"/api/trips(/\d+(/find)?)?$"],
    edit=[r"/api/trips(/\d+(/bookings)?)?$", r"/api/trip-bookings/\d+$"],
    hooks={"coming_up": travel.coming_up},
)
