"""Tests for the SQLite helper."""

import os
import tempfile
import threading
import unittest

from pyforum.db import Database
from pyforum.utils import undefined

SCHEMA = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    karma INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL
);
"""


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "test.db")
        self.db = Database(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)


class QueryTests(DatabaseTestCase):
    def test_insert_and_query(self):
        user_id = self.db.insert("INSERT INTO users (name) VALUES (?)", ("cline",))
        self.assertIsInstance(user_id, int)
        row = self.db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
        self.assertEqual(row["name"], "cline")
        self.assertEqual(row.name, "cline")
        self.assertEqual(row.karma, 0)

    def test_missing_column_is_undefined(self):
        self.db.insert("INSERT INTO users (name) VALUES (?)", ("a",))
        row = self.db.query_one("SELECT * FROM users")
        self.assertIs(row.nope, undefined)
        self.assertFalse(row.nope)

    def test_query_returns_list_of_records(self):
        self.db.executemany("INSERT INTO users (name) VALUES (?)", [("a",), ("b",)])
        rows = self.db.query("SELECT name FROM users ORDER BY name")
        self.assertEqual([row.name for row in rows], ["a", "b"])

    def test_query_one_without_rows(self):
        self.assertIsNone(self.db.query_one("SELECT * FROM users WHERE id = 1"))

    def test_scalar_and_default(self):
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM users"), 0)
        self.assertEqual(self.db.scalar("SELECT name FROM users WHERE id = 1", default="none"), "none")

    def test_update_rowcount(self):
        self.db.insert("INSERT INTO users (name) VALUES (?)", ("a",))
        self.assertEqual(self.db.update("UPDATE users SET karma = karma + 1", ()), 1)

    def test_unique_constraint_raises(self):
        self.db.insert("INSERT INTO users (name) VALUES (?)", ("dup",))
        with self.assertRaises(Exception):
            self.db.insert("INSERT INTO users (name) VALUES (?)", ("dup",))

    def test_foreign_keys_are_enforced(self):
        with self.assertRaises(Exception):
            self.db.insert("INSERT INTO posts (user_id, title) VALUES (?, ?)", (999, "orphan"))


class TransactionTests(DatabaseTestCase):
    def test_commit(self):
        with self.db.transaction() as conn:
            conn.execute("INSERT INTO users (name) VALUES ('kept')")
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM users"), 1)

    def test_rollback_on_error(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction() as conn:
                conn.execute("INSERT INTO users (name) VALUES ('gone')")
                raise RuntimeError("boom")
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM users"), 0)

    def test_nested_transaction_uses_outer_scope(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction() as conn:
                conn.execute("INSERT INTO users (name) VALUES ('outer')")
                with self.db.transaction() as inner:
                    inner.execute("INSERT INTO users (name) VALUES ('inner')")
                raise RuntimeError("boom")
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM users"), 0)

    def test_nested_transaction_commits_together(self):
        with self.db.transaction() as conn:
            conn.execute("INSERT INTO users (name) VALUES ('a')")
            with self.db.transaction() as inner:
                inner.execute("INSERT INTO users (name) VALUES ('b')")
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM users"), 2)


class ThreadingTests(DatabaseTestCase):
    def test_other_threads_see_committed_rows(self):
        self.db.insert("INSERT INTO users (name) VALUES (?)", ("shared",))
        seen = {}

        def worker():
            worker_db = Database(self.path)
            try:
                seen["count"] = worker_db.scalar("SELECT COUNT(*) FROM users")
                seen["name"] = worker_db.scalar("SELECT name FROM users")
            finally:
                worker_db.close()

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        self.assertEqual(seen["count"], 1)
        self.assertEqual(seen["name"], "shared")

    def test_close_is_idempotent(self):
        self.db.close()
        self.db.close()
        self.assertEqual(self.db.scalar("SELECT COUNT(*) FROM users"), 0)


if __name__ == "__main__":
    unittest.main()
