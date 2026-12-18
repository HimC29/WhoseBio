"""Gunicorn settings for WhoseBio.

Usage (from the repo root):
    gunicorn -c gunicorn.conf.py app:app

Environment overrides:
    WHOSEBIO_BIND                 default 127.0.0.1:8000
    WEB_CONCURRENCY               default 2
    WHOSEBIO_LOG_LEVEL            default info
    WHOSEBIO_FORWARDED_ALLOW_IPS  default 127.0.0.1
"""

import os

bind = os.environ.get("WHOSEBIO_BIND", "127.0.0.1:8000")
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
worker_class = "sync"

timeout = 30
graceful_timeout = 30
keepalive = 5

# Recycle workers occasionally so long-running processes stay lean.
max_requests = 2000
max_requests_jitter = 200

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("WHOSEBIO_LOG_LEVEL", "info")

# Trust X-Forwarded-* headers only from the local reverse proxy.
forwarded_allow_ips = os.environ.get("WHOSEBIO_FORWARDED_ALLOW_IPS", "127.0.0.1")
