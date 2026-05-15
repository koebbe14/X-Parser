from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from .json_flatten import flatten_json


USER_ID_KEYS_RE = re.compile(
    r"(?:^|\.)(?:accountId|userId|senderId|recipientId|authorUserId|creatorUserId|byAccountId|memberId)$",
    re.I,
)

HANDLE_KEYS_RE = re.compile(r"(?:^|\.)(?:username|screenName|twitterScreenName)$", re.I)

USER_MANUAL_HANDLE_STEM = "user-manual"
USER_MANUAL_HANDLE_CONFIDENCE = 72


@dataclass
class HandleEvidence:
    user_id: str
    handle: str
    source_stem: str
    source_field: str
    confidence: int


@dataclass
class UserEntry:
    user_id: str
    preferred_handle: str | None
    evidence: list[HandleEvidence]
    occurrences: int


def _evidence_sort_key(ev: HandleEvidence) -> tuple:
    c = ev.confidence
    if ev.source_stem in ("account", "account-limited"):
        c = max(c, 100)
    elif ev.source_stem == "screen-name-change":
        c = max(c, 90)
    elif "periscope" in ev.source_stem:
        c = max(c, 70)
    return (-c, ev.handle.lower(), ev.source_stem)


def best_evidence_for_entry(entry: UserEntry) -> HandleEvidence | None:
    if not entry.evidence:
        return None
    return sorted(entry.evidence, key=_evidence_sort_key)[0]


def recompute_preferred_handle(entry: UserEntry) -> None:
    best = best_evidence_for_entry(entry)
    entry.preferred_handle = best.handle if best else None


def preferred_handle_evidence_source(entry: UserEntry) -> Literal["none", "production", "manual"]:
    """Whether the winning preferred handle came from manual Users-tab entry vs production scan."""
    if not entry.evidence or not (entry.preferred_handle and str(entry.preferred_handle).strip()):
        return "none"
    best = best_evidence_for_entry(entry)
    if not best:
        return "none"
    if best.source_stem == USER_MANUAL_HANDLE_STEM:
        return "manual"
    return "production"


def append_manual_handle_evidence(entry: UserEntry, handle: str, *, source_note: str = "Users tab") -> bool:
    """
    Add synthetic evidence typed by the user after a web lookup.
    Returns False if this (handle, stem, field) triple is already present.
    """
    stem = USER_MANUAL_HANDLE_STEM
    h = handle.strip().lstrip("@")
    if not h:
        return False
    note = source_note.strip() or "Users tab"
    key = (h.lower(), stem, note)
    for ev in entry.evidence:
        ek = (ev.handle.lower(), ev.source_stem, ev.source_field)
        if ek == key:
            return False
    entry.evidence.append(
        HandleEvidence(
            user_id=entry.user_id,
            handle=h,
            source_stem=stem,
            source_field=note,
            confidence=USER_MANUAL_HANDLE_CONFIDENCE,
        )
    )
    recompute_preferred_handle(entry)
    return True


def remove_all_manual_handle_evidence(entry: UserEntry) -> int:
    """Drop every user-manually-entered evidence row. Returns how many were removed."""
    stem = USER_MANUAL_HANDLE_STEM
    before = len(entry.evidence)
    entry.evidence = [e for e in entry.evidence if e.source_stem != stem]
    removed = before - len(entry.evidence)
    if removed:
        recompute_preferred_handle(entry)
    return removed


def _extract_rows(data: object) -> list[dict]:
    if data is None:
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def build_user_directory(datasets: dict[str, Any]) -> dict[str, UserEntry]:
    """
    Scan all datasets for user ids and handle evidence, producing a directory.
    """
    occurrences: dict[str, int] = {}
    evidence: dict[str, list[HandleEvidence]] = {}

    def add_evidence(uid: str, ev: HandleEvidence) -> None:
        key = (ev.handle.lower(), ev.source_stem, ev.source_field)
        for existing in evidence.setdefault(uid, []):
            ek = (existing.handle.lower(), existing.source_stem, existing.source_field)
            if ek == key:
                return
        evidence.setdefault(uid, []).append(ev)

    for stem, ds in datasets.items():
        data = getattr(ds, "data", None) if not isinstance(ds, dict) else ds.get("data")
        rows = _extract_rows(data)
        for row in rows:
            flat = flatten_json(row)

            ids_in_row: set[str] = set()
            for k, v in flat.items():
                if not v:
                    continue
                if USER_ID_KEYS_RE.search(k):
                    ids_in_row.add(v.strip())

            for uid in ids_in_row:
                occurrences[uid] = occurrences.get(uid, 0) + 1

            handles: list[tuple[str, str]] = []
            for k, v in flat.items():
                if not v:
                    continue
                if HANDLE_KEYS_RE.search(k):
                    handles.append((k, v.strip().lstrip("@")))

            for uid in ids_in_row:
                for field, handle in handles:
                    if not handle:
                        continue
                    ev = HandleEvidence(
                        user_id=uid,
                        handle=handle,
                        source_stem=stem,
                        source_field=field,
                        confidence=50,
                    )
                    add_evidence(uid, ev)

    directory: dict[str, UserEntry] = {}
    for uid, count in occurrences.items():
        evs = evidence.get(uid, [])
        for ev in evs:
            if ev.source_stem in ("account", "account-limited"):
                ev.confidence = 100
            elif ev.source_stem == "screen-name-change":
                ev.confidence = 90
            elif "periscope" in ev.source_stem:
                ev.confidence = 70

        preferred = None
        if evs:
            preferred = sorted(evs, key=_evidence_sort_key)[0].handle

        directory[uid] = UserEntry(user_id=uid, preferred_handle=preferred, evidence=evs, occurrences=count)

    return directory
