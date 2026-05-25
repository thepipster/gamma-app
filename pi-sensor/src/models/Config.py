import os
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
from utils.Database import Database


class Config:

    setup: bool = False

    def __init__(self):
        if not Config.setup:
            Config.setup = True
            Database.conn.execute("""
                CREATE TABLE IF NOT EXISTS config (
                    key   TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)
            Database.conn.commit()

    @classmethod
    def get(cls, key: str) -> str | None:
        cursor = Database.conn.execute(
            "SELECT value FROM config WHERE key = ?", (key,)
        )
        row = cursor.fetchone()
        return row[0] if row else None

    @classmethod
    def set(cls, key: str, value: str):
        Database.conn.execute(
            "INSERT INTO config (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        Database.conn.commit()
