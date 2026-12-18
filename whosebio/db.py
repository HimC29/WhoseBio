"""SQLite helpers."""

import sqlite3
from pathlib import Path


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    conn.isolation_level = None  # explicit transactions only
    return conn
