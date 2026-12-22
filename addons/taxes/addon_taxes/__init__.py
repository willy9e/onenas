"""Taxes: each year's tax documents gathered into one list and one zip, with what came last year
but not yet this year. With the Rentals add-on, each property's year is added too."""
from onenas.addons import Addon

from . import taxes

ADDON = Addon(
    id="taxes",
    routers=[taxes.router],
    read=[r"/api/taxes/\d+(/zip)?$"],
)
