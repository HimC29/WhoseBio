"""Scrape public TikTok profiles into the creators table for review.

Typical use:
    .venv/bin/python data/scrape_tiktok.py --discover
    .venv/bin/python data/scrape_tiktok.py --review

--discover seeds candidates from Wikipedia's list of most-followed TikTok
accounts (skipping brand accounts) and merges them with data/candidates.txt.

New creators are inserted with approved = 0, so they stay hidden from the
game until reviewed. Existing creators only have their public profile fields
refreshed; niche, aliases, approved and used_on are never changed.

Requires the optional scraper dependency:
    pip install -r requirements-scraper.txt
    playwright install chromium
"""

import argparse
import csv
import json
import random
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

from load_creators import SCHEMA

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "whosebio.db"
DEFAULT_HANDLES = BASE_DIR / "candidates.txt"

WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKI_LIST_PAGE = "List_of_most-followed_TikTok_accounts"
USER_AGENT = "WhoseBioScraper/1.0 (local data-prep tool)"

BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MIN_FOLLOWERS = 1_000_000
MAIN_FOLLOWERS = 10_000_000

PROFILE_JS = """
() => {
  const el = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
  if (!el) return { error: 'profile data not found' };
  try {
    const data = JSON.parse(el.textContent || '');
    const detail = data['__DEFAULT_SCOPE__']?.['webapp.user-detail'];
    if (!detail) return { error: 'user detail missing' };
    const user = detail.userInfo?.user;
    const stats = detail.userInfo?.stats;
    if (!user) {
      return { error: detail.statusMsg || detail.statusCode || 'user not found' };
    }
    return {
      uniqueId: user.uniqueId || '',
      nickname: user.nickname || '',
      signature: user.signature || '',
      verified: Boolean(user.verified),
      privateAccount: Boolean(user.privateAccount),
      followerCount: stats?.followerCount ?? null,
    };
  } catch (err) {
    return { error: 'could not parse profile data' };
  }
}
"""


def normalize_handle(raw):
    value = raw.strip()
    if not value or value.startswith("#"):
        return None
    if "tiktok.com/@" in value:
        value = value.split("tiktok.com/@", 1)[1]
        value = re.split(r"[/?#]", value, maxsplit=1)[0]
    value = value.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9._]+", value):
        return None
    return value.lower()


def read_candidate_file(path):
    handles = []
    if not path.is_file():
        return handles
    for line in path.read_text(encoding="utf-8").splitlines():
        handle = normalize_handle(line)
        if handle:
            handles.append(handle)
    return handles


class WikiTableParser(HTMLParser):
    """Extract rows from the first wikitable on the Wikipedia page."""

    def __init__(self):
        super().__init__()
        self.in_table = False
        self.depth = 0
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            if not self.in_table and "wikitable" in attrs.get("class", ""):
                self.in_table = True
                self.depth = 1
            elif self.in_table:
                self.depth += 1
        elif self.in_table:
            if tag == "tr":
                self.row = []
            elif tag in ("td", "th") and self.row is not None:
                self.cell = {
                    "tag": tag,
                    "text": "",
                    "links": [],
                    "attrs": attrs,
                }
            elif tag == "a" and self.cell is not None:
                href = attrs.get("href", "")
                if href:
                    self.cell["links"].append(href)

    def handle_endtag(self, tag):
        if not self.in_table:
            return
        if tag == "table":
            self.depth -= 1
            if self.depth == 0:
                self.in_table = False
        elif tag in ("td", "th") and self.cell is not None:
            self.cell["text"] = " ".join(self.cell["text"].split())
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.in_table and self.cell is not None:
            self.cell["text"] += data


def discover_from_wikipedia():
    """Return handle -> metadata from Wikipedia's most-followed TikTok list."""
    params = urllib.parse.urlencode(
        {
            "action": "parse",
            "page": WIKI_LIST_PAGE,
            "prop": "text",
            "format": "json",
            "formatversion": "2",
        }
    )
    request = urllib.request.Request(
        f"{WIKI_API}?{params}", headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)

    parser = WikiTableParser()
    parser.feed(payload["parse"]["text"])

    discovered = {}
    for row in parser.rows:
        if not row or len(row) < 6:
            continue
        if not row[0]["text"].strip().isdigit():
            continue
        handle = None
        for link in row[1]["links"]:
            match = re.search(r"tiktok\.com/@([A-Za-z0-9._]+)", link)
            if match:
                handle = match.group(1).lower()
                break
        if not handle:
            handle = normalize_handle(row[1]["text"])
        if not handle:
            continue

        brand = (
            row[3]["attrs"].get("data-sort-value", "").lower() == "yes"
            or row[3]["text"].strip().lower() == "yes"
        )
        if brand:
            continue

        owner = row[2]["text"].strip()
        wiki_title = None
        for link in row[2]["links"]:
            if link.startswith("/wiki/"):
                wiki_title = urllib.parse.unquote(link.removeprefix("/wiki/"))
                break

        discovered[handle] = {
            "owner": owner,
            "description": row[6]["text"].strip() if len(row) > 6 else "",
            "wiki_title": wiki_title,
        }
    return discovered


def wikipedia_lookup(query):
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "list": "search",
            "srsearch": f'"{query}"',
            "srlimit": "1",
            "format": "json",
            "formatversion": "2",
        }
    )
    request = urllib.request.Request(
        f"{WIKI_API}?{params}", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except (OSError, ValueError):
        return None
    hits = payload.get("query", {}).get("search", [])
    return hits[0].get("title") if hits else None


def normalize_text(value):
    value = value.lower().replace("\u2019", "'")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def bio_reveals_identity(bio, display_name, handle):
    bio_lower = bio.lower()
    if handle and handle.lower() in bio_lower:
        return True
    bio_norm = normalize_text(bio)
    name_norm = normalize_text(display_name)
    if len(name_norm.replace(" ", "")) >= 4 and name_norm in bio_norm:
        return True
    tokens = [token for token in name_norm.split() if len(token) >= 5]
    bio_words = set(bio_norm.split())
    return any(token in bio_words for token in tokens)


def format_followers(count):
    if count is None:
        return "?"
    if count >= 1_000_000:
        value = f"{count / 1_000_000:.1f}".removesuffix(".0")
        return f"{value}M"
    if count >= 1_000:
        value = f"{count / 1_000:.1f}".removesuffix(".0")
        return f"{value}K"
    return str(count)


def evaluate_profile(profile, has_wiki, wikipedia_checked):
    """Return (accepted, flags) for a scraped profile."""
    followers = profile["follower_count"]
    flags = []

    if profile["private"]:
        return False, ["private account"]
    if not profile["bio"].strip():
        return False, ["empty bio"]
    if followers is None:
        return False, ["no follower count"]

    if followers < MIN_FOLLOWERS:
        if wikipedia_checked and not has_wiki:
            return False, ["under 1M and no Wikipedia page"]
        flags.append("under 1M - exceptional only")

    if followers < MAIN_FOLLOWERS:
        if wikipedia_checked and not has_wiki:
            flags.append("no Wikipedia page")
        if not wikipedia_checked:
            flags.append("needs external fame check")
        if not profile["verified"]:
            flags.append("unverified")
    if bio_reveals_identity(profile["bio"], profile["display_name"], profile["handle"]):
        flags.append("bio mentions name/handle")

    return True, flags


def scrape_one(page, handle, attempts=2):
    url = f"https://www.tiktok.com/@{handle}"
    last_error = "unknown error"
    for attempt in range(1, attempts + 1):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_function(
                "() => document.getElementById("
                "'__UNIVERSAL_DATA_FOR_REHYDRATION__') !== null",
                timeout=15000,
            )
            data = page.evaluate(PROFILE_JS)
            if not data:
                last_error = "empty response"
            elif data.get("error"):
                last_error = data["error"]
                # A missing/blocked profile is not worth retrying immediately.
                if "not found" in str(last_error).lower():
                    return None, last_error
            else:
                follower_count = data.get("followerCount")
                try:
                    follower_count = (
                        int(follower_count) if follower_count is not None else None
                    )
                except (TypeError, ValueError):
                    follower_count = None
                return (
                    {
                        "handle": (data.get("uniqueId") or handle).lower(),
                        "display_name": (data.get("nickname") or "").strip(),
                        "bio": data.get("signature") or "",
                        "follower_count": follower_count,
                        "verified": bool(data.get("verified")),
                        "private": bool(data.get("privateAccount")),
                    },
                    None,
                )
        except Exception as exc:  # noqa: BLE001 - browser errors vary
            last_error = str(exc).splitlines()[0] or exc.__class__.__name__
        if attempt < attempts:
            time.sleep(4 * attempt)
    return None, last_error


def ensure_schema(conn):
    conn.executescript(SCHEMA)


def existing_handles(conn):
    return {
        row[0]
        for row in conn.execute(
            "SELECT handle FROM creators WHERE platform = 'tiktok'"
        )
    }


def insert_creator(conn, profile, scraped_at):
    conn.execute(
        """
        INSERT INTO creators
            (handle, platform, display_name, bio, follower_count, verified,
             niche, aliases, approved, used_on, scraped_at)
        VALUES (?, 'tiktok', ?, ?, ?, ?, NULL, NULL, 0, NULL, ?)
        """,
        (
            profile["handle"],
            profile["display_name"],
            profile["bio"],
            profile["follower_count"],
            1 if profile["verified"] else 0,
            scraped_at,
        ),
    )


def refresh_creator(conn, profile, scraped_at):
    conn.execute(
        """
        UPDATE creators
        SET display_name = ?, bio = ?, follower_count = ?, verified = ?,
            scraped_at = ?
        WHERE handle = ? AND platform = 'tiktok'
        """,
        (
            profile["display_name"],
            profile["bio"],
            profile["follower_count"],
            1 if profile["verified"] else 0,
            scraped_at,
            profile["handle"],
        ),
    )


CSV_FIELDS = [
    "handle",
    "platform",
    "display_name",
    "bio",
    "follower_count",
    "verified",
    "niche",
    "aliases",
]


def export_csv(conn, path):
    rows = conn.execute(
        """
        SELECT handle, platform, display_name, bio, follower_count, verified,
               niche, aliases
        FROM creators
        WHERE approved = 1
        ORDER BY handle
        """
    ).fetchall()
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for (
            handle,
            platform,
            display_name,
            bio,
            follower_count,
            verified,
            niche,
            aliases,
        ) in rows:
            writer.writerow(
                {
                    "handle": handle,
                    "platform": platform,
                    "display_name": display_name,
                    "bio": bio,
                    "follower_count": "" if follower_count is None else follower_count,
                    "verified": "TRUE" if verified else "FALSE",
                    "niche": niche or "",
                    "aliases": aliases or "",
                }
            )
    return len(rows)


def show_review(conn):
    rows = conn.execute(
        """
        SELECT handle, display_name, follower_count, verified, niche, aliases
        FROM creators
        WHERE approved = 0
        ORDER BY follower_count DESC, handle
        """
    ).fetchall()
    print(f"{len(rows)} creators pending review (approved = 0).")
    if not rows:
        return
    print(f"{'handle':<26} {'name':<26} {'followers':>9} {'ver':<3} niche")
    print("-" * 80)
    for handle, name, followers, verified, niche, _aliases in rows:
        print(
            f"{handle:<26} {name[:25]:<26} {format_followers(followers):>9} "
            f"{'yes' if verified else 'no':<3} {niche or ''}"
        )
    print("\nSet niche/aliases and approve with sqlite3, for example:")
    print(
        "  sqlite3 data/whosebio.db \"UPDATE creators SET niche = 'comedy', "
        "aliases = 'Real Name', approved = 1 WHERE handle = 'handle';\""
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--handles",
        type=Path,
        default=DEFAULT_HANDLES,
        help=f"candidate file (default: {DEFAULT_HANDLES})",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help=f"SQLite database (default: {DEFAULT_DB})",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="merge in non-brand handles from Wikipedia's most-followed list",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="only process the first N handles after merging",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=2.5,
        help="seconds between profile requests before jitter (default: 2.5)",
    )
    parser.add_argument(
        "--no-wikipedia",
        action="store_true",
        help="skip the Wikipedia fame check for manual candidates",
    )
    parser.add_argument(
        "--review",
        action="store_true",
        help="show creators pending approval and exit",
    )
    parser.add_argument(
        "--export-csv",
        type=Path,
        default=None,
        help="export approved creators to this CSV path and exit",
    )
    args = parser.parse_args(argv)

    conn = sqlite3.connect(args.db, timeout=10)
    try:
        ensure_schema(conn)
        if args.export_csv:
            count = export_csv(conn, args.export_csv)
            print(f"Exported {count} approved creators to {args.export_csv}")
            return 0
        if args.review:
            show_review(conn)
            return 0

        handles = read_candidate_file(args.handles)
        meta = {}
        if args.discover:
            try:
                discovered = discover_from_wikipedia()
            except Exception as exc:  # noqa: BLE001
                print(f"Wikipedia discovery failed: {exc}", file=sys.stderr)
                return 1
            print(f"Discovered {len(discovered)} non-brand accounts on Wikipedia.")
            for handle, info in discovered.items():
                meta[handle] = info

        seen = set()
        ordered = []
        for handle in [*handles, *meta.keys()]:
            if handle not in seen:
                seen.add(handle)
                ordered.append(handle)

        if args.limit is not None:
            ordered = ordered[: max(0, args.limit)]
        if not ordered:
            print(
                "No handles to scrape. Add handles to data/candidates.txt or "
                "run with --discover.",
                file=sys.stderr,
            )
            return 1

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print(
                "Playwright is not installed. Run:\n"
                "  pip install -r requirements-scraper.txt\n"
                "  playwright install chromium",
                file=sys.stderr,
            )
            return 1

        existing = existing_handles(conn)
        added = refreshed = skipped = failed = 0
        added_rows = []
        now = datetime.now(UTC).isoformat(timespec="seconds")

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=BROWSER_UA,
                locale="en-US",
                viewport={"width": 1280, "height": 900},
            )
            page = context.new_page()
            try:
                for index, handle in enumerate(ordered, start=1):
                    prefix = f"[{index}/{len(ordered)}] {handle}"
                    print(f"{prefix}: fetching...", flush=True)
                    profile, error = scrape_one(page, handle)
                    if error:
                        print(f"{prefix}: FAILED - {error}", flush=True)
                        failed += 1
                    else:
                        # Use the canonical handle TikTok returned.
                        canonical = profile["handle"]
                        profile["handle"] = canonical
                        info = meta.get(handle) or meta.get(canonical) or {}
                        has_wiki = bool(info.get("wiki_title"))
                        wikipedia_checked = not args.no_wikipedia
                        if (
                            wikipedia_checked
                            and not has_wiki
                            and not info
                            and profile["display_name"]
                        ):
                            title = wikipedia_lookup(profile["display_name"])
                            has_wiki = title is not None
                            if title:
                                info = {**info, "wiki_title": title}
                            time.sleep(0.3)

                        accepted, flags = evaluate_profile(
                            profile, has_wiki, wikipedia_checked
                        )
                        if not accepted:
                            print(
                                f"{prefix}: SKIPPED - {'; '.join(flags)}",
                                flush=True,
                            )
                            skipped += 1
                        else:
                            if canonical in existing:
                                refresh_creator(conn, profile, now)
                                refreshed += 1
                                state = "refreshed"
                            else:
                                insert_creator(conn, profile, now)
                                existing.add(canonical)
                                added += 1
                                state = "added (pending)"
                                added_rows.append((profile, has_wiki, flags))
                            verified_label = (
                                "verified" if profile["verified"] else "unverified"
                            )
                            print(
                                f"{prefix}: {state} - {profile['display_name']} "
                                f"({format_followers(profile['follower_count'])}, "
                                f"{verified_label})"
                                + (f" [flags: {'; '.join(flags)}]" if flags else ""),
                                flush=True,
                            )
                    conn.commit()
                    if index < len(ordered):
                        delay = max(0.0, args.delay)
                        time.sleep(delay + random.uniform(0.0, 0.8))
            finally:
                browser.close()

        print()
        print(
            f"Done: {added} added (pending review), {refreshed} refreshed, "
            f"{skipped} skipped, {failed} failed."
        )
        if added_rows:
            print("\nNew review queue (approved = 0):")
            print(
                f"{'handle':<26} {'name':<26} {'followers':>9} {'ver':<3} "
                f"{'wiki':<4} flags"
            )
            print("-" * 100)
            for profile, has_wiki, flags in added_rows:
                print(
                    f"{profile['handle']:<26} {profile['display_name'][:25]:<26} "
                    f"{format_followers(profile['follower_count']):>9} "
                    f"{'yes' if profile['verified'] else 'no':<3} "
                    f"{'yes' if has_wiki else 'no':<4} {'; '.join(flags)}"
                )
            print("\nReview with --review, then set niche/aliases and approved = 1.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
