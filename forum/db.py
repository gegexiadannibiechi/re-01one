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
    """Create the tables and, on a fresh database, the demo content."""
    db.executescript(SCHEMA)
    if seed and db.scalar("SELECT COUNT(*) FROM users", default=0) == 0:
        seed_demo(db)
    return db


def seed_demo(db: Database) -> None:
    """Insert two users, three boards and a short conversation."""
    now = now_ts()
    day = 86400

    with db.transaction():
        admin_id = db.insert(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 1, ?)",
            ("admin", hash_password("admin123"), now - 30 * day),
        )
        demo_id = db.insert(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 0, ?)",
            ("demo", hash_password("demo1234"), now - 20 * day),
        )

        board_ids = {}
        for position, (slug, name, description) in enumerate(
            (
                ("general", "综合讨论", "随便聊聊，分享你的想法与问题。"),
                ("tech", "技术交流", "Python、Web 开发、数据库与工具链。"),
                ("site", "站务", "公告、反馈与社区规则。"),
            ),
            start=1,
        ):
            board_ids[slug] = db.insert(
                "INSERT INTO boards (slug, name, description, position) VALUES (?, ?, ?, ?)",
                (slug, name, description, position),
            )

        def add_topic(board_slug, user_id, title, body, age, pinned=0, locked=0):
            created = now - age
            return db.insert(
                "INSERT INTO topics (board_id, user_id, title, body, created_at, updated_at,"
                " pinned, locked, views) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (board_ids[board_slug], user_id, title, body, created, created, pinned, locked, 0),
            )

        welcome = add_topic(
            "site",
            admin_id,
            "欢迎来到 PyForum",
            "这是一个用纯 Python 标准库写成的论坛示例。\n\n"
            "注册一个账号，然后在版块里发帖试试吧。默认管理员账号是 admin / admin123，"
            "普通用户是 demo / demo1234。",
            9 * day,
            pinned=1,
        )
        standards = add_topic(
            "tech",
            admin_id,
            "为什么这个论坛只用标准库？",
            "没有 Flask，没有 SQLAlchemy，也没有 Jinja2。\n"
            "wsgiref 提供服务器，sqlite3 存数据，模板引擎大约 600 行。\n"
            "目标是把一个 Web 框架拆开看看，里面到底有什么。",
            6 * day,
        )
        devserver = add_topic(
            "tech",
            demo_id,
            "分享：用 wsgiref 跑一个开发服务器",
            "ThreadingMixIn 加 WSGIServer 就够用了，每个请求一个线程，"
            "调试时不用再装任何东西。",
            3 * day,
        )
        editors = add_topic(
            "general",
            demo_id,
            "大家平时用什么编辑器？",
            "我最近在 VS Code 和 Vim 之间来回切换，想听听大家的习惯。",
            2 * day,
        )
        rules = add_topic(
            "site",
            admin_id,
            "社区规则（试行）",
            "友善讨论，不发广告，提问前先搜索。",
            1 * day,
            locked=1,
        )

        replies = [
            (welcome, demo_id, "界面很清爽，注册来试试。", 8 * day),
            (standards, demo_id, "模板引擎是怎么做转义的？", 5 * day),
            (standards, admin_id, "默认全部转义，只有 Markup 或者 safe 过滤器才原样输出。", 5 * day - 3600),
            (devserver, admin_id, "再配合 --debug 打开模板自动重载就很顺手了。", 2 * day),
            (editors, admin_id, "VS Code，插件生态太强了。", 1 * day),
            (editors, demo_id, "看来我也该把配置整理一下了。", 20 * 3600),
        ]
        for topic_id, user_id, body, age in replies:
            created = now - age
            db.insert(
                "INSERT INTO replies (topic_id, user_id, body, created_at) VALUES (?, ?, ?, ?)",
                (topic_id, user_id, body, created),
            )
            db.execute("UPDATE topics SET updated_at = ? WHERE id = ?", (created, topic_id))
