"""A tiny thread safe SQLite helper.

Every thread gets its own connection (``sqlite3`` connections are not safe to
share), rows come back as :class:`pyforum.utils.Record` objects so templates
can use ``row.title``, and :meth:`Database.transaction` supports nesting.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager

from .utils import Record

__all__ = ["Database"]


class Database:
    def __init__(self, path: str = ":memory:", timeout: float = 10.0, pragmas=None):
        self.path = path
        self.timeout = timeout
        self._local = threading.local()
        if path == ":memory:":
            # Shared cache keeps one in-memory database alive across the
            # per-thread connections created below.
            self._dsn = "file:pyforum_memory?mode=memory&cache=shared"
            self._uri = True
        else:
            self._dsn = path
            self._uri = path.startswith("file:")
        self.pragmas = dict(pragmas or {})
        # Create the first connection eagerly so an in-memory database is
        # not garbage collected before other threads connect.
        _ = self.connection

    @property
    def connection(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                self._dsn,
                timeout=self.timeout,
                uri=self._uri,
                isolation_level=None,  # explicit BEGIN/COMMIT, no autocommit surprises
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            for key, value in self.pragmas.items():
                conn.execute(f"PRAGMA {key} = {value}")
            self._local.conn = conn
        return conn

    # -- queries -----------------------------------------------------------
    def execute(self, sql: str, params=()) -> sqlite3.Cursor:
        return self.connection.execute(sql, params)

    def executemany(self, sql: str, seq_of_params) -> sqlite3.Cursor:
        return self.connection.executemany(sql, seq_of_params)

    def executescript(self, script: str) -> None:
        self.connection.executescript(script)

    def query(self, sql: str, params=()):
        return [Record(row) for row in self.connection.execute(sql, params)]

    def query_one(self, sql: str, params=()):
        row = self.connection.execute(sql, params).fetchone()
        return Record(row) if row is not None else None

    def scalar(self, sql: str, params=(), default=None):
        row = self.connection.execute(sql, params).fetchone()
        if row is None:
            return default
        return row[0]

    def insert(self, sql: str, params=()) -> int:
        return int(self.connection.execute(sql, params).lastrowid)

    def update(self, sql: str, params=()) -> int:
        return int(self.connection.execute(sql, params).rowcount)

    # -- transactions ------------------------------------------------------
    @contextmanager
    def transaction(self):
        """Run the block atomically; nested calls reuse the outer transaction."""
        conn = self.connection
        depth = getattr(self._local, "depth", 0)
        self._local.depth = depth + 1
        if depth == 0:
            conn.execute("BEGIN")
        try:
            yield conn
        except BaseException:
            self._local.depth = depth
            if depth == 0:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise
        else:
            self._local.depth = depth
            if depth == 0:
                conn.execute("COMMIT")

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False
