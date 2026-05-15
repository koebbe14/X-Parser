from __future__ import annotations

from .value_format import bool_display


def flatten_json(obj: object, *, prefix: str = "", sep: str = ".") -> dict[str, str]:
    """
    Flatten JSON-like data into keypath -> string values.
    Lists are joined by '; ' if primitive, otherwise summarized.
    """
    out: dict[str, str] = {}

    def add(k: str, v: object) -> None:
        if v is None:
            return
        if isinstance(v, bool):
            out[k] = bool_display(v)
        elif isinstance(v, (str, int, float)):
            out[k] = str(v)
        else:
            out[k] = summarize(v)

    def summarize(v: object) -> str:
        if v is None:
            return ""
        if isinstance(v, bool):
            return bool_display(v)
        if isinstance(v, (str, int, float)):
            return str(v)
        if isinstance(v, dict):
            if not v:
                return ""
            return f"{{{len(v)} keys}}"
        if isinstance(v, list):
            if not v:
                return ""
            # primitives only?
            if all(isinstance(x, (str, int, float, bool)) or x is None for x in v):
                def cell(x: object) -> str:
                    if x is None:
                        return ""
                    if isinstance(x, bool):
                        return bool_display(x)
                    return str(x)

                return "; ".join(cell(x) for x in v)
            return f"[{len(v)} items]"
        return str(v)

    def rec(v: object, p: str) -> None:
        if isinstance(v, dict):
            for kk, vv in v.items():
                key = f"{p}{sep}{kk}" if p else str(kk)
                rec(vv, key)
        elif isinstance(v, list):
            if not v:
                return
            # primitives only?
            if all(isinstance(x, (str, int, float, bool)) or x is None for x in v):
                add(p, v)
                return
            # list of dicts: expand a few items so Records can display fields like banReason/time.
            if all(isinstance(x, dict) for x in v):
                max_items = 20
                for i, item in enumerate(v[:max_items]):
                    rec(item, f"{p}[{i}]")
                return
            # mixed / complex list: store summary only
            add(p, v)
        else:
            add(p, v)

    rec(obj, prefix)
    return out

