"""Quantity boundaries for synthetic inventory, independent of MCP coercion."""

import ast
from pathlib import Path
from uuid import uuid4

import inventory_core as core
from tests.support import ADMIN, NAME, InventoryCase

MAX_INT = 2_147_483_647


class QuantityTests(InventoryCase):
    def test_strict_mcp_annotations(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "server.py").read_text())
        annotations = {
            fn.name: ast.unparse(arg.annotation)
            for fn in tree.body if isinstance(fn, ast.FunctionDef)
            for arg in fn.args.args if arg.arg == "quantity"
        }
        writes = ("add_stock", "remove_stock", "write_off", "return_stock")
        self.assertEqual(annotations, dict.fromkeys(writes, "StrictInt"))

    def test_invalid_quantities_before_preview_and_confirmation(self):
        self.complete(core.remove_stock, **self.args(destination_department="Demo"))
        for tool, fields in [
            (core.add_stock, {"name": NAME}),
            (core.remove_stock, {"query": NAME, "destination_department": "Demo"}),
            (core.write_off, {"query": NAME, "origin": "STOCK"}),
            (core.write_off, {"query": NAME, "origin": "DISTRIBUTED"}),
            (core.return_stock, {"query": NAME}),
        ]:
            args = dict(item_id=1, request_id=str(uuid4()), **fields)
            preview = tool(self.session, ADMIN, quantity=1, **args)
            for value in (True, False, 1.5, 1.0, "1", None, 0, -1, MAX_INT + 1):
                for confirm in (False, True):
                    with self.subTest(tool=tool.__name__, fields=fields, value=value, confirm=confirm):
                        result = tool(self.session, ADMIN, quantity=value, confirm=confirm,
                                      preview_id=preview["preview_id"] if confirm else None, **args)
                        self.assertEqual(result.get("code"), "INVALID_QUANTITY")
        self.assertEqual(self.balance(), 8)
        for table in ("requests", "movements"):
            self.assertEqual(self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM write_offs").fetchone()[0], 0)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM inventory_events WHERE result='REJECTED'"
        ).fetchone()[0], 90)

    def test_entry_overflow_and_exact_limit(self):
        args = dict(item_id=1, name=NAME, request_id=str(uuid4()))
        result = core.add_stock(self.session, ADMIN, quantity=MAX_INT - 9, **args)
        self.assertEqual(result.get("code"), "BALANCE_OVERFLOW")
        self.assertEqual(self.balance(), 10)
        self.complete(core.add_stock, quantity=MAX_INT - 10, **args)
        self.assertEqual(self.balance(), MAX_INT)

    def test_return_overflow_keeps_distribution(self):
        self.complete(core.remove_stock, **self.args(destination_department="Demo"))
        self.db.execute("UPDATE items SET quantity=? WHERE id=1", (MAX_INT - 1,))
        self.db.commit()
        result = core.return_stock(self.session, ADMIN, **self.args())
        self.assertEqual(result.get("code"), "BALANCE_OVERFLOW")
        self.assertEqual(self.db.execute("SELECT settled_quantity FROM movements").fetchone()[0], 0)
        self.complete(core.return_stock, **(self.args() | {"quantity": 1}))
        self.assertEqual(self.balance(), MAX_INT)

    def test_maximum_quantity_audited(self):
        self.complete(core.add_stock, request_id=str(uuid4()), item_id=3,
                      name="Cable USB", quantity=MAX_INT)
        row = self.db.execute("SELECT result, quantity FROM inventory_events").fetchone()
        self.assertEqual(tuple(row), ("SUCCESS", MAX_INT))
