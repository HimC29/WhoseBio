# Deploying WhoseBio

The app is a Flask server with a SQLite database. In production it runs under
gunicorn on localhost, behind a reverse proxy that terminates HTTPS.

```
browser ──HTTPS──▶ nginx/Caddy ──HTTP──▶ gunicorn (127.0.0.1:8000) ──▶ SQLite file
```

## Requirements

- Python 3.11+ (tested on 3.14)
- A reverse proxy with TLS (nginx or Caddy)
- A persistent disk for the SQLite database

## Configuration

All settings are read from the environment at startup.

| Variable                      | Default                     | Notes                                              |
| ----------------------------- | --------------------------- | -------------------------------------------------- |
| `WHOSEBIO_DB`                 | `data/whosebio.db` in repo  | Use an absolute path on a persistent disk           |
| `WHOSEBIO_LAUNCH_DATE`        | `2026-12-18`                | UTC date for puzzle #1, `YYYY-MM-DD`                |
| `WHOSEBIO_SITE_URL`           | request origin              | Public `https://` origin for preview and canonical URLs |
| `WHOSEBIO_BIND`               | `127.0.0.1:8000`            | Gunicorn listen address                             |
| `WEB_CONCURRENCY`             | `2`                         | Gunicorn worker processes                           |
| `WHOSEBIO_LOG_LEVEL`          | `info`                      | Gunicorn log level                                  |
| `WHOSEBIO_FORWARDED_ALLOW_IPS`| `127.0.0.1`                 | Addresses allowed to send `X-Forwarded-*` headers   |
| `WHOSEBIO_DEBUG`             | unset                       | Set to `1` to enable Flask debug mode in the dev server |
| `PORT`                        | `5000`                      | Dev server only (`python app.py`); ignored by gunicorn |

If `WHOSEBIO_LAUNCH_DATE` is not a valid ISO date the app fails at startup.

## 1. Install

```bash
sudo useradd --system --home /opt/whosebio --shell /usr/sbin/nologin whosebio
sudo mkdir -p /opt/whosebio
# copy or clone the repo into /opt/whosebio
cd /opt/whosebio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## 2. Create the database on persistent storage

The database is gitignored and must be created on the server. It holds the
creator rows and `used_on`, which records which creator ran on which day.
Keep it on a persistent disk outside the deploy directory so a deploy cannot
wipe it.

```bash
sudo install -d -o whosebio -g whosebio /var/lib/whosebio
cd /opt/whosebio/data
sudo -u whosebio /opt/whosebio/.venv/bin/python \
  load_creators.py creators.csv /var/lib/whosebio/whosebio.db
```

The service user needs **write** access to the directory, not just the file:
SQLite creates a journal next to the database while writing. Re-running the
loader is safe and preserves `approved` and `used_on`. It prints roster
warnings when the content is too thin; see [content.md](content.md).

## 3. Environment file

Create `/etc/whosebio.env`, owned by root with mode `640`:

```ini
WHOSEBIO_DB=/var/lib/whosebio/whosebio.db
WHOSEBIO_LAUNCH_DATE=2026-12-18
WHOSEBIO_SITE_URL=https://whosebio.example.com
WHOSEBIO_BIND=127.0.0.1:8000
WEB_CONCURRENCY=2
WHOSEBIO_LOG_LEVEL=info
```

Set `WHOSEBIO_LAUNCH_DATE` to the UTC date you first go live so that day is
puzzle #1. If you change it later, day-to-day numbering shifts. Before that
date the site shows a pre-launch message and does not pick a creator, so it
is safe to open early.

Set `WHOSEBIO_SITE_URL` to the public HTTPS origin (no trailing slash). It is
used to build the canonical link and absolute Open Graph/Twitter image URLs
so link previews work. After deploying, check the page source for absolute
`og:image` and `twitter:image` URLs and confirm the favicon is reachable at
`/favicon.ico` and `/static/favicon-48x48.png`; Google Search picks up the
title, description, and favicon from these HTML links on its next crawl.

## 4. Run with gunicorn

Test from the repo root first:

```bash
set -a; . /etc/whosebio.env; set +a
.venv/bin/gunicorn -c gunicorn.conf.py app:app
curl -fsS http://127.0.0.1:8000/healthz
# {"ok":true}
```

`/healthz` returns `200 {"ok": true}` when the database is present and
readable, and `503 {"ok": false, "error": ...}` otherwise.

### systemd unit

Save as `/etc/systemd/system/whosebio.service`:

```ini
[Unit]
Description=WhoseBio daily game
After=network.target

[Service]
User=whosebio
Group=whosebio
WorkingDirectory=/opt/whosebio
EnvironmentFile=/etc/whosebio.env
ExecStart=/opt/whosebio/.venv/bin/gunicorn -c gunicorn.conf.py app:app
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now whosebio
sudo systemctl status whosebio
```

Several workers are safe: the daily pick is serialised in one SQLite
transaction, so every worker and every concurrent first request agrees on
today's creator.

## 5. Reverse proxy and HTTPS

Keep gunicorn bound to `127.0.0.1` and let the proxy own ports 80/443.
Example nginx site:

```nginx
# Optional: limit requests per IP in the http {} block.
# limit_req_zone $binary_remote_addr zone=whosebio:10m rate=5r/s;

server {
    listen 80;
    server_name whosebio.example.com;

    location / {
        # Optional: apply the zone above to all requests.
        # limit_req zone=whosebio burst=20 nodelay;

        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 16k;
    }
}
```

The app already sends security headers (CSP, `X-Content-Type-Options`,
`X-Frame-Options`, referrer and permissions policies, plus HSTS over HTTPS).
For rate limiting, use nginx's `limit_req` as shown rather than adding an
in-process limiter: it is shared across workers and protects the proxy itself.
For a small game, 5 requests/second per IP with a short burst is generous for
people and restrictive for scripts.

Then enable TLS, for example:

```bash
sudo certbot --nginx -d whosebio.example.com
```

Check from outside:

```bash
curl -fsS https://whosebio.example.com/healthz
```

## 6. Backups

The SQLite file is the only server-side state. Back it up with SQLite's
online backup command (safe while the app is running):

```bash
sudo install -d /var/backups/whosebio
sqlite3 /var/lib/whosebio/whosebio.db \
  ".backup '/var/backups/whosebio/whosebio-$(date +%F).db'"
```

Daily cron example (note the escaped `\%F` inside crontab):

```cron
0 3 * * * sqlite3 /var/lib/whosebio/whosebio.db ".backup '/var/backups/whosebio/whosebio-$(date +\%F).db'" && find /var/backups/whosebio -name '*.db' -mtime +30 -delete
```

Test a restore before you need it: copy a backup to a scratch path, set
`WHOSEBIO_DB` to it, and request `/api/daily`.

## 7. Deploying updates

```bash
# 1. Back up the database first (see above).
# 2. Update code and dependencies.
cd /opt/whosebio
git pull
.venv/bin/pip install -r requirements.txt
# 3. Restart and verify.
sudo systemctl restart whosebio
curl -fsS http://127.0.0.1:8000/healthz
```

If the new code changes the database schema, take a backup before the restart
and apply the migration while the service is stopped.

## Troubleshooting

| Symptom                          | Check                                                        |
| -------------------------------- | ------------------------------------------------------------ |
| `/healthz` returns 503           | `WHOSEBIO_DB` path exists and is readable by `whosebio`      |
| Service exits at startup         | `journalctl -u whosebio -n 50`; check env file and launch date |
| 502 from the proxy               | `systemctl status whosebio`; is gunicorn on `WHOSEBIO_BIND`? |
| Today's puzzle changes on reload | Database must be persistent and not re-created on deploy     |
