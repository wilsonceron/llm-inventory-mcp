"""Synthetic SQLite fixture. Derive column names from the MySQL DDL only."""

import re
import sqlite3
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import inventory_core as core
from tool_errors import BusinessError

ADMIN = "admin@example.invalid"
OP = "operator@example.invalid"
NAME = "Mémory DDR4 8GB"


class Session:
    def __init__(self, db):
        self.execute = db.execute
        self.rollback = db.rollback
        self.commit = db.commit

    def close(self):
        # Keep the in-memory database alive until test cleanup.
        pass

    def reserve_request(self, params):
        try:
            self.execute("INSERT INTO requests (user_id, request_id) "
                         "VALUES (:user_id, :request_id)", params)
        except sqlite3.IntegrityError:
            raise BusinessError("DUPLICATE_REQUEST") from None


class InventoryCase(TestCase):
    def setUp(self):
        self.enterContext(patch("confirmation._pending", {}))
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        ddl = (Path(__file__).resolve().parents[1] / "database/setup_database.sql").read_text()
        for table, body in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\) ENGINE", ddl, re.S):
            columns = re.findall(r"^    ([a-z_]+) ", body, re.M)
            fields = {"id": "id INTEGER PRIMARY KEY", "settled_quantity": "settled_quantity DEFAULT 0"}
            db.execute(f"CREATE TABLE {table} (" + ", ".join(fields.get(c, c) for c in columns) + ")")
        db.execute("CREATE UNIQUE INDEX request_key ON requests(user_id, request_id)")
        db.executemany("INSERT INTO users(id,email,role,active) VALUES (?,?,?,?)", [
            (1, ADMIN, "admin", 1), (2, OP, "operator", 1),
            (3, "inactive@example.invalid", "admin", 0)])
        db.executemany("INSERT INTO items(id,name,category,brand,quantity,active) VALUES (?,?,?,?,?,?)", [
            (1, NAME, "Parts", "Example", 10, 1),
            (2, "Mémory DDR4 18GB", "Parts", None, 4, 1),
            (3, "Cable USB", "Cables", None, 0, 1),
            (4, "Inactive", "Parts", None, 10, 0)])
        db.commit()

    def session(self):
        return Session(self.db)

    def balance(self):
        return self.db.execute("SELECT quantity FROM items WHERE id=1").fetchone()[0]

    def args(self, **extra):
        return dict(item_id=1, query=NAME, quantity=2, request_id=str(uuid4()), **extra)

    def complete(self, tool, **args):
        before = self.db.total_changes
        preview = tool(self.session, ADMIN, **args)
        self.assertEqual(preview["status"], "preview", preview)
        self.assertEqual(self.db.total_changes, before)
        result = tool(self.session, ADMIN, **args, confirm=True, preview_id=preview["preview_id"])
        self.assertEqual(result["status"], "success", result)
        return result
