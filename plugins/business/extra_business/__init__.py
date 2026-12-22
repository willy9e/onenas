"""Small business: clients, invoices, mileage, expenses and a Schedule C year."""
from pathlib import Path

from onenas.extras import Extra

from . import business

EXTRA = Extra(
    id="business",
    routers=[business.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["biz_mileage", "biz_invoices", "biz_clients"],
    hooks={"coming_up": business.coming_up},
)
