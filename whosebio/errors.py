"""JSON errors for the API and a generic fallback elsewhere."""

from flask import current_app, jsonify, request
from werkzeug.exceptions import HTTPException


def error(message, status):
    return jsonify({"error": message}), status


def register_error_handlers(app):
    @app.errorhandler(HTTPException)
    def handle_http_error(exc):
        if request.path.startswith("/api/"):
            return jsonify({"error": exc.description}), exc.code
        return exc

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc):
        current_app.logger.exception("Unhandled error on %s", request.path)
        if request.path.startswith("/api/"):
            return jsonify({"error": "internal server error"}), 500
        return "Internal server error", 500
