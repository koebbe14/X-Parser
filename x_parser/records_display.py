from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any


def _tweet_body(raw_row: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(raw_row, dict):
        return None
    tw = raw_row.get("tweet")
    if isinstance(tw, dict):
        return tw
    return None


def should_hide_tweet_edit_info(stem: str, raw_row: dict[str, Any]) -> bool:
    """Hide edit_info subtree when the tweet was never edited (single edit id == tweet id)."""
    tw = _tweet_body(raw_row)
    if stem in ("tweets", "deleted-tweets", "tweet-headers", "deleted-tweet-headers"):
        if tw is None and isinstance(raw_row.get("tweet"), dict):
            tw = raw_row["tweet"]
        if tw is None and "edit_info" in raw_row:
            tw = raw_row
    elif tw is None:
        return False
    if not isinstance(tw, dict):
        return False
    einfo = tw.get("edit_info")
    if not isinstance(einfo, dict) or not einfo:
        return True  # nothing meaningful to show
    initial = einfo.get("initial")
    if not isinstance(initial, dict):
        return False
    ids = initial.get("editTweetIds")
    if not isinstance(ids, list) or len(ids) == 0:
        return True
    tid = str(tw.get("id_str") or tw.get("id") or "").strip()
    id_strs = [str(x).strip() for x in ids if x is not None]
    if len(id_strs) == 1 and tid and id_strs[0] == tid:
        return True
    return False


def filter_flattened_for_display(stem: str, flat: dict[str, str], raw_row: dict[str, Any]) -> dict[str, str]:
    """Remove keys that should not appear in the Records table for clarity."""
    out = dict(flat)
    if should_hide_tweet_edit_info(stem, raw_row):
        drop_prefixes = ("tweet.edit_info.", "tweet.edit_info")
        for k in list(out.keys()):
            if k == "tweet.edit_info" or k.startswith(drop_prefixes):
                del out[k]

    # Normalize times/dates for readability in the Records table.
    # Output format: MM-DD-YYYY HH:MM:SS
    for k, v in list(out.items()):
        out[k] = _format_datetime_str(v)
    return out


def format_epoch_millis(value: object) -> str:
    """
    Convert epoch milliseconds (as str/int) into: MM-DD-YYYY HH:MM:SS (UTC).

    Example: "1773609689025" -> "03-15-2026 19:...:..."
    """
    if value is None:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    if not s.isdigit():
        return ""
    try:
        ms = int(s)
        dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
        return dt.strftime("%m-%d-%Y %H:%M:%S")
    except Exception:
        return ""


_ISO_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
_ISO_SPACE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
_TWITTER_DT_RE = re.compile(r"^[A-Z][a-z]{2} [A-Z][a-z]{2} \d{1,2} \d{2}:\d{2}:\d{2} [+\-]\d{4} \d{4}$")


def _format_datetime_str(value: object) -> str:
    """
    Convert common X export date/time strings to: MM-DD-YYYY HH:MM:SS

    Supported examples:
    - 2026-03-16T02:35:52.071901323Z
    - 2026-02-06T02:56:50.514Z
    - 2026-03-08 12:21:57
    - Sun Mar 15 19:57:20 +0000 2026
    """
    if value is None:
        return ""
    s = str(value).strip()
    if not s:
        return s

    dt: datetime | None = None
    try:
        if _ISO_SPACE_RE.match(s):
            dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
            # treat as UTC-like; no offset provided
            dt = dt.replace(tzinfo=timezone.utc)
        elif _TWITTER_DT_RE.match(s):
            dt = datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y")
            dt = dt.astimezone(timezone.utc)
        elif _ISO_PREFIX_RE.match(s):
            # Python's fromisoformat doesn't accept 'Z'
            ss = s.replace("Z", "+00:00")
            # If nanoseconds are present (9 digits), trim to microseconds.
            if "." in ss:
                base, rest = ss.split(".", 1)
                frac = rest
                tz_part = ""
                if "+" in rest:
                    frac, tz_part = rest.split("+", 1)
                    tz_part = "+" + tz_part
                elif "-" in rest and rest.rfind("-") > 0:
                    # offset like -05:00
                    i = rest.rfind("-")
                    frac, tz_part = rest[:i], rest[i:]
                frac_digits = "".join(ch for ch in frac if ch.isdigit())
                if len(frac_digits) > 6:
                    frac_digits = frac_digits[:6]
                ss = base + "." + frac_digits + (tz_part or "")
            dt = datetime.fromisoformat(ss)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
    except Exception:
        dt = None

    if dt is None:
        return s
    return dt.strftime("%m-%d-%Y %H:%M:%S")
