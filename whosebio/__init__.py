"""WhoseBio Flask application package."""

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from .api import api_bp
from .config import BASE_DIR, Settings
from .daily import DailyPicker
from .errors import register_error_handlers
from .pages import pages_bp
from .reports import reports_bp
from .security import register_security_headers


def _asset_version() -> str:
    """Fingerprint static files so a deploy never serves stale CSS/JS."""
    static_dir = BASE_DIR / "static"
    newest = max(
        (path.stat().st_mtime_ns for path in static_dir.iterdir() if path.is_file()),
        default=0,
    )
    return str(newest)


def create_app(settings: Settings | None = None) -> Flask:
    """Build the Flask app. Tests pass their own Settings."""
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    settings = settings or Settings.from_env()
    app.extensions["settings"] = settings
    app.extensions["daily"] = DailyPicker(settings.db_path, settings.launch_date)

    # Trust one local reverse proxy for client IP, scheme and host.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.context_processor
    def inject_asset_version():
        return {"asset_version": _asset_version()}

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(reports_bp)
    register_error_handlers(app)
    register_security_headers(app)
    return app


__all__ = ["create_app"]
