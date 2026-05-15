from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TagDef:
    name: str
    color_hex: str


DEFAULT_TAGS: list[TagDef] = [
    TagDef("CSAM", "#ff6666"),
    TagDef("Evidence", "#ffff66"),
    TagDef("Of Interest", "#66ff66"),
    TagDef("Child Notable/Age Difficult", "#ffa500"),
]


def normalize_tag(name: str) -> str:
    return (name or "").strip()

