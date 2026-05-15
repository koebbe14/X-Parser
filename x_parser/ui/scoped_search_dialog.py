from __future__ import annotations

import re

from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from .models import SimpleTableModel
from .qt_chrome import message_information, strip_window_context_help
from .selection_chrome import SelectionChromeTableView, SoftRowSelectionDelegate


class ScopedSearchDialog(QDialog):
    def __init__(self, *, rows: list[dict], columns: list[str], on_jump, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Search (Current Threads View)")
        self.resize(1100, 650)
        self._rows = rows
        self._columns = columns
        self._on_jump = on_jump

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Query:"))
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search within the current Threads view (whole word, case-insensitive)…")
        top.addWidget(self.query, 1)
        layout.addLayout(top)

        self.table = SelectionChromeTableView()
        layout.addWidget(self.table, 1)
        self.model = SimpleTableModel([], ["Row", "Snippet"])
        self.table.setModel(self.model)
        self.table.setItemDelegate(SoftRowSelectionDelegate(None, self.table))
        self.table.doubleClicked.connect(self._jump_selected)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.query.returnPressed.connect(self._run)
        self.query.textChanged.connect(lambda *_: None)

    def _run(self):
        q = self.query.text().strip()
        if not q:
            message_information(self, "Search", "Enter a query.")
            return
        pat = re.compile(rf"\b{re.escape(q)}\b", flags=re.IGNORECASE)
        hits = []
        for i, r in enumerate(self._rows):
            hay = " ".join(str(r.get(c, "") or "") for c in self._columns)
            m = pat.search(hay)
            if not m:
                continue
            pos = m.start()
            start = max(0, pos - 60)
            end = min(len(hay), pos + len(q) + 120)
            snippet = hay[start:end]
            hits.append({"Row": str(i), "Snippet": snippet, "_row": i})
        self.model.setRows(hits, ["Row", "Snippet"])
        self.table.resizeColumnsToContents()

    def _jump_selected(self):
        idx = self.table.currentIndex()
        obj = self.model.rowObject(idx.row()) or {}
        r = obj.get("_row")
        if r is None:
            return
        self._on_jump(int(r))

