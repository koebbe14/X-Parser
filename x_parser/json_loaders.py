from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class LoadResult:
    ok: bool
    data: object | None
    error: str | None = None


def load_json(text: str) -> LoadResult:
    try:
        return LoadResult(ok=True, data=json.loads(text), error=None)
    except Exception as e:
        return LoadResult(ok=False, data=None, error=str(e))


def extract_top_level_json_objects(text: str) -> list[dict]:
    """
    Extract `{ ... }` objects from an arbitrary text blob by balanced braces.

    Works on marker-delimited X exports that are not strict JSON as a whole.
    """
    objs: list[dict] = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    depth = 0
    start = None

    while i < n:
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}":
                if depth > 0:
                    depth -= 1
                    if depth == 0 and start is not None:
                        frag = text[start : i + 1]
                        try:
                            val = json.loads(frag)
                            if isinstance(val, dict):
                                objs.append(val)
                        except Exception:
                            # ignore fragment parse failures
                            pass
                        start = None
        i += 1

    return objs


def parse_x_export_body(body: str) -> LoadResult:
    """
    Best-effort parser:
    - if it's valid JSON -> return it
    - else extract top-level JSON objects (marker-delimited) and return list
    """
    res = load_json(body)
    if res.ok:
        return res
    objs = extract_top_level_json_objects(body)
    if objs:
        return LoadResult(ok=True, data=objs, error=None)
    return res

