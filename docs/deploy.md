# Deploying WhoseBio

WhoseBio is a Flask app with a SQLite database. In production it runs under
gunicorn on localhost and is published through a **Cloudflare Tunnel** — no
open inbound ports, no nginx, no certbot.

```
browser ──HTTPS──▶ Cloudflare ──tunnel──▶ cloudflared ──HTTP──▶ gunicorn (127.0.0.1:8002) ──▶ SQLite
```

Examples use `whosebio.himc29.dev` and port `8002`; substitute your own. You
need Python 3.11+, a Cloudflare domain with an existing tunnel, and a
persistent disk for the database.

## 1. Install the app

```bash
sudo useradd --system --home /opt/whosebio --shell /usr/sbin/nologin whosebio
sudo mkdir -p /opt/whosebio
sudo chown "$USER":"$USER" /opt/whosebio
git clone <repo-url> /opt/whosebio
cd /opt/whosebio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sudo chmod -R a+rX /opt/whosebio   # the service user only needs read access
```

## 2. Create the database

```bash
sudo install -d -o whosebio -g whosebio /var/lib/whosebio
sudo -u whosebio /opt/whosebio/.venv/bin/python \
  /opt/whosebio/data/load_creators.py \
  /opt/whosebio/data/creators.csv \
  /var/lib/whosebio/whosebio.db
```

Keep the database outside the repo so a deploy cannot wipe it. The directory
must be writable by `whosebio` (SQLite creates a journal next to the file).
Re-running the loader preserves `approved` and `used_on`, and warns when the
roster is thin (see [content.md](content.md)).

## 3. Environment file

`/etc/whosebio.env`:

```ini
WHOSEBIO_DB=/var/lib/whosebio/whosebio.db
WHOSEBIO_SITE_URL=https://whosebio.himc29.dev
WHOSEBIO_LAUNCH_DATE=2026-12-19
WHOSEBIO_BIND=127.0.0.1:8002
WEB_CONCURRENCY=2
WHOSEBIO_LOG_LEVEL=info
WHOSEBIO_ADMIN_TOKEN=replace-with-a-long-random-token
```

```bash
sudo chown root:root /etc/whosebio.env
sudo chmod 640 /etc/whosebio.env
```

- `WHOSEBIO_LAUNCH_DATE`: UTC date of puzzle #1. Before it the site shows a
  pre-launch message and picks no creator, so it is safe to open early.
- `WHOSEBIO_SITE_URL`: public HTTPS origin, no trailing slash; used for
  canonical and absolute Open Graph/Twitter URLs.
- `WHOSEBIO_BIND`: must match the tunnel's `service` port. Pick a free one:
  `sudo ss -ltnp | grep ':8002'`.
- `WHOSEBIO_FORWARDED_ALLOW_IPS` defaults to `127.0.0.1`, trusting forwarded
  headers only from the local tunnel.
- `WHOSEBIO_ADMIN_TOKEN` protects `/admin/reports` (HTTP Basic, password only).
  Generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
  If it is unset, the admin view always returns `401`.

The app fails at startup if `WHOSEBIO_LAUNCH_DATE` is not a valid ISO date.

## 4. Run with gunicorn and systemd

`/etc/systemd/system/whosebio.service`:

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
sudo systemctl status whosebio --no-pager
curl -fsS http://127.0.0.1:8002/healthz
```

`/healthz` returns `200 {"ok": true}` when the database is readable, and
`503 {"ok": false, "error": ...}` otherwise. Multiple workers are safe: the
daily pick is one SQLite transaction.

## 5. Public HTTPS with Cloudflare Tunnel

If the tunnel already serves other sites, add a rule to
`/etc/cloudflared/config.yml`:

```yaml
tunnel: <TUNNEL_ID>
credentials-file: /etc/cloudflared/<TUNNEL_ID>.json
ingress:
  - hostname: whosebio.himc29.dev
    service: http://127.0.0.1:8002
  # ... other hostnames ...
  - service: http_status:404
```

The final `http_status:404` rule must stay last.

```bash
sudo cloudflared tunnel ingress validate
sudo systemctl restart cloudflared
```

Then add the DNS record in the Cloudflare dashboard (**DNS → Records**):

| Type  | Name       | Content                        | Proxy   |
| ----- | ---------- | ------------------------------ | ------- |
| CNAME | `whosebio` | `<TUNNEL_ID>.cfargotunnel.com`  | Proxied |

The dashboard is simpler than `cloudflared tunnel route dns`, which needs the
`cert.pem` from `cloudflared tunnel login`.

Check from outside:

```bash
curl -fsS https://whosebio.himc29.dev/healthz
```

Cloudflare terminates HTTPS; the app already sends CSP and the other security
headers (HSTS over HTTPS). For rate limiting, use a Cloudflare WAF rate-limiting
rule (e.g. 10 requests per 10 seconds per IP on `/api/*`) instead of an
in-process limiter.

## 6. Backups

The SQLite file is the only server-side state. SQLite's online backup is safe
while the app runs:

```bash
sudo install -d /var/backups/whosebio
sqlite3 /var/lib/whosebio/whosebio.db \
  ".backup '/var/backups/whosebio/whosebio-$(date +%F).db'"
```

Daily cron (note the escaped `\%F`):

```cron
0 3 * * * sqlite3 /var/lib/whosebio/whosebio.db ".backup '/var/backups/whosebio/whosebio-$(date +\%F).db'" && find /var/backups/whosebio -name '*.db' -mtime +30 -delete
```

## 7. Deploying updates

```bash
sqlite3 /var/lib/whosebio/whosebio.db \
  ".backup '/var/backups/whosebio/pre-deploy.db'"
cd /opt/whosebio
git pull
.venv/bin/pip install -r requirements.txt
sudo systemctl restart whosebio
curl -fsS http://127.0.0.1:8002/healthz
curl -fsS https://whosebio.himc29.dev/healthz
```

For a schema change, apply the migration while the service is stopped, after
the backup.

## Troubleshooting

| Symptom                          | Check                                                              |
| -------------------------------- | ------------------------------------------------------------------ |
| `/healthz` returns 503           | `WHOSEBIO_DB` exists and is readable by `whosebio`                 |
| Service exits at startup         | `journalctl -u whosebio -n 50`; check env file and launch date      |
| Connection refused on localhost  | `systemctl status whosebio`; is gunicorn on `WHOSEBIO_BIND`?        |
| Cloudflare 502 / 1033            | `systemctl status cloudflared`; ingress hostname and service port   |
| Domain does not resolve          | CNAME exists in the right zone, proxied (orange cloud)              |
| "Address already in use"         | `sudo ss -ltnp \| grep ':8002'`; pick a free port, update env + tunnel |
| Today's puzzle changes on reload | Database must be persistent and not re-created on deploy            |
