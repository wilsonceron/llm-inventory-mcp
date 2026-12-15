from unittest.mock import patch
from uuid import uuid4

import inventory_core as core
from tests.support import ADMIN, OP, NAME, InventoryCase


class MovementTests(InventoryCase):
    def test_entry_and_duplicate(self):
        args = dict(item_id=1, name=NAME, quantity=3, request_id=str(uuid4()))
        self.complete(core.add_stock, **args)
        self.assertEqual(core.add_stock(self.session, ADMIN, **args)["code"], "DUPLICATE_REQUEST")
        self.assertEqual(self.balance(), 13)

    def test_unknown_and_inactive(self):
        for email in ["", "unknown@example.invalid", "inactive@example.invalid"]:
            result = core.check_stock(self.session, email)
            self.assertEqual(result["code"], "ACCESS_DENIED")

    def test_operator_permissions(self):
        args = self.args(origin="STOCK")
        self.assertEqual(core.write_off(self.session, OP, **args)["code"], "ACCESS_DENIED")
        self.assertEqual(core.check_stock(self.session, OP)["status"], "success")
        self.assertEqual(self.balance(), 10)

    def test_negative_stock_and_invalid_quantities(self):
        for qty in [-1, 0, 11]:
            args = self.args(destination_department="Demo")
            args["quantity"] = qty
            self.assertEqual(core.remove_stock(self.session, ADMIN, **args)["status"], "error")
        self.assertEqual(self.balance(), 10)

    def test_fuzzy_never_selects_for_write(self):
        args = self.args(origin="STOCK")
        args["query"] = "memory ddr4 8gb"
        self.assertEqual(core.write_off(self.session, ADMIN, **args)["code"], "INVALID_ITEM")

    def test_confirmation_binding_expiry_and_reuse(self):
        args = self.args(destination_department="Demo")
        def send(email=ADMIN, **extra):
            return core.remove_stock(self.session, email, **(args | extra))
        self.assertEqual(send(confirm=True)["code"], "INVALID_CONFIRMATION")
        with patch("confirmation.monotonic", return_value=0):
            key = send()["preview_id"]
        confirm = dict(confirm=True, preview_id=key)
        with patch("confirmation.monotonic", return_value=299):
            for result in (send(OP, **confirm), send(quantity=1, **confirm),
                           send(request_id=str(uuid4()), **confirm)):
                self.assertEqual(result["code"], "INVALID_CONFIRMATION")
        with patch("confirmation.monotonic", return_value=300):
            self.assertEqual(send(**confirm)["code"], "INVALID_CONFIRMATION")
        self.assertEqual(self.balance(), 10)
        confirm["preview_id"] = send()["preview_id"]
        self.assertEqual(send(**confirm)["status"], "success")
        self.assertEqual(send(**confirm)["status"], "error")
        self.assertEqual(self.balance(), 8)

    def test_write_off(self):
        self.complete(core.write_off, **self.args(origin="STOCK"))
        self.assertEqual(self.balance(), 8)
        self.assertEqual(core.list_write_offs(self.session, ADMIN)["total_write_offs"], 1)

    def test_distributed_write_off(self):
        self.complete(core.remove_stock, **self.args(destination_department="Demo"))
        self.complete(core.write_off, **self.args(origin="DISTRIBUTED"))
        self.assertEqual(self.balance(), 8)
        self.assertEqual(core.return_stock(self.session, ADMIN, **self.args())["status"], "error")

    def test_return_and_history(self):
        self.complete(core.remove_stock, **self.args(destination_department="Demo"))
        self.complete(core.return_stock, **self.args(department_or_person="Demo"))
        self.assertEqual(self.balance(), 10)
        history = core.list_movements(self.session, ADMIN, include_settled=True)
        self.assertEqual(history["total_records"], 2)

    def test_stale_preview(self):
        args = self.args(origin="STOCK")
        key = core.write_off(self.session, ADMIN, **args)["preview_id"]
        self.db.execute("UPDATE items SET quantity=9 WHERE id=1")
        self.db.commit()
        result = core.write_off(self.session, ADMIN, **args, confirm=True, preview_id=key)
        self.assertEqual(result["code"], "INVALID_CONFIRMATION")
        self.assertEqual(self.balance(), 9)

    def test_audit_failure_rolls_back(self):
        self.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON inventory_events
            WHEN NEW.result='SUCCESS' BEGIN SELECT RAISE(ABORT,'synthetic-marker'); END""")
        args = self.args(origin="STOCK")
        key = core.write_off(self.session, ADMIN, **args)["preview_id"]
        result = core.write_off(self.session, ADMIN, **args, confirm=True, preview_id=key)
        self.assertEqual(result["code"], "INTERNAL_ERROR")
        self.assertNotIn("synthetic-marker", str(result))
        self.assertEqual(self.balance(), 10)
        for table in ["write_offs", "requests"]:
            self.assertEqual(self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT result FROM inventory_events").fetchone()[0], "FAILURE")

    def test_ambiguous_return(self):
        for dest in ["Demo A", "Demo B"]:
            self.complete(core.remove_stock, **self.args(destination_department=dest))
        result = core.return_stock(self.session, ADMIN, **self.args())
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(self.balance(), 6)

    def test_concurrent_confirmation(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from confirmation import review
        from tool_errors import BusinessError

        plan = {"quantity": 1}
        key = review(1, plan, False, None)["preview_id"]
        barrier = Barrier(8)

        def confirm(_):
            barrier.wait(timeout=5)
            try:
                review(1, plan, True, key)
                return True
            except BusinessError as exc:
                self.assertEqual(exc.args[0], "INVALID_CONFIRMATION")
                return False

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(confirm, range(8))), 1)
