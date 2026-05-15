from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QAbstractItemView, QDialog, QDialogButtonBox, QVBoxLayout

from .models import SimpleTableModel
from .review_tab import CONVERSATION_COLUMN, DM_TIMELINE_COLUMNS
from .qt_chrome import strip_window_context_help
from .selection_chrome import SelectionChromeTableView


class TaggedMessagesViewerDialog(QDialog):
    """Tagged DM rows with the same delegates, column widths, and context menu as the Threads table."""

    def __init__(
        self,
        review,
        table_rows: list[dict],
        *,
        parent=None,
        on_row_activate=None,
    ):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Tagged Messages")
        self._on_row_activate = on_row_activate

        cols = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
        layout = QVBoxLayout(self)

        self._table = SelectionChromeTableView()
        self._model = SimpleTableModel(table_rows, cols)
        self._model.setRowBrushProvider(lambda r: review._row_brush_for_model(self._model, r))
        self._table.setModel(self._model)

        self._table.setWordWrap(True)
        self._table.setAlternatingRowColors(False)
        self._table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self._table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self._table.setShowGrid(True)
        self._table.setTextElideMode(Qt.ElideRight)
        self._table.viewport().setMouseTracking(True)
        self._table.setContextMenuPolicy(Qt.CustomContextMenu)
        self._table.customContextMenuRequested.connect(
            lambda pos: review._context_menu_at(self._table, self._model, pos)
        )

        review.sync_timeline_subtable_chrome(self._table, selection_object_name="xparser_tagged_messages_table")

        review._apply_timeline_delegates_to_table(self._table, self._model, cols)
        review._sync_column_widths_from_main_table(self._table, cols)
        self._table.resizeRowsToContents()

        if on_row_activate:
            self._table.doubleClicked.connect(self._on_double_clicked)

        layout.addWidget(self._table, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

        pw = parent.width() if parent is not None and hasattr(parent, "width") else 1200
        ph = parent.height() if parent is not None and hasattr(parent, "height") else 800
        self.resize(min(max(pw, 1100), 1500), min(max(int(ph * 0.9), 640), 900))

    def _on_double_clicked(self, index):
        if not index.isValid() or not self._on_row_activate:
            return
        obj = self._model.rowObject(index.row()) or {}
        self._on_row_activate(dict(obj))
