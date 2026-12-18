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
from pathlib import Path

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
    (handle, platform, display_name, bio, follower_count, verified, niche,
     aliases, scraped_at)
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

REQUIRED_COLUMNS = {
    "handle",
    "platform",
    "display_name",
    "bio",
    "follower_count",
    "verified",
    "niche",
    "aliases",
}

# With fewer creators than this, the daily puzzle repeats within a month.
MIN_RECOMMENDED_ROSTER = 30


class CsvError(ValueError):
    """A row in the source CSV cannot be loaded."""


def to_bool(value, line):
    raw = str(value).strip().lower()
    if raw in ("true", "yes", "1"):
        return 1
    if raw in ("false", "no", "0"):
        return 0
    raise CsvError(f"line {line}: verified must be true or false, got {value!r}")


def to_int(value, line):
    raw = str(value).strip().replace(",", "")
    if not raw:
        return None
    try:
        number = int(raw)
    except ValueError:
        raise CsvError(
            f"line {line}: follower_count must be a whole number, got {value!r}"
        ) from None
    if number < 0:
        raise CsvError(f"line {line}: follower_count cannot be negative")
    return number


def required(row, column, line):
    value = (row.get(column) or "").strip()
    if not value:
        raise CsvError(f"line {line}: {column} is required")
    return value


def parse_row(row, line):
    handle = required(row, "handle", line).lower()
    platform = required(row, "platform", line).lower()
    display_name = required(row, "display_name", line)
    bio = row.get("bio") or ""
    if not bio.strip():
        raise CsvError(f"line {line}: bio is required")
    follower_count = to_int(row.get("follower_count", ""), line)
    verified = to_bool(row.get("verified", ""), line)
    niche = (row.get("niche") or "").strip().lower() or None
    aliases = (row.get("aliases") or "").strip() or None
    return (
        handle,
        platform,
        display_name,
        bio,
        follower_count,
        verified,
        niche,
        aliases,
    )


def load(csv_path, db_path):
    csv_file = Path(csv_path)
    if not csv_file.is_file():
        raise CsvError(f"CSV file not found: {csv_path}")

    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        count = 0
        with csv_file.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
            if missing:
                raise CsvError(
                    "CSV is missing columns: " + ", ".join(sorted(missing))
                )
            for row in reader:
                if not any(isinstance(v, str) and v.strip() for v in row.values()):
                    continue
                line = reader.line_num
                conn.execute(UPSERT, (*parse_row(row, line), now))
                count += 1
        conn.commit()
        approved, verified = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(verified), 0) "
            "FROM creators WHERE approved = 1"
        ).fetchone()
        niches = conn.execute(
            "SELECT COUNT(DISTINCT niche) FROM creators "
            "WHERE approved = 1 AND niche IS NOT NULL"
        ).fetchone()[0]
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return count, approved, verified, niches


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    csv_path = args[0] if len(args) > 0 else "creators.csv"
    db_path = args[1] if len(args) > 1 else "whosebio.db"

    try:
        count, approved, verified, niches = load(csv_path, db_path)
    except (CsvError, OSError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Loaded {count} creators into {db_path}")
    print(
        f"Roster: {approved} approved, {verified} verified, "
        f"{approved - verified} unverified, {niches} niches"
    )
    sys.stdout.flush()
    if approved == 0:
        print(
            "Warning: no approved creators; /api/daily will return 503.",
            file=sys.stderr,
        )
    else:
        if verified == approved:
            print(
                'Warning: every approved creator is verified, so the "verified" '
                "hint reveals nothing. Add at least one unverified creator.",
                file=sys.stderr,
            )
        if approved < MIN_RECOMMENDED_ROSTER:
            print(
                f"Warning: fewer than {MIN_RECOMMENDED_ROSTER} approved creators; "
                "puzzles will repeat within a month. Add more creators.",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
