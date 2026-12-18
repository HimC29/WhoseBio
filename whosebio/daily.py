"""Today's puzzle: which creator is featured, picked once per UTC day."""

from datetime import UTC, date, datetime
from pathlib import Path

from .db import connect


class DailyPicker:
    """Pick and cache the creator for today's puzzle.

    The cache is per-process so requests avoid the write path. The database
    remains the source of truth: a stale cache entry is revalidated against
    it before use.
    """

    def __init__(self, db_path: Path, launch_date: date):
        self.db_path = db_path
        self.launch_date = launch_date
        self._cache = {"date": None, "creator_id": None}

    def reset_cache(self):
        self._cache = {"date": None, "creator_id": None}

    def puzzle_number(self) -> int:
        today_utc = datetime.now(UTC).date()
        return (today_utc - self.launch_date).days + 1

    def has_launched(self) -> bool:
        return self.puzzle_number() >= 1

    def get_daily_creator(self):
        """Return today's creator, picking one atomically on first request.

        Returns None when there is no approved creator at all, or before the
        launch date so no creator is consumed early.
        """
        if not self.has_launched():
            return None

        today = datetime.now(UTC).date().isoformat()

        # Fast path: reuse the cached pick if the database still agrees.
        if self._cache["date"] == today and self._cache["creator_id"] is not None:
            conn = connect(self.db_path)
            try:
                row = conn.execute(
                    "SELECT * FROM creators WHERE id = ? AND used_on = ?",
                    (self._cache["creator_id"], today),
                ).fetchone()
            finally:
                conn.close()
            if row is not None:
                return row
            # Cache is stale; fall through and select again.
            self.reset_cache()

        conn = connect(self.db_path)
        try:
            # Serialise the pick so concurrent first requests cannot choose
            # different creators for the same day.
            conn.execute("BEGIN IMMEDIATE")

            row = conn.execute(
                "SELECT * FROM creators WHERE used_on = ? ORDER BY id LIMIT 1",
                (today,),
            ).fetchone()

            if row is None:
                pick_sql = (
                    "SELECT * FROM creators "
                    "WHERE approved = 1 AND used_on IS NULL "
                    "ORDER BY RANDOM() LIMIT 1"
                )
                row = conn.execute(pick_sql).fetchone()

                # If everyone approved has been used before, start a new cycle.
                # Skip the most recently used creator when there is anyone else.
                if row is None:
                    previous = conn.execute(
                        "SELECT id FROM creators "
                        "WHERE approved = 1 AND used_on IS NOT NULL "
                        "ORDER BY used_on DESC, id DESC LIMIT 1"
                    ).fetchone()
                    conn.execute(
                        "UPDATE creators SET used_on = NULL WHERE approved = 1"
                    )
                    if previous is not None:
                        row = conn.execute(
                            "SELECT * FROM creators "
                            "WHERE approved = 1 AND used_on IS NULL AND id != ? "
                            "ORDER BY RANDOM() LIMIT 1",
                            (previous["id"],),
                        ).fetchone()
                    if row is None:
                        row = conn.execute(pick_sql).fetchone()

                if row is None:
                    conn.rollback()
                    return None

                conn.execute(
                    "UPDATE creators SET used_on = ? WHERE id = ?",
                    (today, row["id"]),
                )
                row = conn.execute(
                    "SELECT * FROM creators WHERE id = ?", (row["id"],)
                ).fetchone()
            else:
                # Repair duplicate picks for today left by older versions.
                conn.execute(
                    "UPDATE creators SET used_on = NULL "
                    "WHERE used_on = ? AND id != ?",
                    (today, row["id"]),
                )

            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        self._cache["date"] = today
        self._cache["creator_id"] = row["id"]
        return row
