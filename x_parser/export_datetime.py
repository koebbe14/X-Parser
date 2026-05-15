"""Format timestamps as shown in X export-derived record tables."""

from __future__ import annotations

from datetime import datetime


def format_x_export_datetime(ts: str) -> str:
    """
    X ad (and similar) exports often use 'YYYY-MM-DD HH:MM:SS' (local wall time).

    Display as MM-DD-YYYY HH:MM:SS. Unparseable input is returned unchanged;
    blank input yields an empty string.
    """
    s = str(ts or "").strip()
    if not s:
        return ""
    for fmt, take in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16)):
        frag = s[:take] if len(s) >= take else s
        try:
            dt = datetime.strptime(frag, fmt)
            return dt.strftime("%m-%d-%Y %H:%M:%S")
        except ValueError:
            continue
    return s
