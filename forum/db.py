"""Database schema and demo data for the pyforum demo forum."""

from __future__ import annotations

import os

from pyforum.db import Database
from pyforum.security import hash_password
from pyforum.utils import now_ts

__all__ = ["SCHEMA", "open_database", "init_db", "seed_demo"]

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS boards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    locked INTEGER NOT NULL DEFAULT 0,
    views INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_topics_board ON topics(board_id, pinned DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_topics_updated ON topics(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_replies_topic ON replies(topic_id, created_at);
"""


def open_database(path: str) -> Database:
    """Open (and create if needed) the SQLite database at ``path``."""
    if path != ":memory:":
        folder = os.path.dirname(os.path.abspath(path))
        if folder:
            os.makedirs(folder, exist_ok=True)
    return Database(path)


def init_db(db: Database, seed: bool = True) -> Database:
    """Create the tables and, on a fresh database, the demo accounts.

    Boards are not seeded: the community starts empty and signed-in users
    create the boards they need.
    """
    db.executescript(SCHEMA)
    if seed and db.scalar("SELECT COUNT(*) FROM users", default=0) == 0:
        seed_demo(db)
    return db


def seed_demo(db: Database) -> None:
    """Insert the two demo accounts.

    The forum itself starts empty: no boards, topics or replies are created,
    because boards are meant to be opened by the community.
    """
    now = now_ts()
    day = 86400

    with db.transaction():
        db.insert(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 1, ?)",
            ("admin", hash_password("admin123"), now - 30 * day),
        )
        db.insert(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 0, ?)",
            ("demo", hash_password("demo1234"), now - 20 * day),
        )
