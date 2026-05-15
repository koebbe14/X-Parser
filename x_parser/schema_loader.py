from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

from .value_format import bool_display


@dataclass(frozen=True)
class SchemaColumn:
    header: str
    json_path: str
    description: str


@dataclass(frozen=True)
class StemSchema:
    stem: str
    columns: list[SchemaColumn]


_SECTION_RE = re.compile(r"^###\s+(?P<title>.+?)\s*$")
_TABLE_ROW_RE = re.compile(r"^\|\s*(?P<c1>[^|]+?)\s*\|\s*(?P<c2>[^|]+?)\s*\|\s*(?P<c3>[^|]+?)\s*\|")


def _stem_candidates_from_title(title: str) -> list[str]:
    """
    Convert a section title like:
      'account.txt / account-limited.txt'
    into stems: ['account', 'account-limited'].
    """
    parts = [p.strip() for p in title.split("/") if p.strip()]
    out: list[str] = []
    for p in parts:
        # remove parenthetical notes
        p2 = p.split("(", 1)[0].strip()
        # handle 'foo.txt' or 'deleted-foo.txt'
        toks = [t.strip() for t in p2.split() if t.strip()]
        if not toks:
            continue
        name = toks[0]
        if name.lower().endswith(".txt"):
            name = name[:-4]
        out.append(name)
    # de-dupe while preserving order
    seen: set[str] = set()
    out2: list[str] = []
    for s in out:
        if s and s not in seen:
            seen.add(s)
            out2.append(s)
    return out2


def load_extended_schema(schema_path: str) -> dict[str, StemSchema]:
    """
    Parse the extended schema markdown into a per-stem mapping.
    Expected format per section:
      ### <file>.txt
      | Column Header | JSON Path | Description | ... |
    """
    if not schema_path or not os.path.isfile(schema_path):
        return {}
    text = ""
    try:
        text = open(schema_path, "r", encoding="utf-8", errors="replace").read()
    except Exception:
        return {}

    out: dict[str, StemSchema] = {}
    current_stems: list[str] = []
    collecting = False
    cols_accum: list[SchemaColumn] = []

    def flush():
        nonlocal cols_accum
        if not current_stems or not cols_accum:
            cols_accum = []
            return
        for stem in current_stems:
            # Merge if duplicates: prefer first occurrence, append new headers.
            existing = out.get(stem)
            if existing is None:
                out[stem] = StemSchema(stem=stem, columns=list(cols_accum))
            else:
                seen_h = {c.header for c in existing.columns}
                merged = list(existing.columns)
                for c in cols_accum:
                    if c.header not in seen_h:
                        merged.append(c)
                        seen_h.add(c.header)
                out[stem] = StemSchema(stem=stem, columns=merged)
        cols_accum = []

    for line in text.splitlines():
        m = _SECTION_RE.match(line)
        if m:
            flush()
            title = m.group("title").strip()
            current_stems = _stem_candidates_from_title(title)
            collecting = False
            continue

        if not current_stems:
            continue

        # table header begins collection
        if line.strip().startswith("|") and "Column Header" in line and "JSON Path" in line:
            collecting = True
            continue

        if not collecting:
            continue

        # skip delimiter row like |---|---|
        if line.strip().startswith("|") and set(line.replace("|", "").strip()) <= {"-", " "}:
            continue

        rm = _TABLE_ROW_RE.match(line)
        if not rm:
            # end of table when a non-row is encountered
            if cols_accum:
                collecting = False
            continue

        header = rm.group("c1").strip().strip("*").strip()
        jpath = rm.group("c2").strip()
        desc = rm.group("c3").strip()
        # Clean backticks
        if jpath.startswith("`") and jpath.endswith("`"):
            jpath = jpath[1:-1]
        if header.startswith("**") and header.endswith("**"):
            header = header.strip("*").strip()
        cols_accum.append(SchemaColumn(header=header, json_path=jpath, description=desc))

    flush()
    return out


def merge_schema_maps(*maps: dict[str, StemSchema]) -> dict[str, StemSchema]:
    """
    Merge schema maps. Later maps win on (header, json_path, description) for the same header.
    Column order: keep first-seen order; append new columns at the end.
    """
    out: dict[str, StemSchema] = {}
    for m in maps:
        if not isinstance(m, dict):
            continue
        for stem, schema in m.items():
            if not schema or not isinstance(schema, StemSchema):
                continue
            cur = out.get(stem)
            if cur is None:
                out[stem] = schema
                continue
            by_header: dict[str, SchemaColumn] = {c.header: c for c in cur.columns}
            order: list[str] = [c.header for c in cur.columns]
            for c in schema.columns:
                if c.header not in by_header:
                    order.append(c.header)
                by_header[c.header] = c  # override/update
            out[stem] = StemSchema(stem=stem, columns=[by_header[h] for h in order if h in by_header])
    return out


def load_combined_schema(*schema_paths: str) -> dict[str, StemSchema]:
    """
    Load and merge multiple schema markdown files.
    Later files override earlier ones when headers collide.
    """
    maps = [load_extended_schema(p) for p in schema_paths if p]
    return merge_schema_maps(*maps)


def _split_path(path: str) -> list[str]:
    return [p for p in str(path or "").strip().split(".") if p]


def extract_path_value(root: object, path: str) -> str:
    """
    Best-effort dot-path extractor with basic [] support.

    Rules:
    - 'a.b.c' walks dict keys
    - 'arr[]' iterates list at key 'arr' and joins primitives with '; '
    - 'arr[].x' extracts x from each dict element and joins with '; ' (unique, stable order)
    """
    if root is None:
        return ""
    if not path:
        return ""
    cur: object = root
    parts = _split_path(path)
    if not parts:
        return ""

    def join_vals(vals: list[object]) -> str:
        out: list[str] = []
        seen: set[str] = set()
        for v in vals:
            if v is None:
                continue
            if isinstance(v, bool):
                s = bool_display(v)
            elif isinstance(v, (str, int, float)):
                s = str(v)
            else:
                s = str(v)
            if not s.strip():
                continue
            if s in seen:
                continue
            seen.add(s)
            out.append(s)
        return "; ".join(out)

    i = 0
    while i < len(parts):
        p = parts[i]
        is_list = p.endswith("[]")
        key = p[:-2] if is_list else p

        if isinstance(cur, dict):
            cur = cur.get(key)
        else:
            return ""

        if is_list:
            if not isinstance(cur, list):
                return ""
            # If this is the end, join primitives.
            if i == len(parts) - 1:
                return join_vals(cur)
            # Otherwise map the rest of the path over each element.
            rest = ".".join(parts[i + 1 :])
            vals: list[object] = []
            for item in cur:
                if rest:
                    vals.append(extract_path_value(item, rest))
                else:
                    vals.append(item)
            return join_vals(vals)

        i += 1

    if cur is None:
        return ""
    if isinstance(cur, bool):
        return bool_display(cur)
    if isinstance(cur, (str, int, float)):
        return str(cur)
    # Prefer enum-like dicts with an originalName (e.g., grok-chat-item sender/mode)
    if isinstance(cur, dict):
        on = cur.get("originalName")
        if isinstance(on, bool):
            return bool_display(on)
        if isinstance(on, (str, int, float)) and str(on).strip():
            return str(on)
        try:
            return json.dumps(cur, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            return str(cur)
    if isinstance(cur, list):
        # Join primitive lists; otherwise fall back to compact JSON for readability.
        if all(isinstance(x, (str, int, float, bool)) or x is None for x in cur):
            return join_vals(cur)
        try:
            return json.dumps(cur, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            return str(cur)
    # Fallback for other types (e.g. datetime-ish)
    return str(cur)


def unwrap_singleton_wrapper(row: dict, *, schema_paths: list[str]) -> dict:
    """
    Many X exports wrap records as { "<stem>": { ... } }.
    The schema paths are usually written against the inner dict.
    If the row is a single-key dict and schema paths do not start with that key,
    unwrap to the inner dict.
    """
    if not isinstance(row, dict) or len(row) != 1:
        return row
    only_key = next(iter(row.keys()))
    only_val = row.get(only_key)
    if not isinstance(only_val, dict):
        return row
    prefix = str(only_key) + "."
    if any(str(p).startswith(prefix) for p in schema_paths if p):
        return row
    return only_val

