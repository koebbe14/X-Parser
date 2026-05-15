from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QHeaderView, QTableView

from ..app_config import SettingsLike
from .models import HEADER_KEY_ROLE


def _header_display_names(table: QTableView) -> list[str]:
    model = table.model()
    if model is None:
        return []
    out: list[str] = []
    for li in range(model.columnCount()):
        nm = model.headerData(li, Qt.Horizontal, HEADER_KEY_ROLE)
        out.append(str(nm) if nm is not None else "")
    return out


def _desired_column_names(current_names: list[str], saved_order: list[str]) -> list[str]:
    cur = [n for n in current_names if n]
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in saved_order:
        n = str(raw)
        if n in cur and n not in seen:
            ordered.append(n)
            seen.add(n)
    for n in cur:
        if n not in seen:
            ordered.append(n)
            seen.add(n)
    return ordered


def has_named_table_prefs(settings: SettingsLike, key: str) -> bool:
    order = settings.value(f"{key}/order_names", [])
    widths = settings.value(f"{key}/widths_by_name", {})
    if isinstance(order, list) and len(order) > 0:
        return True
    if isinstance(widths, dict) and len(widths) > 0:
        return True
    return False


def migrate_tweets_legacy_prefs_to_names(settings: SettingsLike) -> None:
    """Copy tweets_table widths/order/hidden from legacy logical indices to by-name keys (one-time)."""
    w_by = settings.value("tweets_table/widths_by_name", {}) or {}
    if isinstance(w_by, dict) and len(w_by) > 0:
        return
    o_nm = settings.value("tweets_table/order_names", []) or []
    if isinstance(o_nm, list) and len(o_nm) > 0:
        return

    legacy_w = settings.value("tweets_table/widths", {}) or {}
    legacy_o = settings.value("tweets_table/order", []) or []
    legacy_h = settings.value("tweets_table/hidden", []) or {}
    if not isinstance(legacy_w, dict):
        legacy_w = {}
    if not isinstance(legacy_o, list):
        legacy_o = []
    if not isinstance(legacy_h, list):
        legacy_h = []
    if not legacy_w and not legacy_o and not legacy_h:
        return

    from .tweet_timeline import TWEET_TIMELINE_COLUMNS

    cols = list(TWEET_TIMELINE_COLUMNS)
    n = len(cols)

    if legacy_w:
        widths_by_name: dict[str, int] = {}
        for li_s, width in legacy_w.items():
            try:
                li = int(str(li_s))
                if 0 <= li < n:
                    widths_by_name[cols[li]] = int(width)
            except (TypeError, ValueError):
                pass
        if widths_by_name:
            settings.setValue("tweets_table/widths_by_name", widths_by_name)

    if legacy_o:
        order_names: list[str] = []
        seen: set[str] = set()
        for li_s in legacy_o:
            try:
                li = int(str(li_s))
                if 0 <= li < n:
                    name = cols[li]
                    if name not in seen:
                        order_names.append(name)
                        seen.add(name)
            except (TypeError, ValueError):
                pass
        for name in cols:
            if name not in seen:
                order_names.append(name)
                seen.add(name)
        settings.setValue("tweets_table/order_names", order_names)

    if legacy_h:
        hidden_names: list[str] = []
        seen_h: set[str] = set()
        for li_s in legacy_h:
            try:
                li = int(str(li_s))
                if 0 <= li < n:
                    nm = cols[li]
                    if nm not in seen_h:
                        hidden_names.append(nm)
                        seen_h.add(nm)
            except (TypeError, ValueError):
                pass
        if hidden_names:
            settings.setValue("tweets_table/hidden_names", hidden_names)


def load_table_prefs_by_name(settings: SettingsLike, key: str, table: QTableView) -> None:
    if key == "tweets_table":
        migrate_tweets_legacy_prefs_to_names(settings)
    model = table.model()
    header: QHeaderView = table.horizontalHeader()
    if model is None or model.columnCount() == 0:
        return

    widths_raw = settings.value(f"{key}/widths_by_name", {}) or {}
    order_raw = settings.value(f"{key}/order_names", []) or []
    hidden_raw = settings.value(f"{key}/hidden_names", []) or []

    widths: dict[str, int] = {}
    if isinstance(widths_raw, dict):
        for k, v in widths_raw.items():
            try:
                widths[str(k)] = int(v)
            except (TypeError, ValueError):
                pass

    order_names: list[str] = [str(x) for x in order_raw] if isinstance(order_raw, list) else []

    hidden_set: set[str] = set()
    if isinstance(hidden_raw, list):
        hidden_set = {str(x) for x in hidden_raw}

    cols_now = _header_display_names(table)
    name_to_logical = {cols_now[i]: i for i in range(len(cols_now)) if cols_now[i]}

    header.blockSignals(True)
    try:
        if order_names:
            desired = _desired_column_names(cols_now, order_names)
            desired_logicals = [name_to_logical[n] for n in desired if n in name_to_logical]
            for target_visual, li in enumerate(desired_logicals):
                current_visual = header.visualIndex(li)
                if current_visual != target_visual and current_visual != -1:
                    header.moveSection(current_visual, target_visual)

        for li in range(model.columnCount()):
            nm = str(model.headerData(li, Qt.Horizontal, HEADER_KEY_ROLE) or "")
            if nm in widths:
                header.resizeSection(li, widths[nm])

        for li in range(model.columnCount()):
            nm = str(model.headerData(li, Qt.Horizontal, HEADER_KEY_ROLE) or "")
            table.setColumnHidden(li, nm in hidden_set)
    finally:
        header.blockSignals(False)


def attach_table_prefs_by_name(settings: SettingsLike, key: str, table: QTableView) -> None:
    header: QHeaderView = table.horizontalHeader()
    header.setSectionsMovable(True)
    header.setContextMenuPolicy(Qt.CustomContextMenu)

    def save_widths(*_):
        model = table.model()
        if model is None:
            return
        widths = {}
        for li in range(header.count()):
            nm = model.headerData(li, Qt.Horizontal, HEADER_KEY_ROLE)
            if nm:
                widths[str(nm)] = header.sectionSize(li)
        settings.setValue(f"{key}/widths_by_name", widths)

    def save_order(*_):
        model = table.model()
        if model is None:
            return
        order = []
        for visual in range(header.count()):
            li = header.logicalIndex(visual)
            nm = model.headerData(li, Qt.Horizontal, HEADER_KEY_ROLE)
            if nm:
                order.append(str(nm))
        settings.setValue(f"{key}/order_names", order)

    header.sectionResized.connect(save_widths)
    header.sectionMoved.connect(save_order)

    def save_hidden():
        model = table.model()
        if model is None:
            return
        hidden = []
        for li in range(header.count()):
            if table.isColumnHidden(li):
                nm = model.headerData(li, Qt.Horizontal, HEADER_KEY_ROLE)
                if nm:
                    hidden.append(str(nm))
        settings.setValue(f"{key}/hidden_names", hidden)

    table._xparser_save_hidden = save_hidden  # type: ignore[attr-defined]


def load_table_prefs(settings: SettingsLike, table_key: str, table: QTableView) -> None:
    header: QHeaderView = table.horizontalHeader()
    # widths
    widths = settings.value(f"{table_key}/widths", {}, type=dict)
    if isinstance(widths, dict):
        for logical, w in widths.items():
            try:
                li = int(logical)
                header.resizeSection(li, int(w))
            except Exception:
                pass
    # hidden columns
    hidden = settings.value(f"{table_key}/hidden", [], type=list)
    if isinstance(hidden, list):
        for logical in hidden:
            try:
                table.setColumnHidden(int(logical), True)
            except Exception:
                pass
    # order (visual indices)
    order = settings.value(f"{table_key}/order", [], type=list)
    if isinstance(order, list) and order:
        try:
            header.blockSignals(True)
            for visual_idx, logical in enumerate(order):
                li = int(logical)
                current_visual = header.visualIndex(li)
                if current_visual != visual_idx and current_visual != -1:
                    header.moveSection(current_visual, visual_idx)
        finally:
            header.blockSignals(False)


def attach_table_prefs(settings: SettingsLike, table_key: str, table: QTableView) -> None:
    header: QHeaderView = table.horizontalHeader()
    header.setSectionsMovable(True)
    header.setContextMenuPolicy(Qt.CustomContextMenu)

    def save_widths(*_):
        widths = {}
        for li in range(header.count()):
            widths[str(li)] = header.sectionSize(li)
        settings.setValue(f"{table_key}/widths", widths)

    def save_order(*_):
        order = []
        for visual in range(header.count()):
            order.append(str(header.logicalIndex(visual)))
        settings.setValue(f"{table_key}/order", order)

    header.sectionResized.connect(save_widths)
    header.sectionMoved.connect(save_order)

    def save_hidden():
        hidden = []
        for li in range(header.count()):
            if table.isColumnHidden(li):
                hidden.append(str(li))
        settings.setValue(f"{table_key}/hidden", hidden)

    # expose helper on table for callers
    table._xparser_save_hidden = save_hidden  # type: ignore[attr-defined]

