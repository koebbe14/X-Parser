"""Canonical string formatting for values shown in tables and exports."""


def bool_display(value: bool) -> str:
    """Python-style capitalization for boolean table cells (globally consistent)."""
    return "True" if value else "False"
