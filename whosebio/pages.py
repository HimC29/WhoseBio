"""HTML pages and operational endpoints."""

import sqlite3
from pathlib import Path

from flask import Blueprint, current_app, jsonify, render_template, request

from .config import RESET_LABEL
from .db import connect

pages_bp = Blueprint("pages", __name__)


@pages_bp.get("/")
def index():
    settings = current_app.extensions["settings"]
    site_url = settings.site_url or request.url_root.rstrip("/")
    return render_template("index.html", site_url=site_url, reset_label=RESET_LABEL)


@pages_bp.get("/favicon.ico")
def favicon():
    return current_app.send_static_file("favicon.ico")


@pages_bp.get("/healthz")
def healthz():
    db_path = current_app.extensions["settings"].db_path
    if not Path(db_path).is_file():
        return jsonify({"ok": False, "error": "database not found"}), 503
    try:
        conn = connect(db_path)
        try:
            conn.execute("SELECT 1 FROM creators LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        current_app.logger.exception("Health check failed")
        return jsonify({"ok": False, "error": "database unavailable"}), 503
    return jsonify({"ok": True})
