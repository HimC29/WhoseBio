import sqlite3
from datetime import datetime, timezone

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

DB_PATH = "data/whosebio.db"
MAX_ATTEMPTS = 5
LAUNCH_DATE = datetime(
    2026, 1, 1, tzinfo=timezone.utc
).date()  # TODO: set your real launch date

# Hint order: index 0 is shown after wrong attempt 1, and so on.
HINT_ORDER = ["niche", "follower_range", "first_letter", "verified"]

# Cache for today's puzzle so we don't hit the database on every request.
_daily_cache = {"date": None, "creator_id": None}


# Database


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # rows behave like dicts
    return conn


# Helpers


def puzzle_number():
    today_utc = datetime.now(timezone.utc).date()
    return (today_utc - LAUNCH_DATE).days + 1


def get_daily_creator():
    today = datetime.now(timezone.utc).date().isoformat()
    conn = get_db()

    # if already picked today and cached, just fetch that creator.
    if _daily_cache["date"] == today:
        row = conn.execute(
            "SELECT * FROM creators WHERE id = ?", (_daily_cache["creator_id"],)
        ).fetchone()
        conn.close()
        return row

    # if no cache, check if theres any choosen creators for today yet
    row = conn.execute("SELECT * FROM creators WHERE used_on = ?", (today,)).fetchone()

    # if have not been choosen
    if row is None:
        pick_sql = (
            "SELECT * FROM creators "
            "WHERE approved = 1 AND used_on IS NULL "
            "ORDER BY RANDOM() LIMIT 1"
        )
        row = conn.execute(pick_sql).fetchone()

        # if everyone has been choosen before
        if row is None:
            conn.execute("UPDATE creators SET used_on = NULL WHERE approved = 1")
            row = conn.execute(pick_sql).fetchone()

        conn.execute("UPDATE creators SET used_on = ? WHERE id = ?", (today, row["id"]))
        conn.commit()

    _daily_cache["date"] = today
    _daily_cache["creator_id"] = row["id"]
    conn.close()
    return row


def follower_range(count):
    if count >= 100000000:  # 100 million
        return "100M+"
    elif count >= 10000000:  # 10 million
        return "10M-100M"
    elif count >= 1000000:  # 1 million
        return "1M-10M"
    else:
        return "Under 1M"


def make_hint(creator, attempt):
    """Return {"type": ..., "value": ...} for this wrong attempt number."""
    hint_type = HINT_ORDER[attempt - 1]

    value = ""
    match hint_type:
        case "niche":
            value = creator["niche"]
        case "follower_range":
            value = follower_range(creator["follower_count"])
        case "first_letter":
            value = creator["display_name"][0].upper()
        case "verified":
            value = bool(creator["verified"])

    return {"type": hint_type, "value": value}


def error(message, status):
    return jsonify({"error": message}), status


# Routes


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/daily")
def daily():
    creator = get_daily_creator()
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
    rows = conn.execute(
        "SELECT id, display_name, aliases FROM creators WHERE approved = 1"
    ).fetchall()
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
    if any(not isinstance(x, int) for x in (puzzle, creator_id, attempt)):
        return error("puzzle, creator_id and attempt must be integers", 400)
    if not 1 <= attempt <= MAX_ATTEMPTS:
        return error("attempt out of range", 400)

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
    else:
        return jsonify(
            {
                "correct": correct,
                "game_over": game_over,
                "hint": make_hint(answer, attempt),
            }
        )


if __name__ == "__main__":
    app.run(debug=True)
