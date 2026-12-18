"""Tests for the WhoseBio Flask app and the daily-pick logic.

Run from the repo root with:

    .venv/bin/python -m unittest discover -s tests -v

pytest also collects these tests if it is installed.
"""

import base64
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

from load_creators import SCHEMA  # noqa: E402

from whosebio import create_app  # noqa: E402
from whosebio.config import MAX_ATTEMPTS, Settings  # noqa: E402
from whosebio.hints import follower_range, make_hint  # noqa: E402
from whosebio.reports import reset_rate_limit  # noqa: E402

_TMP = tempfile.TemporaryDirectory()
DB_PATH = Path(_TMP.name) / "test.db"
LAUNCH_DATE = date(2020, 1, 1)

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
            conn.execute("DROP TABLE IF EXISTS reports")
            conn.commit()
        finally:
            conn.close()
        reset_rate_limit()
        self.app = self.make_app()
        self.client = self.app.test_client()
        self.picker = self.app.extensions["daily"]

    def make_app(self, launch_date=LAUNCH_DATE, admin_token="secret"):
        settings = Settings(
            db_path=DB_PATH, launch_date=launch_date, admin_token=admin_token
        )
        return create_app(settings)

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
        return self.picker.get_daily_creator()

    @staticmethod
    def basic_auth(password, username="admin"):
        raw = f"{username}:{password}".encode()
        return "Basic " + base64.b64encode(raw).decode()

    def report_data(self, **overrides):
        data = {
            "kind": "bug",
            "message": "The share button does nothing.",
            "email": "",
            "t": str(int(time.time()) - 5),
            "website": "",
            "puzzle": "12",
            "from": "result",
        }
        data.update(overrides)
        return data

    def report_rows(self):
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute("SELECT * FROM reports ORDER BY id").fetchall()
        except sqlite3.OperationalError:
            return []
        finally:
            conn.close()

    # Pages and basic API

    def test_index_and_healthz(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"WhoseBio", page.data)
        health = self.client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json(), {"ok": True})

    def test_puzzle_number(self):
        expected = (datetime.now(UTC).date() - LAUNCH_DATE).days + 1
        self.assertEqual(self.picker.puzzle_number(), expected)
        self.assertTrue(self.picker.has_launched())

    def test_daily_hides_the_answer(self):
        data = self.client.get("/api/daily").get_json()
        self.assertIn("bio", data)
        self.assertEqual(data["max_attempts"], MAX_ATTEMPTS)
        self.assertNotIn("name", data)
        self.assertNotIn("handle", data)
        self.assertNotIn("answer", data)

    def test_daily_pick_is_stable_and_marked_used(self):
        first = self.client.get("/api/daily").get_json()
        answer = self.picker.get_daily_creator()

        # Drop the cache: the database must return the same creator.
        self.picker.reset_cache()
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
        puzzle = self.picker.puzzle_number()
        cid = self.creator_id("alpha")
        bad_bodies = [
            {},
            {"puzzle": puzzle, "creator_id": cid},
            {"puzzle": puzzle, "creator_id": cid, "attempt": 0},
            {
                "puzzle": puzzle,
                "creator_id": cid,
                "attempt": MAX_ATTEMPTS + 1,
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
                "puzzle": self.picker.puzzle_number() + 1,
                "creator_id": cid,
                "attempt": 1,
            },
        )
        self.assertEqual(unknown_puzzle.status_code, 404)

        unknown_creator = self.client.post(
            "/api/guess",
            json={
                "puzzle": self.picker.puzzle_number(),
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
                        "puzzle": self.picker.puzzle_number(),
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
                "puzzle": self.picker.puzzle_number(),
                "creator_id": wrong,
                "attempt": MAX_ATTEMPTS,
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
                "puzzle": self.picker.puzzle_number(),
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
        self.assertIsNone(self.picker.get_daily_creator())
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

        picked = self.picker.get_daily_creator()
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
        client = self.make_app(launch_date=date(2999, 1, 1)).test_client()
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

    # Reports

    def test_report_page_renders(self):
        page = self.client.get("/report?puzzle=12&from=result")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Without an email", page.data)
        self.assertIn(b'name="puzzle" value="12"', page.data)
        self.assertIn(b'name="from" value="result"', page.data)

    def test_report_is_stored_without_ip(self):
        response = self.client.post("/report", data=self.report_data())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/report?sent=1"))

        rows = self.report_rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["kind"], "bug")
        self.assertEqual(row["message"], "The share button does nothing.")
        self.assertIsNone(row["contact"])
        self.assertIn('"puzzle": 12', row["context"])
        self.assertNotIn("ip", row.keys())
        self.assertNotIn("127.0.0.1", " ".join(str(value) for value in tuple(row)))

    def test_report_keeps_an_optional_email(self):
        self.client.post(
            "/report", data=self.report_data(email="player@example.com")
        )
        self.assertEqual(self.report_rows()[0]["contact"], "player@example.com")

    def test_report_rejects_bad_input(self):
        bad = [
            self.report_data(message=""),
            self.report_data(kind="nope"),
            self.report_data(email="not-an-email"),
            self.report_data(message="x" * 2001),
        ]
        for data in bad:
            with self.subTest(data=data):
                response = self.client.post("/report", data=data)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.report_rows(), [])

    def test_report_honeypot_and_fast_submit_are_not_stored(self):
        honeypot = self.client.post(
            "/report", data=self.report_data(website="spam")
        )
        self.assertEqual(honeypot.status_code, 302)

        too_fast = self.client.post(
            "/report", data=self.report_data(t=str(int(time.time())))
        )
        self.assertEqual(too_fast.status_code, 302)

        self.assertEqual(self.report_rows(), [])

    def test_report_rate_limit(self):
        for _ in range(3):
            response = self.client.post("/report", data=self.report_data())
            self.assertEqual(response.status_code, 302)

        limited = self.client.post("/report", data=self.report_data())
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(len(self.report_rows()), 3)

    def test_admin_reports_requires_token(self):
        unauthorized = self.client.get("/admin/reports")
        self.assertEqual(unauthorized.status_code, 401)
        self.assertIn("Basic", unauthorized.headers["WWW-Authenticate"])

        no_token_app = self.make_app(admin_token="")
        response = no_token_app.test_client().get(
            "/admin/reports",
            headers={"Authorization": self.basic_auth("secret")},
        )
        self.assertEqual(response.status_code, 401)

    def test_admin_reports_lists_escaped_reports(self):
        self.client.post(
            "/report", data=self.report_data(message="<script>alert(1)</script>")
        )
        response = self.client.get(
            "/admin/reports",
            headers={"Authorization": self.basic_auth("secret")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"&lt;script&gt;", response.data)
        self.assertNotIn(b"<script>alert(1)</script>", response.data)

    # Hint helpers

    def test_follower_range(self):
        self.assertEqual(follower_range(None), "unknown")
        self.assertEqual(follower_range(999_999), "Under 1M")
        self.assertEqual(follower_range(1_000_000), "1M-10M")
        self.assertEqual(follower_range(10_000_000), "10M-100M")
        self.assertEqual(follower_range(100_000_000), "100M+")

    def test_make_hint(self):
        creator = {
            "niche": "comedy",
            "follower_count": 1_500,
            "display_name": "zoe",
            "verified": 0,
        }
        self.assertEqual(make_hint(creator, 1), {"type": "niche", "value": "comedy"})
        self.assertEqual(
            make_hint(creator, 2),
            {"type": "follower_range", "value": "Under 1M"},
        )
        self.assertEqual(
            make_hint(creator, 3), {"type": "first_letter", "value": "Z"}
        )
        self.assertEqual(
            make_hint(creator, 4), {"type": "verified", "value": False}
        )


if __name__ == "__main__":
    unittest.main()
