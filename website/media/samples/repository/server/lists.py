"""The shopping list that comes from recipes."""


def shopping_list(recipes):
    """Every ingredient of the recipes once, with the amounts added up, as {name: amount}."""
    needed = {}
    for recipe in recipes:
        for item in recipe["ingredients"]:
            needed[item["name"]] = needed.get(item["name"], 0) + item["amount"]
    return needed
