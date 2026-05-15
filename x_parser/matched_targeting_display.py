"""Human-readable lines for impressionAttributes.matchedTargetingCriteria."""

from __future__ import annotations

import json
from typing import Any

# Internal table / CSV column id (must match header label; see SimpleTableModel.headerData fallback).
TARGETING_CRITERIA_COLUMN = "Targeting Criteria"


def format_matched_targeting_criteria(crit: Any) -> str:
    """
    X exports typically use a list of { "targetingType": "...", "targetingValue": "..." }.
    Falls back to compact JSON if the structure differs.
    """
    if not isinstance(crit, list) or not crit:
        return ""

    parts: list[str] = []
    for item in crit:
        if not isinstance(item, dict):
            return _json_fallback(crit)
        t = item.get("targetingType")
        v = item.get("targetingValue")
        ts = _scalar_to_label(t)
        vs = _value_to_label(v)
        if ts and vs:
            parts.append(f"{ts}: {vs}")
        elif ts:
            parts.append(ts)
        elif vs:
            parts.append(vs)
        elif item:
            return _json_fallback(crit)

    if not parts:
        return _json_fallback(crit)
    return "; ".join(parts)


def _scalar_to_label(x: Any) -> str:
    if x is None:
        return ""
    if isinstance(x, str):
        return x.strip()
    if isinstance(x, (int, float, bool)):
        return str(x)
    return ""


def _value_to_label(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (int, float, bool)):
        return str(v)
    try:
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return str(v)


def _json_fallback(crit: Any) -> str:
    try:
        return json.dumps(crit, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return str(crit)
