"""SQLite helpers."""

import sqlite3
from pathlib import Path

REPORTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    contact TEXT,
    context TEXT,
    status TEXT NOT NULL DEFAULT 'open'
)
"""


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    conn.isolation_level = None  # explicit transactions only
    return conn


def ensure_reports_table(conn: sqlite3.Connection) -> None:
    conn.execute(REPORTS_SCHEMA)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS reports_created_at ON reports (created_at)"
    )
