"""Environment-driven settings and game constants."""

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = BASE_DIR / "data" / "whosebio.db"
DEFAULT_LAUNCH_DATE = date(2026, 12, 18)  # puzzle #1

MAX_ATTEMPTS = 5
# The puzzle flips at midnight UTC (puzzle_number uses the UTC date).
RESET_LABEL = "00:00 UTC"
# Hint order: index 0 is shown after wrong attempt 1, and so on.
HINT_ORDER = ("niche", "follower_range", "first_letter", "verified")


@dataclass(frozen=True)
class Settings:
    """Runtime configuration, normally built from the environment."""

    db_path: Path = DEFAULT_DB_PATH
    launch_date: date = DEFAULT_LAUNCH_DATE
    site_url: str = ""
    admin_token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_path=_env_db_path(),
            launch_date=_env_launch_date(),
            site_url=_env_site_url(),
            admin_token=_env_admin_token(),
        )


def _env_db_path() -> Path:
    raw = os.environ.get("WHOSEBIO_DB")
    if not raw:
        return DEFAULT_DB_PATH
    return Path(raw).expanduser().resolve()


def _env_launch_date() -> date:
    raw = os.environ.get("WHOSEBIO_LAUNCH_DATE")
    if not raw:
        return DEFAULT_LAUNCH_DATE
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError(
            "WHOSEBIO_LAUNCH_DATE must be an ISO date such as 2026-12-18, "
            f"got {raw!r}"
        ) from None


def _env_site_url() -> str:
    raw = os.environ.get("WHOSEBIO_SITE_URL", "").strip()
    return raw.rstrip("/") if raw else ""


def _env_admin_token() -> str:
    return os.environ.get("WHOSEBIO_ADMIN_TOKEN", "").strip()
