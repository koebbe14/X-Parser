from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from .qt_chrome import strip_window_context_help


class ColumnConfigDialog(QDialog):
    """Reorder columns (drag or Up/Down) and show/hide via checklist — matches Snapchat flow."""

    def __init__(self, headers: list[str], order: list[str], hidden: set[str], parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Configure columns")
        self.resize(520, 560)
        layout = QVBoxLayout(self)

        hset = set(headers)
        ord_list = [h for h in order if h in hset]
        for h in headers:
            if h not in ord_list:
                ord_list.append(h)

        self.list_widget = QListWidget()
        self.list_widget.setDragDropMode(QListWidget.InternalMove)
        for h in ord_list:
            item = QListWidgetItem(h)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked if h in hidden else Qt.Checked)
            self.list_widget.addItem(item)
        layout.addWidget(self.list_widget)

        btns = QHBoxLayout()
        up_btn = QPushButton("Up")
        up_btn.clicked.connect(self._move_up)
        down_btn = QPushButton("Down")
        down_btn.clicked.connect(self._move_down)
        btns.addWidget(up_btn)
        btns.addWidget(down_btn)
        btns.addStretch()
        layout.addLayout(btns)

        dlg_btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        dlg_btns.accepted.connect(self.accept)
        dlg_btns.rejected.connect(self.reject)
        layout.addWidget(dlg_btns)

    def _move_up(self):
        row = self.list_widget.currentRow()
        if row > 0:
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row - 1, item)
            self.list_widget.setCurrentRow(row - 1)

    def _move_down(self):
        row = self.list_widget.currentRow()
        if row < self.list_widget.count() - 1 and row >= 0:
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(row + 1, item)
            self.list_widget.setCurrentRow(row + 1)

    def get_config(self) -> tuple[list[str], set[str]]:
        order: list[str] = []
        hidden: set[str] = set()
        for i in range(self.list_widget.count()):
            it = self.list_widget.item(i)
            order.append(it.text())
            if it.checkState() == Qt.Unchecked:
                hidden.add(it.text())
        return order, hidden
