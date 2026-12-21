"""Taxes: each year's tax documents gathered into one list and one zip, with what came last year
but not yet this year. With the Rentals extra, each property's year is added too."""
from onenas.extras import Extra

from . import taxes

EXTRA = Extra(
    id="taxes",
    routers=[taxes.router],
    read=[r"/api/taxes/\d+(/zip)?$"],
)
