# WhoseBio

A daily guessing game: you see one creator's TikTok bio and get five guesses to
work out whose it is. Every miss uncovers another piece of the profile (niche,
follower range, first letter, verified), and a new puzzle lands every day.

Flask + SQLite on the server, plain HTML/CSS/JS in the browser, no accounts and
no server-side player state.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Create the local database from the checked-in roster.
.venv/bin/python data/load_creators.py data/creators.csv data/whosebio.db

# Run the dev server on http://127.0.0.1:5000
.venv/bin/python app.py
```

The app reads its settings from the environment; see the
[deployment guide](docs/deploy.md) for the full list.

## Project layout

| Path                   | What it is                                                       |
| ---------------------- | ---------------------------------------------------------------- |
| `app.py`               | Flask app: daily pick, hints, guess API, security headers         |
| `templates/index.html` | Single page shell                                                |
| `static/`              | `app.js`, `style.css`, icons and social preview image            |
| `data/`                | Creator roster (CSV), loader, TikTok scraper, local SQLite DB     |
| `docs/`                | [API](docs/api.md), [content](docs/content.md), [deploy](docs/deploy.md) |
| `tests/`               | Unit and API tests                                               |

## Development

```bash
# Tests (stdlib unittest; pytest also works if installed)
.venv/bin/python -m unittest discover -s tests -v

# Lint (config lives in pyproject.toml)
.venv/bin/ruff check .

# Run with Flask's debug reloader
WHOSEBIO_DEBUG=1 .venv/bin/python app.py
```

The optional TikTok scraper needs Playwright:

```bash
.venv/bin/pip install -r requirements-scraper.txt
.venv/bin/playwright install chromium
```

## Docs

- [API reference](docs/api.md) - endpoints, request/response shapes, hints
- [Creator content](docs/content.md) - CSV format, loading, scraping, approval
- [Deploying](docs/deploy.md) - gunicorn, systemd, nginx, backups

## License

[MIT](LICENSE)
