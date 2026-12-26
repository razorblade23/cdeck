"""Recipes, read from data/recipes.json."""

import json
from pathlib import Path

RECIPES = Path(__file__).parent.parent / "data" / "recipes.json"


def load():
    return json.loads(RECIPES.read_text())


def time_text(minutes):
    return f"{minutes} min"


def heading(recipe):
    """The line above a recipe: its name, servings and cooking time."""
    return f"{recipe['name']}, serves {recipe['servings']}, {time_text(recipe['minutes'])}"
