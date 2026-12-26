"""Gives every ingredient in data/recipes.json a unit. One without gets "piece"."""

import json
from pathlib import Path

FILE = Path(__file__).parent.parent / "data" / "recipes.json"

recipes = json.loads(FILE.read_text())
added = 0
for recipe in recipes:
    for item in recipe["ingredients"]:
        if "unit" not in item:
            item["unit"] = "piece"
            added += 1
FILE.write_text(json.dumps(recipes, indent=2) + "\n")
print(f"{added} ingredients got a unit.")
