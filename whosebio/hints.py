"""Hint values revealed after each wrong guess."""

from .config import HINT_ORDER


def follower_range(count):
    if count is None:
        return "unknown"
    if count >= 100_000_000:  # 100 million
        return "100M+"
    if count >= 10_000_000:  # 10 million
        return "10M-100M"
    if count >= 1_000_000:  # 1 million
        return "1M-10M"
    return "Under 1M"


def make_hint(creator, attempt, hint_order=HINT_ORDER):
    """Return {"type": ..., "value": ...} for this wrong attempt number."""
    hint_type = hint_order[attempt - 1]

    value = ""
    match hint_type:
        case "niche":
            value = creator["niche"] or "unknown"
        case "follower_range":
            value = follower_range(creator["follower_count"])
        case "first_letter":
            name = (creator["display_name"] or "").strip()
            value = name[0].upper() if name else "?"
        case "verified":
            value = bool(creator["verified"])

    return {"type": hint_type, "value": value}
