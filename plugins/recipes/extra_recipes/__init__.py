"""Recipes: read from documents and photos, searchable, with a week's meal plan and shopping list."""
from pathlib import Path

from onenas.extras import Extra

from . import recipes

EXTRA = Extra(
    id="recipes",
    routers=[recipes.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["meal_plan", "recipes"],
    read=[r"/api/recipes(/\d+)?$", r"/api/meal-plan$"],
    edit=[r"/api/recipes(/\d+|/scan)?$", r"/api/meal-plan$"],
    hooks={"worker": recipes.scan},
)
