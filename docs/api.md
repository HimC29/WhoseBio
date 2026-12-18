# WhoseBio API

A daily guessing game: the player sees a creator's bio and tries to guess whose it is. The server holds all the answers. The client never receives the creator's name until the game is over.

## Design rules

1. **Guesses are sent by creator ID.** Players pick a name from the autocomplete, so the server never has to match free-text spellings. Aliases are only used to search the guess box.
2. **The server keeps no player state.** There are no accounts or sessions. The client sends the puzzle number and attempt number, and keeps its own progress in the browser (local storage).
3. **The answer is revealed only when the game ends** (a correct guess, or the last attempt used).
4. **The daily creator is chosen on the first request each day.** Inside one transaction the server picks a random approved creator with an empty `used_on`, saves today's date in `used_on`, and keeps it in memory for the rest of the day. Concurrent first requests wait for that transaction and get the same creator. When every approved creator has been used, a new cycle starts and the most recently used creator is skipped when possible. Adding creators later never changes past or future days.

## Constants

| Name         | Value                       |
| ------------ | --------------------------- |
| Max attempts | 5                                         |
| Launch date  | 2026-12-18 UTC, overridable with `WHOSEBIO_LAUNCH_DATE` |

Puzzle number = days since the launch date + 1.

Before launch (puzzle number < 1) no creator is chosen or marked used.
`/api/daily` returns `{"prelaunch": true, "launch_date": "YYYY-MM-DD"}` and
guesses are rejected with `503 no puzzle available`.

---

## GET /api/daily

Returns today's puzzle. No answer included.

**Response 200**

```json
{
  "puzzle": 12,
  "bio": "Alhamdulillah 🙏🏿\n\nIf u wanna laugh u r in the right place😎",
  "max_attempts": 5
}
```

The puzzle number is used in the share text, e.g. `WhoseBio #12`.

---

## GET /api/creators

Returns every guessable creator, for the autocomplete. The list is the same for all players, so it can be cached.

**Response 200**

```json
[
  { "id": 1, "name": "Khabane lame", "aliases": ["Khaby Lame"] },
  {
    "id": 9,
    "name": "charli d’amelio",
    "aliases": ["Charli D’Amelio", "Charli Damelio"]
  }
]
```

- `name` is the TikTok display name and is what the game shows.
- `aliases` are extra spellings the autocomplete should match. They are never shown as the answer.

---

## POST /api/guess

Checks one guess.

**Request body**

```json
{ "puzzle": 12, "creator_id": 9, "attempt": 1 }
```

| Field        | Meaning                                 |
| ------------ | --------------------------------------- |
| `puzzle`     | The puzzle number from `/api/daily`     |
| `creator_id` | The id of the creator the player picked |
| `attempt`    | Which guess this is, starting at 1      |

**Response 200, wrong guess (game continues)**

```json
{
  "correct": false,
  "game_over": false,
  "hint": { "type": "niche", "value": "comedy" }
}
```

**Response 200, correct guess, or last attempt used (game over)**

```json
{
  "correct": true,
  "game_over": true,
  "answer": {
    "name": "Khabane lame",
    "handle": "khaby.lame",
    "followers": 163000000
  }
}
```

`answer` is included only when `game_over` is true. If the last attempt is wrong, `correct` is `false` and `answer` is still returned.

### Hints

After a wrong guess, the server returns the hint for that attempt number:

| After wrong attempt | Hint type        | Example value |
| ------------------- | ---------------- | ------------- |
| 1                   | `niche`          | `"comedy"`    |
| 2                   | `follower_range` | `"100M+"`     |
| 3                   | `first_letter`   | `"K"`         |
| 4                   | `verified`       | `true`        |
| 5                   | none, game over  |               |

Follower range is calculated from `follower_count` in the database, not stored.

---

## Web pages and reports

### GET /report

The bug report and suggestion form. Optional query parameters `puzzle` and
`from` are carried into hidden fields so a report can say which puzzle and
screen it came from.

### POST /report

Form-encoded, not JSON. Fields:

| Field     | Meaning                                                        |
| --------- | -------------------------------------------------------------- |
| `kind`    | `bug`, `suggestion` or `other`                                  |
| `message` | Required, at most 2000 characters                              |
| `email`   | Optional contact address, at most 254 characters                |
| `t`       | Hidden render timestamp, used to reject instant bot submits     |
| `puzzle`  | Hidden puzzle number, stored as context                        |
| `from`    | Hidden source (`result`, `footer` or `report`), stored as context |
| `website` | Honeypot; anything here gets a success page and is discarded    |

A stored report redirects to `/report?sent=1`. Invalid input re-renders the
form with `400`. More than three submissions per ten minutes from one IP
returns `429`.

Reports are stored in the `reports` table **without the sender's IP address**.
An email, if given, is only used to reply and is deleted with the report.
Reports are pruned after 90 days.

### GET /admin/reports

HTTP Basic auth: the password is `WHOSEBIO_ADMIN_TOKEN` (the username is
ignored). Read-only list of the latest 200 reports. Returns `401` when the
token is unset or wrong.

---

## Errors

Errors return JSON: `{ "error": "message" }`

| Status | When                                                                               |
| ------ | ---------------------------------------------------------------------------------- |
| 400    | Missing or invalid fields, or `attempt` outside 1 to 5                             |
| 404    | Unknown `puzzle` (including a puzzle number in the future) or unknown `creator_id` |
| 500    | Unexpected server error                                                            |
| 503    | No approved creator is available for today's puzzle                                |

---

## Not in version 1

- `/api/random` for endless mode (needs a rule for avoiding repeats)
- Accounts, stats, and leaderboards
- Server-side streaks (streaks live in the browser at first)
- A platform hint (every creator is TikTok for now; add it when Instagram is added)

## Data source

SQLite database `whosebio.db`, table `creators`. Fields used by the API: `id`, `handle`, `platform`, `display_name`, `bio`, `follower_count`, `verified`, `niche`, `aliases` (separated by `|`), `approved`, `used_on`.
