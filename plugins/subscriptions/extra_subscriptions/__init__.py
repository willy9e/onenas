"""Subscriptions: recurring charges from documents and bank exports, with yearly cost, price rises and trials."""
from pathlib import Path

from onenas.extras import Extra

from . import subscriptions

EXTRA = Extra(
    id="subscriptions",
    routers=[subscriptions.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["subscription_marks"],
    hooks={"coming_up": subscriptions.coming_up},
)
