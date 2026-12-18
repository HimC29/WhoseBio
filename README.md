# WhoseBio

![Platform](https://img.shields.io/badge/Platform-Web-lightgrey)
![Built with Flask](https://img.shields.io/badge/Built%20with-Flask-black)
![License](https://img.shields.io/badge/License-MIT-green)

A daily TikTok bio guessing game — one bio a day, five guesses, and every miss uncovers a little more of the profile.

<p align="center">
  <img src="static/og-image.png" alt="WhoseBio — one TikTok bio a day, five guesses, whose is it?" width="70%" />
</p>

## Play

Play it at **[whosebio.himc29.dev](https://whosebio.himc29.dev)**. Free, no account, works in any modern browser. A new puzzle lands every day at 00:00 UTC.

## How to play

1. Read today's bio.
2. Type a creator's name and pick them from the list.
3. You get five guesses.
4. Every miss reveals another part of the profile: niche, follower range, first letter, then whether they're verified.
5. Copy your result at the end and share it without spoiling the answer.

## Features

- **One puzzle a day** — the same bio for everyone, chosen once per day and never repeated until the roster has been through a full cycle.
- **Five guesses, four hints** — each wrong guess uncovers something new, so a close call still feels like progress.
- **Forgiving autocomplete** — matches display names, aliases, and real names, ignoring accents and capitalisation.
- **Progress that sticks** — your game is saved in the browser, so a refresh mid-round picks up where you left off.
- **Spoiler-free sharing** — the copied result is just the puzzle number and an emoji grid.
- **No sign-up, no tracking** — no accounts, no cookies, no server-side player state. Just the daily puzzle.
- **Bug reports and suggestions** — a small report form with an optional email, only if you want a reply.

## Under the hood

Flask and SQLite on the server, plain HTML/CSS/JS in the browser.

| Folder                | What's in it                                                              |
| --------------------- | ------------------------------------------------------------------------- |
| `app.py`              | WSGI entrypoint: builds the app for `gunicorn app:app` or `python app.py`  |
| `whosebio/`           | The Flask package: factory, settings, database, daily pick, hints, API, pages, security headers |
| `templates/` + `static/` | The single-page game UI, styles, icons, and social preview             |
| `data/`               | Creator roster (CSV), loader, optional TikTok scraper, local SQLite DB     |
| `docs/`               | API, content, and deployment notes                                         |
| `tests/`              | API and daily-pick tests                                                   |

## Run locally

```bash
git clone https://github.com/HimC29/WhoseBio
cd WhoseBio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python data/load_creators.py data/creators.csv data/whosebio.db
.venv/bin/python app.py
```

Then open <http://127.0.0.1:5000>.

Checks: `.venv/bin/ruff check .` and `.venv/bin/python -m unittest discover -s tests -v`.

## Docs

Deployment, configuration, and backups: [docs/deploy.md](docs/deploy.md). The API is described in [docs/api.md](docs/api.md), and adding or approving creators in [docs/content.md](docs/content.md).

## Disclaimer

This is an independent, fan-made game. It is not affiliated with, endorsed by, or connected to TikTok, ByteDance, or any creator featured in it. Bios are public profile text, shown only so players can recognise who they belong to, and all names and trademarks belong to their owners. If you're a creator and want your profile removed, open an issue.

## License

MIT

Bug reports and suggestions welcome — open an issue.
