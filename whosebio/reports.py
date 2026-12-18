"""Bug reports and suggestions: form, storage and a read-only admin view."""

import hmac
import json
import time

from flask import (
    Blueprint,
    Response,
    current_app,
    redirect,
    render_template,
    request,
    url_for,
)

from .db import connect, ensure_reports_table

reports_bp = Blueprint("reports", __name__)

KINDS = {
    "bug": "Something's broken",
    "suggestion": "An idea or suggestion",
    "other": "Something else",
}
MAX_MESSAGE = 2000
MAX_EMAIL = 254
MIN_FORM_SECONDS = 2
RETENTION_DAYS = 90
RATE_LIMIT_MAX = 3
RATE_LIMIT_WINDOW = 600

# IP -> recent submission times. In-memory and per worker: this is only an
# abuse speed bump, never stored alongside a report.
_submissions = {}


def reset_rate_limit():
    _submissions.clear()


def _is_rate_limited():
    ip = request.remote_addr or "unknown"
    now = time.monotonic()
    recent = [t for t in _submissions.get(ip, []) if now - t < RATE_LIMIT_WINDOW]
    if len(recent) >= RATE_LIMIT_MAX:
        _submissions[ip] = recent
        return True
    recent.append(now)
    _submissions[ip] = recent
    return False


def _looks_like_bot(form):
    """Honeypot filled, or the form was submitted faster than a human could."""
    if form.get("website"):
        return True
    try:
        started = int(form.get("t", ""))
    except (TypeError, ValueError):
        return True
    return time.time() - started < MIN_FORM_SECONDS


def _clean(form):
    errors = []
    kind = (form.get("kind") or "").strip()
    if kind not in KINDS:
        errors.append("Choose what kind of report this is.")

    message = (form.get("message") or "").strip()
    if not message:
        errors.append("Tell us what happened.")
    elif len(message) > MAX_MESSAGE:
        errors.append(f"Keep the details under {MAX_MESSAGE} characters.")

    email = (form.get("email") or "").strip()
    if email and (
        len(email) > MAX_EMAIL
        or "@" not in email
        or email.startswith("@")
        or email.endswith("@")
    ):
        errors.append(
            "That email doesn't look right. "
            "Leave it empty if you'd rather not share one."
        )

    return kind, message, email, errors


def _context(form):
    context = {}
    puzzle = (form.get("puzzle") or "").strip()
    if puzzle.isdigit():
        context["puzzle"] = int(puzzle)
    source = (form.get("from") or "").strip()
    if source in {"result", "footer", "report"}:
        context["from"] = source
    return json.dumps(context, sort_keys=True) if context else None


def _prune(conn):
    conn.execute(
        "DELETE FROM reports "
        "WHERE created_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)",
        (f"-{RETENTION_DAYS} days",),
    )


def _render(
    values,
    errors=(),
    *,
    status=200,
    sent=False,
    puzzle="",
    source="",
):
    page = render_template(
        "report.html",
        sent=sent,
        kinds=KINDS,
        values=values,
        errors=list(errors),
        form_time=int(time.time()),
        puzzle=puzzle,
        source=source,
        max_message=MAX_MESSAGE,
        max_email=MAX_EMAIL,
    )
    return page, status


@reports_bp.get("/report")
def report_form():
    return _render(
        {},
        sent=request.args.get("sent") == "1",
        puzzle=request.args.get("puzzle", ""),
        source=request.args.get("from", ""),
    )


@reports_bp.post("/report")
def submit_report():
    form = request.form

    # Bots get the success page but nothing is stored.
    if _looks_like_bot(form):
        return redirect(url_for("reports.report_form", sent=1))

    kind, message, email, errors = _clean(form)
    puzzle = (form.get("puzzle") or "").strip()
    source = (form.get("from") or "").strip()
    if errors:
        return _render(
            form, errors, status=400, puzzle=puzzle, source=source
        )

    if _is_rate_limited():
        return _render(
            form,
            ["Too many reports from here. Try again in a few minutes."],
            status=429,
            puzzle=puzzle,
            source=source,
        )

    db_path = current_app.extensions["settings"].db_path
    conn = connect(db_path)
    try:
        ensure_reports_table(conn)
        _prune(conn)
        conn.execute(
            "INSERT INTO reports (kind, message, contact, context) "
            "VALUES (?, ?, ?, ?)",
            (kind, message, email or None, _context(form)),
        )
        conn.commit()
    finally:
        conn.close()

    return redirect(url_for("reports.report_form", sent=1))


def _admin_authorized():
    token = current_app.extensions["settings"].admin_token
    authorization = request.authorization
    if not token or authorization is None or not authorization.password:
        return False
    return hmac.compare_digest(authorization.password, token)


@reports_bp.get("/admin/reports")
def admin_reports():
    if not _admin_authorized():
        response = Response("Authentication required", 401, mimetype="text/plain")
        response.headers["WWW-Authenticate"] = 'Basic realm="WhoseBio reports"'
        return response

    db_path = current_app.extensions["settings"].db_path
    conn = connect(db_path)
    try:
        ensure_reports_table(conn)
        _prune(conn)
        rows = conn.execute(
            "SELECT * FROM reports ORDER BY id DESC LIMIT 200"
        ).fetchall()
    finally:
        conn.close()

    return render_template("admin_reports.html", reports=rows)
