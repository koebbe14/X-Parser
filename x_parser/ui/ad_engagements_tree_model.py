"""Tree model: one top-level row per ad impression (first event), children = further events."""

from __future__ import annotations

from PyQt5.QtCore import QAbstractItemModel, QModelIndex, Qt

from .models import HEADER_KEY_ROLE, STABLE_KEY_ROLE, SimpleTableModel

# Narrow first column for expand/collapse (`QTreeView.setTreePosition(0)`).
AD_ENGAGEMENT_TREE_LEADING_COLUMN = " "

# Pack (group_index, event_index) into QModelIndex.internalId (int). PyQt on Windows can
# crash when using Python objects as internal pointers on tree indexes.
_AE_EVENT_STRIDE = 4096


def _ae_pack(group: int, event: int) -> int:
    return 1 + int(group) * _AE_EVENT_STRIDE + int(event)


def _ae_unpack(x: int) -> tuple[int, int] | None:
    if x <= 0:
        return None
    x -= 1
    return x // _AE_EVENT_STRIDE, x % _AE_EVENT_STRIDE


class AdEngagementTreeModel(QAbstractItemModel):
    def __init__(
        self,
        parent=None,
        *,
        get_row_brush_index=None,
        header_tooltips: dict[str, str] | None = None,
    ):
        super().__init__(parent)
        self._groups: list[list[dict]] = []
        self._cols: list[str] = []
        self._header_tooltips: dict[str, str] = dict(header_tooltips or {})
        self._get_row_brush_index = get_row_brush_index

    @property
    def columns(self) -> list[str]:
        return list(self._cols)

    @property
    def _columns(self) -> list[str]:
        return list(self._cols)

    def set_content(
        self,
        *,
        groups: list[list[dict]],
        cols: list[str],
    ) -> None:
        self.beginResetModel()
        self._groups = groups
        self._cols = list(cols)
        self.endResetModel()

    def setHeaderTooltips(self, tips: dict[str, str] | None) -> None:  # noqa: N802
        self._header_tooltips = dict(tips) if tips else {}
        self.headerDataChanged.emit(Qt.Horizontal, 0, max(0, len(self._cols) - 1))

    def row_dict(self, index: QModelIndex) -> dict | None:
        if not index.isValid():
            return None
        up = _ae_unpack(index.internalId())
        if up is None:
            return None
        g, e = up
        if 0 <= g < len(self._groups) and 0 <= e < len(self._groups[g]):
            return self._groups[g][e]
        return None

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        if parent.column() > 0:
            return 0
        if not parent.isValid():
            return len(self._groups)
        up = _ae_unpack(parent.internalId())
        if up is None:
            return 0
        g, e = up
        if e != 0:
            return 0
        if g < 0 or g >= len(self._groups):
            return 0
        n = len(self._groups[g])
        return max(0, n - 1)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return len(self._cols)

    def index(self, row: int, column: int, parent=QModelIndex()):  # noqa: N802
        if column < 0 or column >= len(self._cols):
            return QModelIndex()
        if not parent.isValid():
            if row < 0 or row >= len(self._groups):
                return QModelIndex()
            return self.createIndex(row, column, _ae_pack(row, 0))
        up = _ae_unpack(parent.internalId())
        if up is None:
            return QModelIndex()
        g, e = up
        if e != 0:
            return QModelIndex()
        n = len(self._groups[g]) if 0 <= g < len(self._groups) else 0
        if n <= 1 or row < 0 or row > n - 2:
            return QModelIndex()
        return self.createIndex(row, column, _ae_pack(g, row + 1))

    def parent(self, index: QModelIndex):  # noqa: N802
        if not index.isValid():
            return QModelIndex()
        up = _ae_unpack(index.internalId())
        if up is None:
            return QModelIndex()
        g, e = up
        if e == 0:
            return QModelIndex()
        return self.createIndex(g, 0, _ae_pack(g, 0))

    def hasChildren(self, parent=QModelIndex()):  # noqa: N802
        return self.rowCount(parent) > 0

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):  # noqa: N802
        if not index.isValid():
            return None
        d = self.row_dict(index)
        if d is None:
            return None
        col = index.column()
        if col < 0 or col >= len(self._cols):
            return None
        key = self._cols[col]

        if role == Qt.BackgroundRole and self._get_row_brush_index is not None:
            try:
                return self._get_row_brush_index(index)
            except Exception:
                return None

        if role == STABLE_KEY_ROLE:
            sk = d.get("_stable_key")
            return sk if sk else None

        if role == HEADER_KEY_ROLE:
            return key

        if role == Qt.ToolTipRole:
            tip = self._header_tooltips.get(key)
            if tip:
                return tip
            v = d.get(key, "")
            if v is None:
                v = ""
            s = str(v)
            if len(s) > 500:
                return s[:500] + "…"
            return s if s else None

        if role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None

        if key == AD_ENGAGEMENT_TREE_LEADING_COLUMN:
            if role == Qt.DisplayRole:
                return ""
            if role == Qt.ToolTipRole:
                tip0 = self._header_tooltips.get(key)
                return tip0 if tip0 else "Expand or collapse additional engagement events."
            return None

        v = d.get(key, "")
        if v is None:
            v = ""
        s = str(v)
        if role == Qt.ToolTipRole and len(s) > 500:
            return s[:500] + "…"
        return s

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Vertical:
            return None
        if section < 0 or section >= len(self._cols):
            return None
        name = self._cols[section]
        if role == HEADER_KEY_ROLE:
            return name
        if role == Qt.ToolTipRole:
            tip = self._header_tooltips.get(name)
            return tip if tip else None
        if role == Qt.DisplayRole:
            disp = SimpleTableModel._display_header(name)
            if disp:
                return disp
            if isinstance(name, str) and name.strip():
                return name.strip()
            return ""
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.AscendingOrder) -> None:  # noqa: N802
        """Header-click sorting: order events within each impression, then order impressions."""
        if column < 0 or column >= len(self._cols):
            return
        col_key = self._cols[column]
        if col_key == AD_ENGAGEMENT_TREE_LEADING_COLUMN:
            return

        reverse = order == Qt.DescendingOrder

        def row_sort_key(d: dict) -> tuple[bool, str]:
            v = d.get(col_key, "")
            if v is None:
                v = ""
            s = str(v)
            empty = not s.strip()
            return (empty, s.casefold())

        self.layoutAboutToBeChanged.emit()
        try:
            for evs in self._groups:
                if len(evs) > 1:
                    evs.sort(key=row_sort_key, reverse=reverse)
            self._groups.sort(
                key=lambda evs: row_sort_key(evs[0]) if evs else (True, ""),
                reverse=reverse,
            )
        finally:
            self.layoutChanged.emit()

    def index_for_group_event(self, group: int, event: int, col: int = 0) -> QModelIndex:
        if event == 0:
            return self.index(group, col, QModelIndex())
        parent = self.index(group, 0, QModelIndex())
        if not parent.isValid():
            return QModelIndex()
        return self.index(event - 1, col, parent)

    def emit_background_for_stable_keys(self, keys: set[str]) -> None:
        if not keys:
            return
        touched: list[QModelIndex] = []
        for g, evs in enumerate(self._groups):
            for e, d in enumerate(evs):
                sk = str(d.get("_stable_key") or "")
                if sk in keys:
                    ix = self.index_for_group_event(g, e, 0)
                    if ix.isValid():
                        touched.append(ix)
        self.emit_background_for_indexes(touched)

    def iter_row_dicts_depth_first(self) -> list[dict]:
        """Parent row then each child, per group — matches legacy flat export order."""
        out: list[dict] = []
        for evs in self._groups:
            for d in evs:
                out.append(d)
        return out

    def emit_background_for_indexes(self, indexes: list[QModelIndex]) -> None:
        ncol = max(0, len(self._cols) - 1)
        for ix in indexes:
            if not ix.isValid():
                continue
            br = self.index(ix.row(), ncol, ix.parent())
            if br.isValid():
                self.dataChanged.emit(ix, br, [Qt.BackgroundRole])
