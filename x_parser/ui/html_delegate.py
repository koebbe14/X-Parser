from __future__ import annotations

from PyQt5.QtCore import QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QPainter, QPen, QTextDocument
from PyQt5.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem


class HtmlDelegate(QStyledItemDelegate):
    """Renders cell text as HTML in QTextDocument; integrates selection via CE_ItemViewItem."""

    def paint(self, painter, option, index):  # noqa: N802
        # Preserve any background brush provided by a wrapper delegate (e.g. selection chrome).
        # initStyleOption() can overwrite it based on model roles.
        bg_override = getattr(option, "backgroundBrush", None)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        try:
            if bg_override is not None and hasattr(bg_override, "style") and bg_override.style() != Qt.NoBrush:
                opt.backgroundBrush = bg_override
        except Exception:
            pass
        text = index.data(Qt.DisplayRole)
        if text is None:
            text = ""
        text_str = str(text)

        text_color = index.data(Qt.ForegroundRole)
        if text_color is None or not isinstance(text_color, QColor):
            text_color = opt.palette.color(opt.palette.Text)

        doc = QTextDocument()
        doc.setDefaultFont(opt.font)
        if "<" in text_str and ">" in text_str:
            if "color:" not in text_str.lower():
                text_str = f'<span style="color: {text_color.name()};">{text_str}</span>'
            doc.setHtml(text_str)
        else:
            escaped = (
                text_str.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
            )
            doc.setHtml(f'<span style="color: {text_color.name()};">{escaped}</span>')

        doc.setTextWidth(opt.rect.width())
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        painter.save()
        try:
            style.drawControl(QStyle.CE_ItemViewItem, opt, painter)
        finally:
            painter.restore()

        painter.save()
        try:
            painter.translate(opt.rect.left(), opt.rect.top())
            clip = QRectF(0, 0, opt.rect.width(), opt.rect.height())
            doc.drawContents(painter, clip)
        finally:
            painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        self.initStyleOption(option, index)
        text = index.data(Qt.DisplayRole) or ""
        text_str = str(text)
        doc = QTextDocument()
        doc.setDefaultFont(option.font)
        if "<" in text_str and ">" in text_str:
            doc.setHtml(text_str)
        else:
            doc.setPlainText(text_str)
        doc.setTextWidth(option.rect.width())
        return QSize(int(doc.idealWidth()), int(doc.size().height()))

    def createEditor(self, parent, option, index):  # noqa: N802
        return None

    def editorEvent(self, event, model, option, index):  # noqa: N802
        return super().editorEvent(event, model, option, index)
