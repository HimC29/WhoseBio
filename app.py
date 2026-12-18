"""WSGI entrypoint: `python app.py` locally, `gunicorn app:app` in production."""

import os

from whosebio import create_app

app = create_app()


if __name__ == "__main__":
    debug = os.environ.get("WHOSEBIO_DEBUG") == "1"
    app.run(debug=debug, port=int(os.environ.get("PORT", "5000")))
