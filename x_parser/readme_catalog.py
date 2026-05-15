from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RecordTypeInfo:
    stem: str  # e.g. "direct-messages"
    filename: str  # e.g. "direct-messages.txt"
    description: str


CONTENTS_RE = re.compile(r"^\s*/(?P<fname>[^:]+):\s*(?P<desc>.+?)\s*$")


def parse_readme_contents(readme_text: str) -> dict[str, RecordTypeInfo]:
    """
    Parse the README CONTENTS section (list of /file: description) into a registry keyed by stem.
    """
    out: dict[str, RecordTypeInfo] = {}
    for line in readme_text.splitlines():
        m = CONTENTS_RE.match(line)
        if not m:
            continue
        fname = m.group("fname").strip()
        desc = m.group("desc").strip()
        stem = fname[:-4] if fname.lower().endswith(".txt") else fname
        out[stem] = RecordTypeInfo(stem=stem, filename=fname, description=desc)
    return out


# Stable section order used by the glossary HTML generator / dialog nav tree.
GLOSSARY_CATEGORY_ORDER: tuple[str, ...] = (
    "Account & profile",
    "Advertising & monetization",
    "Commerce & shops",
    "Communications",
    "Discoverability / misc",
    "Engagement & graph",
    "Live & Spaces",
    "Moderation / community notes",
    "Posts & content",
    "Security & devices",
)


def categorize_stem(stem: str) -> str:
    s = stem.lower()
    if any(k in s for k in ("direct-message", "message-event", "grok", "audio-video-calls")):
        return "Communications"
    if any(k in s for k in ("tweet", "moment", "article")) or s in ("tweets", "community_tweet"):
        return "Posts & content"
    if any(k in s for k in ("account", "profile", "verified", "ageinfo", "screen-name-change", "timezone")):
        return "Account & profile"
    if any(k in s for k in ("follower", "following", "like", "block", "mute", "lists", "saved-search")):
        return "Engagement & graph"
    if s.startswith("ad-") or "ads" in s:
        return "Advertising & monetization"
    if any(k in s for k in ("catalog", "commerce", "product", "shop", "shopify")):
        return "Commerce & shops"
    if "community-note" in s:
        return "Moderation / community notes"
    if any(k in s for k in ("spaces", "periscope")):
        return "Live & Spaces"
    if any(k in s for k in ("ip-audit", "device", "sso", "key-registry")):
        return "Security & devices"
    return "Discoverability / misc"

