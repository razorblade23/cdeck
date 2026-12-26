import unittest

from server.lists import shopping_list


class ShoppingListTest(unittest.TestCase):
    def test_adds_up_the_same_ingredient(self):
        soup = {"ingredients": [{"name": "leek", "amount": 2}]}
        pie = {"ingredients": [{"name": "leek", "amount": 3}, {"name": "egg", "amount": 4}]}
        self.assertEqual(shopping_list([soup, pie]), {"leek": 5, "egg": 4})


if __name__ == "__main__":
    unittest.main()
