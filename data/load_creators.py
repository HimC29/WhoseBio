"""Load creators.csv into whosebio.db (SQLite).

Safe to re-run: rows are matched on (handle, platform) and updated.
`approved` and `used_on` are never touched on update, so your manual
choices survive a reload.

Usage:  python load_creators.py [creators.csv] [whosebio.db]
"""

import csv
import sqlite3
import sys
from datetime import UTC, datetime

csv_path = sys.argv[1] if len(sys.argv) > 1 else "creators.csv"
db_path = sys.argv[2] if len(sys.argv) > 2 else "whosebio.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS creators (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    handle         TEXT NOT NULL,
    platform       TEXT NOT NULL,
    display_name   TEXT NOT NULL,
    bio            TEXT NOT NULL,
    follower_count INTEGER,
    verified       INTEGER NOT NULL DEFAULT 0,
    niche          TEXT,
    aliases        TEXT,              -- separated by |
    approved       INTEGER NOT NULL DEFAULT 1,
    used_on        TEXT,              -- date it was the daily puzzle
    scraped_at     TEXT,
    UNIQUE (handle, platform)
);
"""

UPSERT = """
INSERT INTO creators
    (handle, platform, display_name, bio, follower_count, verified, niche, aliases, scraped_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (handle, platform) DO UPDATE SET
    display_name   = excluded.display_name,
    bio            = excluded.bio,
    follower_count = excluded.follower_count,
    verified       = excluded.verified,
    niche          = excluded.niche,
    aliases        = excluded.aliases,
    scraped_at     = excluded.scraped_at;
"""


def to_bool(v):
    return 1 if str(v).strip().lower() in ("true", "yes", "1") else 0


def to_int(v):
    v = str(v).strip().replace(",", "")
    return int(v) if v else None


now = datetime.now(UTC).isoformat(timespec="seconds")
conn = sqlite3.connect(db_path)
conn.executescript(SCHEMA)

count = 0
with open(csv_path, newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        conn.execute(
            UPSERT,
            (
                r["handle"].strip().lower(),
                r["platform"].strip().lower(),
                r["display_name"].strip(),
                r["bio"],
                to_int(r["follower_count"]),
                to_bool(r["verified"]),
                r["niche"].strip().lower() or None,
                r["aliases"].strip() or None,
                now,
            ),
        )
        count += 1

conn.commit()
conn.close()
print(f"Loaded {count} creators into {db_path}")
