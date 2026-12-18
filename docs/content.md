# Creator content

Every daily puzzle is one row from the `creators` table. Add or update rows
with `data/creators.csv` and `data/load_creators.py`.

## CSV format

Columns, in any order:

| Column           | Required | Notes                                                        |
| ---------------- | -------- | ------------------------------------------------------------ |
| `handle`         | yes      | Lowercase TikTok handle without `@`; unique per platform    |
| `platform`       | yes      | `tiktok` for now                                             |
| `display_name`   | yes      | Shown when the answer is revealed, and its first letter is the `first_letter` hint |
| `bio`            | yes      | Rendered exactly as written, including line breaks and emoji |
| `follower_count` | no       | Whole number, no commas or units (`163000000`)               |
| `verified`       | yes      | `true` or `false`                                            |
| `niche`          | no       | Lowercase word used as the first hint (`comedy`, `food`, …)  |
| `aliases`        | no       | Extra search spellings separated by `|` (`Khaby Lame`)       |

Quote fields that contain commas, quotes, or line breaks:

```csv
handle,platform,display_name,bio,follower_count,verified,niche,aliases
"example","tiktok","Example Name","line one
line two 🎬",1200000,false,comedy,Alt Spelling|Another Spelling
```

## Loading and updating

From the repo root:

```bash
.venv/bin/python data/load_creators.py data/creators.csv data/whosebio.db
```

In production, point at the persistent database:

```bash
sudo -u whosebio /opt/whosebio/.venv/bin/python \
  /opt/whosebio/data/load_creators.py \
  /opt/whosebio/data/creators.csv \
  /var/lib/whosebio/whosebio.db
```

Re-running is safe. Existing rows are updated by `(handle, platform)` and
`approved` and `used_on` are never modified by the loader.

The loader stops on the first invalid row and commits nothing from that run.
After loading it prints a roster summary and warns when:

- there are no approved creators,
- every approved creator is verified, or
- there are fewer than 30 approved creators.

Data changes apply on the next request; you do not need to restart the server.
Today's creator stays the same once picked.

## Approving creators

New rows default to `approved = 1`. To hide one, without deleting their
history:

```bash
sqlite3 data/whosebio.db "UPDATE creators SET approved = 0 WHERE handle = 'handle.here';"
```

Do not unapprove today's creator while the puzzle is live.

## What makes a good roster

- **30+ approved creators** — with 10, the puzzle repeats every 10 days.
- **Some unverified creators** — the fourth hint (`verified`) currently reveals
  nothing because every approved creator is verified.
- **Varied niches, follower ranges, and initials** — the first three hints
  should narrow the list meaningfully.
- **Aliases** for common misspellings and real names, so the autocomplete is
  forgiving. Aliases are only used for searching, never shown as the answer.

## How `used_on` works

When the first request for a UTC day arrives, the server picks a random
approved creator with `used_on IS NULL` and writes today's date to their row.
When every approved creator has been used, the next picked creator has their
`used_on` cleared and starts a new cycle; the server skips the most recently
used creator when there is anyone else. `used_on` is the only record of which
creator ran on which day, so back up the database.
