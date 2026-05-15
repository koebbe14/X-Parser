"""Tweet row enrichment and column layout for the Tweets tab timeline."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from ..media_index import MediaIndex
from ..value_format import bool_display


def parse_created_at(s: str) -> datetime | None:
    if not s:
        return None
    s = str(s).strip()
    try:
        return parsedate_to_datetime(s)
    except Exception:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        pass
    try:
        return datetime.strptime(s, "%m-%d-%Y %H:%M:%S")
    except Exception:
        pass
    return None


_EXPLICIT_HINT_RE = re.compile(
    r"\b(throb|nsfw|nude|porn|xxx|explicit|onlyfans|sex|fetish)\b",
    re.I,
)

_RT_PREFIX_RE = re.compile(r"^RT @([A-Za-z0-9_]{1,20}):\s*")


def strip_html_source(src: str) -> str:
    if not src:
        return ""
    m = re.search(r">([^<]+)</a>", src, re.I)
    if m:
        return m.group(1).strip()
    return re.sub(r"<[^>]+>", "", str(src)).strip()


def _retweet_source_ids_from_media(tw: dict) -> tuple[str, str]:
    """
    Best-effort: return (source_status_id_str, source_user_id_str) from any media entity.
    In many export formats, retweets carry these fields instead of nesting `retweeted_status`.
    """
    ee = tw.get("extended_entities") if isinstance(tw.get("extended_entities"), dict) else {}
    ent = tw.get("entities") if isinstance(tw.get("entities"), dict) else {}
    for block in (ee.get("media"), ent.get("media")):
        if not isinstance(block, list):
            continue
        for m in block:
            if not isinstance(m, dict):
                continue
            sid = (
                m.get("source_status_id_str")
                or m.get("source_status_id")
                or ""
            )
            uid = (
                m.get("source_user_id_str")
                or m.get("source_user_id")
                or ""
            )
            if sid or uid:
                return str(sid or ""), str(uid or "")
    return "", ""


def collect_tweet_media(tw: dict) -> tuple[list[str], list[str], str, str]:
    """URLs, media types, summary type, first source_status_id_str."""
    urls: list[str] = []
    types: list[str] = []
    source_tid = ""

    def walk_media(block: object) -> None:
        nonlocal source_tid
        if not isinstance(block, list):
            return
        for m in block:
            if not isinstance(m, dict):
                continue
            u = m.get("media_url_https") or m.get("media_url")
            if u and str(u) not in urls:
                urls.append(str(u))
            t = m.get("type")
            if t:
                types.append(str(t))
            sid = m.get("source_status_id_str")
            if sid and not source_tid:
                source_tid = str(sid)

    ee = tw.get("extended_entities") if isinstance(tw.get("extended_entities"), dict) else {}
    ent = tw.get("entities") if isinstance(tw.get("entities"), dict) else {}
    walk_media(ee.get("media"))
    walk_media(ent.get("media"))

    if not source_tid:
        for m in ee.get("media") or []:
            if isinstance(m, dict) and m.get("source_status_id_str"):
                source_tid = str(m["source_status_id_str"])
                break

    uniq_types = list(dict.fromkeys(types))
    if not uniq_types:
        summary = ""
    elif len(uniq_types) == 1:
        summary = uniq_types[0]
    else:
        summary = "mixed"
    return urls, types, summary, source_tid


def _intish(v: object) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        try:
            return int(v)
        except Exception:
            return None
    s = str(v).strip()
    if not s:
        return None
    if s.isdigit() or (s.startswith("-") and s[1:].isdigit()):
        try:
            return int(s)
        except Exception:
            return None
    return None


def _boolish(v: object) -> bool | None:
    if v is True or v is False:
        return bool(v)
    if v is None:
        return None
    s = str(v).strip().lower()
    if s in ("true", "1", "yes", "y"):
        return True
    if s in ("false", "0", "no", "n"):
        return False
    return None


def _edit_chain_fields(tw: dict) -> tuple[bool, list[str]]:
    """
    Extract edit chain ids from multiple known shapes.
    Returns: (has_history, edit_tweet_ids)

    Notes:
    - In many X exports, `edit_info.initial.editTweetIds` is present even for never-edited tweets
      (chain length == 1). Treat history as present only when chain length > 1 (or explicit edit list exists).
    """
    ei = tw.get("edit_info")
    if not isinstance(ei, dict):
        return False, []

    # Optional: some exports may include an explicit edits array.
    edits_obj = ei.get("edits")
    if isinstance(edits_obj, list) and edits_obj:
        # We don't attempt to decode per-edit contents here; presence implies history.
        return True, []

    base = ei.get("initial") if isinstance(ei.get("initial"), dict) else ei
    if not isinstance(base, dict):
        return False, []

    ids = base.get("editTweetIds") or base.get("edit_tweet_ids") or []
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list):
        return False, []
    out: list[str] = []
    for x in ids:
        s = str(x or "").strip()
        if s:
            out.append(s)
    return (len(out) > 1), out


def tweet_row_enrichment(tw: dict, *, media_files: list[str]) -> dict:
    """Flat enrichment fields for tweet timeline rows."""
    tid = str(tw.get("id_str", tw.get("id", "")))
    full_text = str(tw.get("full_text", tw.get("text", "")))
    created_raw = str(tw.get("created_at", ""))
    dt = parse_created_at(created_raw)
    if dt and dt.tzinfo is None:
        try:
            dt = dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
    created_fmt = dt.strftime("%m-%d-%Y %H:%M:%S") if dt else created_raw
    created_unix = str(int(dt.timestamp())) if dt else ""

    # Retweet classification (forensic-friendly):
    # - `tweet.retweeted` is viewer-state and can be unreliable/always false in exports.
    # - Prefer structural evidence: RT-prefix, nested retweeted_status (when present), and source_status_id on media.
    evid: list[str] = []
    m = _RT_PREFIX_RE.match(full_text.lstrip())
    if m:
        evid.append("rt_prefix")
    if tw.get("retweeted_status"):
        evid.append("retweeted_status")
    src_tid_media, src_uid_media = _retweet_source_ids_from_media(tw)
    if src_tid_media or src_uid_media:
        evid.append("source_status_id")
    is_rt = bool(evid)
    rt_user = ""
    rt_uid = ""
    mentions = (tw.get("entities") or {}).get("user_mentions") or []
    if isinstance(mentions, list) and mentions:
        m0 = mentions[0]
        if isinstance(m0, dict):
            rt_user = str(m0.get("screen_name", "") or "")
            rt_uid = str(m0.get("id_str", m0.get("id", "")) or "")
    if is_rt and not rt_user and m:
        rt_user = m.group(1)

    m_urls, _m_types, m_type_summary, orig_tid = collect_tweet_media(tw)
    m_count = max(len(m_urls), len(media_files)) if (m_urls or media_files) else 0
    media_urls_count = len(m_urls)
    media_files_count = len(media_files or [])

    viewer_rt = tw.get("retweeted")
    viewer_rt_s = ""
    if isinstance(viewer_rt, bool):
        viewer_rt_s = bool_display(viewer_rt)
    elif viewer_rt is not None:
        viewer_rt_s = str(viewer_rt)

    possibly_s = tw.get("possibly_sensitive")
    ps_s = ""
    if isinstance(possibly_s, bool):
        ps_s = bool_display(possibly_s)
    elif possibly_s is not None:
        ps_s = str(possibly_s)

    has_explicit = bool(possibly_s) or (
        bool(m_urls or media_files) and bool(_EXPLICIT_HINT_RE.search(full_text))
    )

    user = tw.get("user") if isinstance(tw.get("user"), dict) else {}
    screen = str(user.get("screen_name", "") or "")
    tweet_url = f"https://x.com/{screen}/status/{tid}" if screen and tid else ""

    lang = str(tw.get("lang", "") or "")
    fav_i = _intish(tw.get("favorite_count"))
    rt_i = _intish(tw.get("retweet_count"))
    fav_s = "" if fav_i is None else str(fav_i)
    rt_s = "" if rt_i is None else str(rt_i)
    has_edit_history, edit_ids = _edit_chain_fields(tw)
    if not has_edit_history:
        edited_cell = "No"
    else:
        # `editTweetIds` includes the original + each edited version; edits = max(0, len(chain)-1).
        if edit_ids:
            edits_n = max(0, len(edit_ids) - 1)
            chain = json.dumps(edit_ids, ensure_ascii=False)
            edited_cell = f"Yes ({edits_n} edit{'s' if edits_n != 1 else ''}): {chain}"
        else:
            edited_cell = "Yes"

    return {
        "tweet_id": tid,
        "created_at": created_fmt,
        "created_at_unix": created_unix,
        "is_retweet": bool_display(is_rt),
        "viewer_retweeted": viewer_rt_s,
        "retweeted_from_username": rt_user,
        "retweeted_from_user_id": rt_uid,
        # Back-compat: keep existing column name, but prefer media-derived source status id when present.
        "original_tweet_id": str(src_tid_media or orig_tid or ""),
        "full_text": full_text,
        "media_count": str(m_count) if m_count else "",
        "media_urls_count": str(media_urls_count) if media_urls_count else "",
        "media_files_count": str(media_files_count) if media_files_count else "",
        "media_type": m_type_summary,
        "media_urls": json.dumps(m_urls, ensure_ascii=False) if m_urls else "",
        "has_explicit_content": bool_display(has_explicit),
        "possibly_sensitive": ps_s,
        "source_app": strip_html_source(str(tw.get("source", "") or "")),
        "lang": lang,
        "favorite_count": fav_s,
        "retweet_count": rt_s,
        "tweet_url": tweet_url,
        "Edited?": edited_cell,
    }


TWEET_TIMELINE_COLUMNS = [
    "tweet_id",
    "created_at",
    "is_retweet",
    "retweeted_from_username",
    "retweeted_from_user_id",
    "original_tweet_id",
    "full_text",
    "media_type",
    "media_urls",
    "source_app",
    "favorite_count",
    "retweet_count",
    "Edited?",
    "media",
]


TWEET_COLUMN_HEADER_TOOLTIPS: dict[str, str] = {
    "tweet_id": "Numeric ID, Unique for each tweet.",
    "created_at": "Post time parsed from the tweet’s created_at field (MM-DD-YYYY HH:MM:SS)",
    "is_retweet": "Classification based on evidence such as “RT @” prefix, retweeted_status, and/or source_status_id on media",
    "retweeted_from_username": "For retweets, the @handle of the account whose tweet was retweeted",
    "retweeted_from_user_id": "User ID linked to the retweeted",
    "original_tweet_id": "original/source tweet ID inferred from media source_status_id",
    "full_text": "Full tweet body (includes RT prefix and links).",
    "media_type": "Summary of media kinds (photo, video, animated_gif, or mixed)",
    "media_urls": "Media URLs from the tweet (https media_url values)",
    "source_app": "Client label",
    "favorite_count": "Like/favorite count on the tweet at export time",
    "retweet_count": "Retweet count on the tweet at export time",
    "Edited?": "No if unedited. If edited, Yes plus number of edits and the editTweetIds chain",
    "media": "Thumbnails or placeholders for files found under this tweet’s media paths",
}


def row_calendar_datetime(r: dict) -> datetime | None:
    dt = parse_created_at(str(r.get("createdAt", "") or ""))
    if dt:
        return dt
    dt = parse_created_at(str(r.get("created_at", "") or ""))
    if dt:
        return dt
    u = str(r.get("created_at_unix", "") or "")
    if u.isdigit():
        try:
            return datetime.fromtimestamp(int(u), tz=timezone.utc)
        except Exception:
            return None
    return None


def row_sort_key(r: dict):
    u = str(r.get("created_at_unix", "") or "")
    if u.isdigit():
        return (0, int(u))
    return (1, str(r.get("createdAt", "") or ""))


def normalize_tweet_wrapper(raw: dict, media_index: MediaIndex | None) -> dict | None:
    """
    Build a normalized row dict from production JSON item (expects top-level 'tweet' or raw tweet-shaped dict).
    """
    tw: dict | None = None
    if "tweet" in raw and isinstance(raw["tweet"], dict):
        tw = raw["tweet"]
    elif "id_str" in raw or "full_text" in raw or "created_at" in raw:
        tw = raw
    if not tw:
        return None

    tid = str(tw.get("id_str", tw.get("id", "")))
    media_files: list[str] = []
    if tid and media_index:
        media_files = media_index.get("tweets_media", tid)
        if not media_files:
            media_files = media_index.get("community_tweet_media", tid)

    en = tweet_row_enrichment(tw, media_files=media_files)
    full = en["full_text"]
    user = tw.get("user") if isinstance(tw.get("user"), dict) else {}
    author = str(user.get("screen_name", "") or "")
    sender_label = f"@{author}" if author else ""

    return {
        "kind": "tweet",
        "author": author,
        "id": tid,
        "createdAt": str(tw.get("created_at", "")),
        **en,
        "sender": sender_label,
        "recipient": "",
        "text": full,
        "media": " " if media_files else "",
        "_media_paths": media_files,
        "_tags": set(),
        "_raw": tw,
    }
