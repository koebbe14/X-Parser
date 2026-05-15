from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QPainter, QPen

from .models import STABLE_KEY_ROLE
from PyQt5.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

# Pen width for custom cell borders and rectangle selection outlines.
BORDER_PEN_WIDTH = 5


class BorderedCellDelegate(QStyledItemDelegate):
    """Wraps inner delegate (e.g. HtmlDelegate) and draws optional cell / selection borders."""

    def __init__(self, parent_window, html_delegate: QStyledItemDelegate | None = None):
        super().__init__(parent_window)
        self._parent_window = parent_window
        self._html_delegate = html_delegate

    def _border_color(self) -> QColor:
        tw = self._parent_window
        if tw is not None and hasattr(tw, "cell_border_color_hex"):
            return QColor(getattr(tw, "cell_border_color_hex"))
        return QColor("#1565c0")

    def paint(self, painter: QPainter, option, index):  # noqa: N802
        if self._html_delegate:
            self._html_delegate.paint(painter, option, index)
        else:
            super().paint(painter, option, index)

        tw = self._parent_window
        if tw is None:
            return

        row = index.row()
        col = index.column()
        model = index.model()
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)

        sk = ""
        if model and index.isValid():
            v = model.data(index, STABLE_KEY_ROLE)
            if v:
                sk = str(v)

        selection_regions = getattr(tw, "selection_borders", set())
        for region in selection_regions:
            if not isinstance(region, frozenset) or not sk:
                continue
            sk_cell = str(sk)
            if (sk_cell, col) not in region:
                continue
            if model is None or not index.isValid():
                continue

            painter.save()
            try:
                pen = QPen(self._border_color(), BORDER_PEN_WIDTH)
                painter.setPen(pen)
                rect = opt.rect
                rc = model.rowCount()
                cc = model.columnCount()

                if row <= 0:
                    painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())
                else:
                    sk_up = model.data(model.index(row - 1, 0), STABLE_KEY_ROLE)
                    if not sk_up or (str(sk_up), col) not in region:
                        painter.drawLine(rect.left(), rect.top(), rect.right(), rect.top())

                if row >= rc - 1:
                    painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
                else:
                    sk_dn = model.data(model.index(row + 1, 0), STABLE_KEY_ROLE)
                    if not sk_dn or (str(sk_dn), col) not in region:
                        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

                if col <= 0:
                    painter.drawLine(rect.left(), rect.top(), rect.left(), rect.bottom())
                else:
                    if (sk_cell, col - 1) not in region:
                        painter.drawLine(rect.left(), rect.top(), rect.left(), rect.bottom())

                if col >= cc - 1:
                    painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
                else:
                    if (sk_cell, col + 1) not in region:
                        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
            finally:
                painter.restore()
            return

        painter.save()
        try:
            pen = QPen(self._border_color(), BORDER_PEN_WIDTH)
            painter.setPen(pen)
            rect = opt.rect

            cell_borders = getattr(tw, "cell_borders", set())
            if sk and (sk, col) in cell_borders:
                painter.drawRect(rect.adjusted(1, 1, -1, -1))
        finally:
            painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        if self._html_delegate:
            return self._html_delegate.sizeHint(option, index)
        return super().sizeHint(option, index)

    def createEditor(self, parent, option, index):  # noqa: N802
        if self._html_delegate:
            return self._html_delegate.createEditor(parent, option, index)
        return super().createEditor(parent, option, index)

    def editorEvent(self, event, model, option, index):  # noqa: N802
        if self._html_delegate:
            return self._html_delegate.editorEvent(event, model, option, index)
        return super().editorEvent(event, model, option, index)

    def helpEvent(self, event, view, option, index):  # noqa: N802
        if self._html_delegate:
            return self._html_delegate.helpEvent(event, view, option, index)
        return super().helpEvent(event, view, option, index)
