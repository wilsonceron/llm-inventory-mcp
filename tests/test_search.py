from unittest import TestCase

import inventory_core as core
from catalog_search import search
from tests.support import ADMIN, InventoryCase


class CatalogTests(InventoryCase):
    def ids(self, query, zeros=False):
        result = core.check_stock(self.session, ADMIN, query, zeros)
        self.assertEqual(result["status"], "success")
        return sorted(item["id"] for item in result["items"])

    def test_accents_and_case(self):
        for query in ["memory", "MÉMORY", "me\u0301mory"]:
            self.assertEqual(self.ids(query), [1, 2])

    def test_typo(self):
        self.assertEqual(self.ids("memroy 8GB"), [1])

    def test_units(self):
        for query in ["8 gb", "8 gigas", "8giga", "8GB"]:
            self.assertEqual(self.ids(query), [1])

    def test_model_and_capacity(self):
        self.assertEqual(self.ids("ddr5"), [])
        self.assertEqual(self.ids("18gb"), [2])
        self.assertEqual(self.ids("80gb"), [])

    def test_compact_name_and_numeric_token(self):
        self.assertEqual(self.ids("memoryddr4-8gb"), [1])
        self.assertEqual(self.ids("memory 8"), [1])
        self.assertEqual(self.ids("memory 1"), [])

    def test_category_and_brand(self):
        self.assertEqual(self.ids("parts example"), [1])

    def test_no_match(self):
        for query in ["router", "de", "---", "%", "x"]:
            self.assertEqual(self.ids(query), [])

    def test_inactive_and_empty_stock(self):
        self.assertEqual(self.ids(""), [1, 2])
        self.assertEqual(self.ids("", True), [1, 2, 3])
        self.assertEqual(self.ids("cable-usb", True), [3])


class RankingTests(TestCase):
    def test_exact_priority_and_order(self):
        items = [dict(id=i, name=n, category="", brand=None) for i, n in
                 enumerate(["Keyboard Z", "Keyboard A", "Keyboard"])]
        self.assertEqual(search(items, "keyboard"), [items[2]])
        self.assertEqual(search(items[:2], "keybord"), [items[1], items[0]])
