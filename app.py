import os
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

app = Flask(__name__)
# Trust one local reverse proxy for client IP, scheme and host.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "whosebio.db"
DEFAULT_LAUNCH_DATE = date(2026, 12, 18)  # puzzle #1


def _env_db_path():
    raw = os.environ.get("WHOSEBIO_DB")
    if not raw:
        return DEFAULT_DB_PATH
    return Path(raw).expanduser().resolve()


def _env_launch_date():
    raw = os.environ.get("WHOSEBIO_LAUNCH_DATE")
    if not raw:
        return DEFAULT_LAUNCH_DATE
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError(
            "WHOSEBIO_LAUNCH_DATE must be an ISO date such as 2026-12-18, "
            f"got {raw!r}"
        ) from None


def _env_site_url():
    raw = os.environ.get("WHOSEBIO_SITE_URL", "").strip()
    return raw.rstrip("/") if raw else ""


DB_PATH = _env_db_path()
MAX_ATTEMPTS = 5
# Puzzle #1 falls on this date (UTC). Override with WHOSEBIO_LAUNCH_DATE.
LAUNCH_DATE = _env_launch_date()
# Public origin used for canonical and social preview URLs.
SITE_URL = _env_site_url()
# The puzzle flips at midnight UTC (puzzle_number uses the UTC date).
RESET_LABEL = "00:00 UTC"

# Hint order: index 0 is shown after wrong attempt 1, and so on.
HINT_ORDER = ["niche", "follower_range", "first_letter", "verified"]

# Per-process cache of today's pick so requests avoid the write path.
_daily_cache = {"date": None, "creator_id": None}


# Database


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    conn.isolation_level = None  # explicit transactions only
    return conn


# Helpers


def puzzle_number():
    today_utc = datetime.now(UTC).date()
    return (today_utc - LAUNCH_DATE).days + 1


def has_launched():
    return puzzle_number() >= 1


def get_daily_creator():
    """Return today's creator, picking one atomically on first request.

    Returns None when there is no approved creator at all, or before the
    launch date so no creator is consumed early.
    """
    if not has_launched():
        return None

    today = datetime.now(UTC).date().isoformat()

    # Fast path: reuse the cached pick if the database still agrees.
    if _daily_cache["date"] == today and _daily_cache["creator_id"] is not None:
        conn = get_db()
        try:
            row = conn.execute(
                "SELECT * FROM creators WHERE id = ? AND used_on = ?",
                (_daily_cache["creator_id"], today),
            ).fetchone()
        finally:
            conn.close()
        if row is not None:
            return row
        # Cache is stale; fall through and select again.
        _daily_cache["date"] = None
        _daily_cache["creator_id"] = None

    conn = get_db()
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
                conn.execute("UPDATE creators SET used_on = NULL WHERE approved = 1")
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
                "UPDATE creators SET used_on = ? WHERE id = ?", (today, row["id"])
            )
            row = conn.execute(
                "SELECT * FROM creators WHERE id = ?", (row["id"],)
            ).fetchone()
        else:
            # Repair duplicate picks for today left by older versions.
            conn.execute(
                "UPDATE creators SET used_on = NULL WHERE used_on = ? AND id != ?",
                (today, row["id"]),
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    _daily_cache["date"] = today
    _daily_cache["creator_id"] = row["id"]
    return row


def follower_range(count):
    if count is None:
        return "unknown"
    if count >= 100_000_000:  # 100 million
        return "100M+"
    if count >= 10_000_000:  # 10 million
        return "10M-100M"
    if count >= 1_000_000:  # 1 million
        return "1M-10M"
    return "Under 1M"


def make_hint(creator, attempt):
    """Return {"type": ..., "value": ...} for this wrong attempt number."""
    hint_type = HINT_ORDER[attempt - 1]

    value = ""
    match hint_type:
        case "niche":
            value = creator["niche"] or "unknown"
        case "follower_range":
            value = follower_range(creator["follower_count"])
        case "first_letter":
            name = (creator["display_name"] or "").strip()
            value = name[0].upper() if name else "?"
        case "verified":
            value = bool(creator["verified"])

    return {"type": hint_type, "value": value}


def error(message, status):
    return jsonify({"error": message}), status


@app.errorhandler(HTTPException)
def handle_http_error(exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": exc.description}), exc.code
    return exc


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    app.logger.exception("Unhandled error on %s", request.path)
    if request.path.startswith("/api/"):
        return jsonify({"error": "internal server error"}), 500
    return "Internal server error", 500


@app.after_request
def add_response_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'",
    )
    if request.is_secure:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000"
        )

    if request.path.startswith("/static/") or request.path == "/favicon.ico":
        response.headers["Cache-Control"] = "public, max-age=3600"
    else:
        response.headers["Cache-Control"] = "no-store"
    return response


# Routes


@app.get("/")
def index():
    site_url = SITE_URL or request.url_root.rstrip("/")
    return render_template("index.html", site_url=site_url, reset_label=RESET_LABEL)


@app.get("/favicon.ico")
def favicon():
    return app.send_static_file("favicon.ico")


@app.get("/healthz")
def healthz():
    if not Path(DB_PATH).is_file():
        return jsonify({"ok": False, "error": "database not found"}), 503
    try:
        conn = get_db()
        try:
            conn.execute("SELECT 1 FROM creators LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        app.logger.exception("Health check failed")
        return jsonify({"ok": False, "error": "database unavailable"}), 503
    return jsonify({"ok": True})


@app.get("/api/daily")
def daily():
    if not has_launched():
        return jsonify({"prelaunch": True, "launch_date": LAUNCH_DATE.isoformat()})
    creator = get_daily_creator()
    if creator is None:
        return error("no puzzle available", 503)
    return jsonify(
        {
            "puzzle": puzzle_number(),
            "bio": creator["bio"],
            "max_attempts": MAX_ATTEMPTS,
        }
    )


@app.get("/api/creators")
def creators():
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, display_name, aliases FROM creators WHERE approved = 1"
        ).fetchall()
    finally:
        conn.close()

    result = []
    for row in rows:
        aliases = row["aliases"].split("|") if row["aliases"] else []
        result.append(
            {"id": row["id"], "name": row["display_name"], "aliases": aliases}
        )
    return jsonify(result)


@app.post("/api/guess")
def guess():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return error("body must be a JSON object", 400)
    puzzle = data.get("puzzle")
    creator_id = data.get("creator_id")
    attempt = data.get("attempt")

    # validation
    values = (puzzle, creator_id, attempt)
    if any(isinstance(x, bool) or not isinstance(x, int) for x in values):
        return error("puzzle, creator_id and attempt must be integers", 400)
    if not 1 <= attempt <= MAX_ATTEMPTS:
        return error("attempt out of range", 400)

    if not has_launched():
        return error("no puzzle available", 503)

    if puzzle != puzzle_number():
        return error("unknown puzzle", 404)

    conn = get_db()
    guessed = conn.execute(
        "SELECT id FROM creators WHERE id = ? AND approved = 1", (creator_id,)
    ).fetchone()
    conn.close()
    if guessed is None:
        return error("unknown creator", 404)

    # work out result
    answer = get_daily_creator()
    if answer is None:
        return error("no puzzle available", 503)

    correct = creator_id == answer["id"]
    game_over = correct or attempt == MAX_ATTEMPTS

    # build response
    if game_over:
        return jsonify(
            {
                "correct": correct,
                "game_over": game_over,
                "answer": {
                    "name": answer["display_name"],
                    "handle": answer["handle"],
                    "followers": answer["follower_count"],
                },
            }
        )

    return jsonify(
        {
            "correct": correct,
            "game_over": game_over,
            "hint": make_hint(answer, attempt),
        }
    )


if __name__ == "__main__":
    debug = os.environ.get("WHOSEBIO_DEBUG") == "1"
    app.run(debug=debug, port=int(os.environ.get("PORT", "5000")))
