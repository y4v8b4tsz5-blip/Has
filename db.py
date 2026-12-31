"""تخزين دائم في SQLite: المستخدمون والمحادثات والنقاط والسجلات."""

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    points INTEGER NOT NULL DEFAULT 0,
    is_admin INTEGER NOT NULL DEFAULT 0,
    banned INTEGER NOT NULL DEFAULT 0,
    muted_until REAL NOT NULL DEFAULT 0,
    vip_until REAL NOT NULL DEFAULT 0,
    language TEXT NOT NULL DEFAULT 'العربية',
    memory INTEGER NOT NULL DEFAULT 1,
    wheel_day TEXT NOT NULL DEFAULT '',
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    user_id INTEGER, day TEXT, kind TEXT, count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day, kind)
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY, chat_id INTEGER, user_id INTEGER, role TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, chat_id INTEGER, user_id INTEGER, name TEXT, kind TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY, chat_id INTEGER, user_id INTEGER, text TEXT, ts REAL,
    open INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS daily_chats (chat_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS daily_winners (chat_id INTEGER, day TEXT, user_id INTEGER, PRIMARY KEY (chat_id, day));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Database:
    def __init__(self):
        default = "/data" if os.path.isdir("/data") else "data"
        self.directory = Path(os.getenv("DATA_DIR", default))
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.depth = 0
        self.conn = sqlite3.connect(self.directory / "bot.db", check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock, self.conn:
            self.conn.executescript(SCHEMA)

    def run(self, sql, *args):
        with self.lock:
            if self.depth:
                return self.conn.execute(sql, args)
            with self.conn:
                return self.conn.execute(sql, args)

    @contextmanager
    def transaction(self):
        with self.lock:
            self.depth += 1
            try:
                if self.depth > 1:
                    yield
                else:
                    with self.conn:
                        yield
            finally:
                self.depth -= 1

    def all(self, sql, *args):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def one(self, sql, *args):
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    # --- المستخدمون ---
    def touch(self, user_id, name):
        now = time.time()
        self.run(
            "INSERT INTO users (id, name, first_seen, last_seen) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name = excluded.name, last_seen = excluded.last_seen",
            user_id, name, now, now,
        )

    def user(self, user_id):
        row = self.one("SELECT * FROM users WHERE id = ?", user_id)
        if row is None:
            self.touch(user_id, str(user_id))
            row = self.one("SELECT * FROM users WHERE id = ?", user_id)
        return row

    def set_user(self, user_id, column, value):
        # اسم العمود يأتي من الكود فقط، وليس من المستخدم
        self.user(user_id)
        self.run(f"UPDATE users SET {column} = ? WHERE id = ?", value, user_id)

    def add_points(self, user_id, points):
        self.user(user_id)
        self.run("UPDATE users SET points = points + ? WHERE id = ?", points, user_id)

    # --- الاستخدام والإحصائيات ---
    def used(self, user_id, kind):
        row = self.one(
            "SELECT count FROM usage WHERE user_id = ? AND day = ? AND kind = ?",
            user_id, today(), kind,
        )
        return row["count"] if row else 0

    def count(self, user_id, kind):
        self.run(
            "INSERT INTO usage (user_id, day, kind, count) VALUES (?, ?, ?, 1) "
            "ON CONFLICT(user_id, day, kind) DO UPDATE SET count = count + 1",
            user_id, today(), kind,
        )

    # --- ذاكرة المحادثة ---
    def history(self, chat_id, user_id, limit=12):
        rows = self.all(
            "SELECT role, text FROM history WHERE chat_id = ? AND user_id = ? ORDER BY id DESC LIMIT ?",
            chat_id, user_id, limit,
        )
        return rows[::-1]

    def remember(self, chat_id, user_id, question, answer):
        for role, text in (("user", question), ("model", answer)):
            self.run(
                "INSERT INTO history (chat_id, user_id, role, text) VALUES (?, ?, ?, ?)",
                chat_id, user_id, role, text,
            )
        self.run(
            "DELETE FROM history WHERE chat_id = ? AND user_id = ? AND id NOT IN "
            "(SELECT id FROM history WHERE chat_id = ? AND user_id = ? ORDER BY id DESC LIMIT 40)",
            chat_id, user_id, chat_id, user_id,
        )

    def forget(self, user_id):
        self.run("DELETE FROM history WHERE user_id = ?", user_id)

    # --- إعدادات عامة ---
    def setting(self, key, default=""):
        row = self.one("SELECT value FROM settings WHERE key = ?", key)
        return row["value"] if row else default

    def set_setting(self, key, value):
        self.run("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", key, value)

    # --- النسخ الاحتياطي ---
    def backup(self, keep=7):
        folder = self.directory / "backups"
        folder.mkdir(exist_ok=True)
        path = folder / f"bot-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.db"
        target = sqlite3.connect(path)
        try:
            with self.lock:
                self.conn.backup(target)
        finally:
            target.close()
        for old in sorted(folder.glob("bot-*.db"))[:-keep]:
            old.unlink()
        return path
