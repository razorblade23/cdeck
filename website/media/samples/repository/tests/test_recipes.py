import unittest

from server.recipes import heading, load, time_text


class RecipesTest(unittest.TestCase):
    def test_loads_every_recipe(self):
        self.assertEqual(len(load()), 3)

    def test_time_in_minutes(self):
        self.assertEqual(time_text(25), "25 min")

    def test_heading(self):
        recipe = {"name": "Pancakes", "servings": 2, "minutes": 20}
        self.assertEqual(heading(recipe), "Pancakes, serves 2, 20 min")


if __name__ == "__main__":
    unittest.main()
