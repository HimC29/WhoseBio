"""JSON API: the daily puzzle, creator list and guesses."""

from flask import Blueprint, current_app, jsonify, request

from .config import MAX_ATTEMPTS
from .db import connect
from .errors import error
from .hints import make_hint

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _settings():
    return current_app.extensions["settings"]


def _picker():
    return current_app.extensions["daily"]


@api_bp.get("/daily")
def daily():
    picker = _picker()
    if not picker.has_launched():
        launch_date = _settings().launch_date.isoformat()
        return jsonify({"prelaunch": True, "launch_date": launch_date})
    creator = picker.get_daily_creator()
    if creator is None:
        return error("no puzzle available", 503)
    return jsonify(
        {
            "puzzle": picker.puzzle_number(),
            "bio": creator["bio"],
            "max_attempts": MAX_ATTEMPTS,
        }
    )


@api_bp.get("/creators")
def creators():
    conn = connect(_settings().db_path)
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


@api_bp.post("/guess")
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

    picker = _picker()
    if not picker.has_launched():
        return error("no puzzle available", 503)

    if puzzle != picker.puzzle_number():
        return error("unknown puzzle", 404)

    conn = connect(_settings().db_path)
    guessed = conn.execute(
        "SELECT id FROM creators WHERE id = ? AND approved = 1", (creator_id,)
    ).fetchone()
    conn.close()
    if guessed is None:
        return error("unknown creator", 404)

    # work out result
    answer = picker.get_daily_creator()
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
