"""Database schema and demo data for the pyforum demo forum."""

from __future__ import annotations

import os

from pyforum.db import Database
from pyforum.security import hash_password
from pyforum.utils import now_ts

__all__ = [
    "SCHEMA",
    "DEMO_BOARDS",
    "DEMO_TOPICS",
    "DEMO_REPLIES",
    "open_database",
    "init_db",
    "seed_demo",
]

# Starter boards that a fresh database is seeded with: (slug, name, description, position).
DEMO_BOARDS = (
    ("general", "咒术回战战力讨论", "68虎借过所有", 1),
    ("tech", "1000元以内配的电脑可以打瓦吗", "随便聊聊", 2),
    ("site", "理性讨论花生和瓜子哪个更权威", "花生借过瓜子", 3),
)

# Starter topics: (board slug, author, title, body).
DEMO_TOPICS = (
    (
        "general",
        "demo",
        "五条悟和两面宿傩，到底谁更强？",
        "无下限对开放领域，虚式茈对伏魔御厨子。\n从设定和实战表现看，大家怎么排？",
    ),
    (
        "tech",
        "admin",
        "1000 元预算，二手主机怎么配才能稳 60 帧？",
        "想给表弟配一台打瓦的机器，预算 1000 以内。\n求一套 1080p 低画质稳 60 帧的配置单。",
    ),
    (
        "tech",
        "demo",
        "核显能打瓦吗？5600G 够不够用？",
        "不想额外买显卡，5600G 的核显打瓦大概什么水平？",
    ),
    (
        "site",
        "admin",
        "花生和瓜子，到底谁才是零食界的权威？",
        "花生能下酒，瓜子能唠嗑。\n一个胜在百搭，一个胜在氛围，投票说说你站哪边。",
    ),
    (
        "site",
        "admin",
        "有没有人觉得瓜子壳太麻烦了？",
        "每次嗑瓜子都弄得一地壳，花生剥了就能吃，干净多了。",
    ),
)

# Starter replies: (index into DEMO_TOPICS, author, body).
DEMO_REPLIES = (
    (0, "admin", "宿傩的开放领域太克制无下限了，五条悟很吃亏。"),
    (0, "demo", "别忘了五条悟还有虚式茈，正面输出也不虚。"),
    (1, "demo", "E3 神教加 GTX 1650，这套性价比怎么样？"),
    (1, "admin", "1080p 低画质稳 60 帧没问题，内存记得上双通道。"),
    (2, "admin", "5600G 核显 1080p 低画质大概 60 帧，能玩。"),
    (3, "demo", "瓜子一嗑就停不下来，社交属性直接拉满。"),
)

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
    """Create the tables and, on a fresh database, the demo content.

    A fresh database gets two demo accounts, the three starter boards listed
    in :data:`DEMO_BOARDS`, and a few sample topics/replies that match each
    board. Signed-in users can keep opening boards and posting their own.
    """
    db.executescript(SCHEMA)
    if seed and db.scalar("SELECT COUNT(*) FROM users", default=0) == 0:
        seed_demo(db)
    return db


def seed_demo(db: Database) -> None:
    """Insert the demo accounts, boards, and matching sample discussions.

    The topics and replies are written to sit inside the board they belong
    to, so every starter board opens with on-topic content.
    """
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
        user_ids = {"admin": admin_id, "demo": demo_id}

        board_ids = {}
        for slug, name, description, position in DEMO_BOARDS:
            board_ids[slug] = db.insert(
                "INSERT INTO boards (slug, name, description, position) VALUES (?, ?, ?, ?)",
                (slug, name, description, position),
            )

        topic_ids = []
        total = len(DEMO_TOPICS)
        for index, (slug, username, title, body) in enumerate(DEMO_TOPICS):
            stamp = now - (total - index) * day
            topic_ids.append(
                db.insert(
                    "INSERT INTO topics (board_id, user_id, title, body, created_at,"
                    " updated_at, pinned, locked) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                    (board_ids[slug], user_ids[username], title, body, stamp, stamp),
                )
            )

        for index, (topic_index, username, body) in enumerate(DEMO_REPLIES):
            db.insert(
                "INSERT INTO replies (topic_id, user_id, body, created_at)"
                " VALUES (?, ?, ?, ?)",
                (topic_ids[topic_index], user_ids[username], body, now - day + index * 600),
            )
