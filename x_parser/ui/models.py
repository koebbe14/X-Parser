from __future__ import annotations

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, Qt
from PyQt5.QtGui import QColor, QBrush

STABLE_KEY_ROLE = Qt.UserRole + 200
HEADER_KEY_ROLE = Qt.UserRole + 201


class SimpleTableModel(QAbstractTableModel):
    def __init__(
        self,
        rows: list[dict],
        columns: list[str],
        parent=None,
        *,
        get_row_brush=None,
        header_tooltips: dict[str, str] | None = None,
    ):
        super().__init__(parent)
        self._rows = rows
        self._columns = columns
        self._get_row_brush = get_row_brush
        self._header_tooltips = header_tooltips or {}

    @staticmethod
    def _display_header(name: str) -> str:
        """
        Human-friendly header label from a column key.
        Example: created_at_unix -> Created At Unix
        """
        s = str(name or "")
        if not s:
            return ""

        # Records tab uses flattened keys like "Account.accountDisplayName".
        # Prefer the leaf field name for display.
        if "." in s:
            s = s.split(".")[-1]

        # Normalize separators.
        s = s.replace("_", " ").replace("-", " ").strip()

        # Split camelCase / PascalCase into words.
        words: list[str] = []
        buf = ""
        for ch in s:
            if not buf:
                buf = ch
                continue
            if ch.isupper() and (buf[-1].islower() or (len(buf) > 1 and buf[-1].isalpha() and buf[-2].islower())):
                words.append(buf)
                buf = ch
            else:
                buf += ch
        if buf:
            words.append(buf)

        # If there were already spaces, split those parts too.
        split_words: list[str] = []
        for w in words:
            split_words.extend([p for p in w.split(" ") if p])

        acronyms = {
            "id": "ID",
            "url": "URL",
            "dm": "DM",
            "ip": "IP",
            "md5": "MD5",
            "pgp": "PGP",
            "json": "JSON",
            "utc": "UTC",
        }

        out: list[str] = []
        for w in split_words:
            if not w:
                continue
            lw = w.lower()
            if lw in acronyms:
                out.append(acronyms[lw])
                continue
            # Preserve punctuation like '?' at end of tokens.
            core = w
            suffix = ""
            if core and not core[-1].isalnum():
                suffix = core[-1]
                core = core[:-1]
            if not core:
                out.append(suffix)
                continue
            out.append(core[:1].upper() + core[1:] + suffix)
        return " ".join(out)

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._columns)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Vertical:
            if role == Qt.DisplayRole:
                return str(section + 1)
            return None
        if section < 0 or section >= len(self._columns):
            return None
        name = self._columns[section]
        if role == HEADER_KEY_ROLE:
            return name
        if role == Qt.ToolTipRole:
            tip = self._header_tooltips.get(name)
            return tip if tip else None
        if role == Qt.DisplayRole:
            disp = self._display_header(name)
            if disp:
                return disp
            # Keys that normalize to empty under _display_header still need a visible title.
            if isinstance(name, str) and name.strip():
                return name.strip()
            return ""
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):  # noqa: N802
        if not index.isValid():
            return None
        if role == Qt.BackgroundRole and self._get_row_brush is not None:
            try:
                return self._get_row_brush(index.row())
            except Exception:
                return None
        if role == STABLE_KEY_ROLE:
            r = index.row()
            if 0 <= r < len(self._rows):
                sk = self._rows[r].get("_stable_key")
                return sk if sk else None
            return None
        if role not in (Qt.DisplayRole, Qt.ToolTipRole):
            return None
        r = index.row()
        c = index.column()
        if r < 0 or r >= len(self._rows) or c < 0 or c >= len(self._columns):
            return None
        key = self._columns[c]
        val = self._rows[r].get(key, "")
        if val is None:
            val = ""
        s = str(val)
        if role == Qt.ToolTipRole and len(s) > 500:
            return s[:500] + "…"
        return s

    def setRows(self, rows: list[dict], columns: list[str]) -> None:  # noqa: N802
        self.beginResetModel()
        self._rows = rows
        self._columns = columns
        self.endResetModel()

    def sort(self, column: int, order: Qt.SortOrder = Qt.AscendingOrder) -> None:  # noqa: N802
        if column < 0 or column >= len(self._columns):
            return
        key = self._columns[column]

        def sort_key(row: dict):
            v = row.get(key, "")
            if v is None:
                v = ""
            s = str(v)
            empty = (not s.strip())
            return (empty, s.casefold())

        self.layoutAboutToBeChanged.emit()
        try:
            self._rows.sort(key=sort_key, reverse=(order == Qt.DescendingOrder))
        finally:
            self.layoutChanged.emit()

    def setRowBrushProvider(self, fn) -> None:  # noqa: N802
        self._get_row_brush = fn

    def setHeaderTooltips(self, tips: dict[str, str] | None) -> None:  # noqa: N802
        self._header_tooltips = dict(tips) if tips else {}
        self.headerDataChanged.emit(Qt.Horizontal, 0, max(0, len(self._columns) - 1))

    def rowObject(self, row: int) -> dict | None:  # noqa: N802
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

