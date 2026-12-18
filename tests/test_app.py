"""Tests for the WhoseBio Flask app and the daily-pick logic.

Run from the repo root with:

    .venv/bin/python -m unittest discover -s tests -v

pytest also collects these tests if it is installed.
"""

import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

# Configure the app before importing it: app.py reads the environment at import.
_TMP = tempfile.TemporaryDirectory()
DB_PATH = Path(_TMP.name) / "test.db"
os.environ["WHOSEBIO_DB"] = str(DB_PATH)
os.environ["WHOSEBIO_LAUNCH_DATE"] = "2020-01-01"

from load_creators import SCHEMA  # noqa: E402

import app as app_module  # noqa: E402

# handle, display_name, bio, follower_count, verified, niche, aliases, approved
CREATORS = [
    ("alpha", "Alpha One", "bio alpha", 150_000_000, 1, "comedy", "Alpha|A1", 1),
    ("bravo", "Bravo Two", "bio bravo", 5_000_000, 0, "music", None, 1),
    ("charlie", "Charlie Three", "bio charlie", None, 1, "food", None, 1),
    ("hidden", "Hidden Four", "bio hidden", 2_000_000, 1, "comedy", None, 0),
]


def today():
    return datetime.now(UTC).date().isoformat()


class WhoseBioTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        conn = sqlite3.connect(DB_PATH)
        try:
            conn.executescript(SCHEMA)
            conn.executemany(
                "INSERT OR IGNORE INTO creators "
                "(handle, platform, display_name, bio, follower_count, verified, "
                "niche, aliases, approved) "
                "VALUES (?, 'tiktok', ?, ?, ?, ?, ?, ?, ?)",
                CREATORS,
            )
            conn.commit()
        finally:
            conn.close()

    def setUp(self):
        conn = sqlite3.connect(DB_PATH)
        try:
            conn.execute("UPDATE creators SET used_on = NULL")
            conn.execute("UPDATE creators SET approved = 1 WHERE handle != 'hidden'")
            conn.execute("UPDATE creators SET approved = 0 WHERE handle = 'hidden'")
            conn.commit()
        finally:
            conn.close()
        app_module._daily_cache = {"date": None, "creator_id": None}
        self.client = app_module.app.test_client()

    def creator_id(self, handle):
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute(
                "SELECT id FROM creators WHERE handle = ?", (handle,)
            ).fetchone()
            return row[0]
        finally:
            conn.close()

    def approved_ids(self):
        conn = sqlite3.connect(DB_PATH)
        try:
            return [
                row[0]
                for row in conn.execute(
                    "SELECT id FROM creators WHERE approved = 1 ORDER BY id"
                )
            ]
        finally:
            conn.close()

    def daily_answer(self):
        self.client.get("/api/daily")
        return app_module.get_daily_creator()

    def reload_with_launch_date(self, value):
        os.environ["WHOSEBIO_LAUNCH_DATE"] = value
        importlib.reload(app_module)

    # Pages and basic API

    def test_index_and_healthz(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"WhoseBio", page.data)
        health = self.client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json(), {"ok": True})

    def test_puzzle_number(self):
        expected = (datetime.now(UTC).date() - app_module.LAUNCH_DATE).days + 1
        self.assertEqual(app_module.puzzle_number(), expected)
        self.assertTrue(app_module.has_launched())

    def test_daily_hides_the_answer(self):
        data = self.client.get("/api/daily").get_json()
        self.assertIn("bio", data)
        self.assertEqual(data["max_attempts"], app_module.MAX_ATTEMPTS)
        self.assertNotIn("name", data)
        self.assertNotIn("handle", data)
        self.assertNotIn("answer", data)

    def test_daily_pick_is_stable_and_marked_used(self):
        first = self.client.get("/api/daily").get_json()
        answer = app_module.get_daily_creator()

        # Drop the cache: the database must return the same creator.
        app_module._daily_cache = {"date": None, "creator_id": None}
        second = self.client.get("/api/daily").get_json()

        self.assertEqual(first["bio"], second["bio"])
        conn = sqlite3.connect(DB_PATH)
        try:
            used = conn.execute(
                "SELECT id FROM creators WHERE used_on = ?", (today(),)
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual([row[0] for row in used], [answer["id"]])

    def test_creators_lists_only_approved(self):
        data = self.client.get("/api/creators").get_json()
        ids = {creator["id"] for creator in data}
        self.assertIn(self.creator_id("alpha"), ids)
        self.assertNotIn(self.creator_id("hidden"), ids)
        alpha = next(c for c in data if c["id"] == self.creator_id("alpha"))
        self.assertEqual(alpha["aliases"], ["Alpha", "A1"])

    # Guessing

    def test_guess_validation(self):
        puzzle = app_module.puzzle_number()
        cid = self.creator_id("alpha")
        bad_bodies = [
            {},
            {"puzzle": puzzle, "creator_id": cid},
            {"puzzle": puzzle, "creator_id": cid, "attempt": 0},
            {
                "puzzle": puzzle,
                "creator_id": cid,
                "attempt": app_module.MAX_ATTEMPTS + 1,
            },
            {"puzzle": str(puzzle), "creator_id": cid, "attempt": 1},
            {"puzzle": puzzle, "creator_id": True, "attempt": 1},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                response = self.client.post("/api/guess", json=body)
                self.assertEqual(response.status_code, 400)

    def test_guess_rejects_unknown_puzzle_and_creator(self):
        cid = self.creator_id("alpha")
        unknown_puzzle = self.client.post(
            "/api/guess",
            json={
                "puzzle": app_module.puzzle_number() + 1,
                "creator_id": cid,
                "attempt": 1,
            },
        )
        self.assertEqual(unknown_puzzle.status_code, 404)

        unknown_creator = self.client.post(
            "/api/guess",
            json={
                "puzzle": app_module.puzzle_number(),
                "creator_id": 999_999,
                "attempt": 1,
            },
        )
        self.assertEqual(unknown_creator.status_code, 404)

    def test_wrong_guesses_reveal_hints_in_order(self):
        answer = self.daily_answer()
        wrong = next(cid for cid in self.approved_ids() if cid != answer["id"])
        expected = ["niche", "follower_range", "first_letter", "verified"]

        for attempt, hint_type in enumerate(expected, start=1):
            with self.subTest(attempt=attempt):
                data = self.client.post(
                    "/api/guess",
                    json={
                        "puzzle": app_module.puzzle_number(),
                        "creator_id": wrong,
                        "attempt": attempt,
                    },
                ).get_json()
                self.assertFalse(data["correct"])
                self.assertFalse(data["game_over"])
                self.assertEqual(data["hint"]["type"], hint_type)

        final = self.client.post(
            "/api/guess",
            json={
                "puzzle": app_module.puzzle_number(),
                "creator_id": wrong,
                "attempt": app_module.MAX_ATTEMPTS,
            },
        ).get_json()
        self.assertFalse(final["correct"])
        self.assertTrue(final["game_over"])
        self.assertEqual(final["answer"]["name"], answer["display_name"])

    def test_correct_guess_reveals_answer(self):
        answer = self.daily_answer()
        data = self.client.post(
            "/api/guess",
            json={
                "puzzle": app_module.puzzle_number(),
                "creator_id": answer["id"],
                "attempt": 1,
            },
        ).get_json()
        self.assertTrue(data["correct"])
        self.assertTrue(data["game_over"])
        self.assertEqual(data["answer"]["name"], answer["display_name"])
        self.assertEqual(data["answer"]["handle"], answer["handle"])

    # Daily pick edge cases

    def test_no_approved_creators_returns_none(self):
        conn = sqlite3.connect(DB_PATH)
        try:
            conn.execute("UPDATE creators SET approved = 0")
            conn.commit()
        finally:
            conn.close()
        self.assertIsNone(app_module.get_daily_creator())
        self.assertEqual(self.client.get("/api/daily").status_code, 503)

    def test_new_cycle_skips_the_most_recent_creator(self):
        ids = [self.creator_id(handle) for handle in ("alpha", "bravo", "charlie")]
        conn = sqlite3.connect(DB_PATH)
        try:
            for offset, cid in enumerate(ids, start=1):
                conn.execute(
                    "UPDATE creators SET used_on = ? WHERE id = ?",
                    (f"2020-01-0{offset}", cid),
                )
            conn.commit()
        finally:
            conn.close()

        picked = app_module.get_daily_creator()
        self.assertIsNotNone(picked)
        self.assertNotEqual(picked["id"], ids[-1])

        conn = sqlite3.connect(DB_PATH)
        try:
            used = conn.execute(
                "SELECT id FROM creators WHERE used_on = ?", (today(),)
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual([row[0] for row in used], [picked["id"]])

    def test_prelaunch_and_guess_rejection(self):
        self.reload_with_launch_date("2999-01-01")
        try:
            client = app_module.app.test_client()
            data = client.get("/api/daily").get_json()
            self.assertTrue(data["prelaunch"])
            self.assertEqual(data["launch_date"], "2999-01-01")

            response = client.post(
                "/api/guess",
                json={
                    "puzzle": 1,
                    "creator_id": self.creator_id("alpha"),
                    "attempt": 1,
                },
            )
            self.assertEqual(response.status_code, 503)
        finally:
            self.reload_with_launch_date("2020-01-01")

    # Hint helpers

    def test_follower_range(self):
        self.assertEqual(app_module.follower_range(None), "unknown")
        self.assertEqual(app_module.follower_range(999_999), "Under 1M")
        self.assertEqual(app_module.follower_range(1_000_000), "1M-10M")
        self.assertEqual(app_module.follower_range(10_000_000), "10M-100M")
        self.assertEqual(app_module.follower_range(100_000_000), "100M+")

    def test_make_hint(self):
        creator = {
            "niche": "comedy",
            "follower_count": 1_500,
            "display_name": "zoe",
            "verified": 0,
        }
        self.assertEqual(
            app_module.make_hint(creator, 1), {"type": "niche", "value": "comedy"}
        )
        self.assertEqual(
            app_module.make_hint(creator, 2),
            {"type": "follower_range", "value": "Under 1M"},
        )
        self.assertEqual(
            app_module.make_hint(creator, 3), {"type": "first_letter", "value": "Z"}
        )
        self.assertEqual(
            app_module.make_hint(creator, 4), {"type": "verified", "value": False}
        )


if __name__ == "__main__":
    unittest.main()
