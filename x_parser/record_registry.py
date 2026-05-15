from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RecordProfile:
    stem: str
    loader_kind: str  # "auto" | "plain_json" | "objects_extract"
    top_level_key_hint: str | None = None


MARKER_STEMS = {
    "direct-messages",
    "deleted-direct-messages",
    "direct-messages-group",
    "deleted-direct-messages-group",
    "tweets",
    "deleted-tweets",
    "tweet-headers",
    "deleted-tweet-headers",
}


def build_record_profiles(stems: list[str]) -> dict[str, RecordProfile]:
    profiles: dict[str, RecordProfile] = {}
    for stem in stems:
        if stem in MARKER_STEMS:
            profiles[stem] = RecordProfile(stem=stem, loader_kind="objects_extract")
        else:
            profiles[stem] = RecordProfile(stem=stem, loader_kind="auto")
    return profiles

