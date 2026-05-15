from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QBrush, QPalette, QPen
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
    QTableView,
    QTreeView,
    QWidget,
)


def _tree_grid_selection_stylesheet(object_name: str, widget: QWidget | None) -> str:
    """
    Selection-only rules for tabular QTreeView (SoftRowSelectionDelegate paints the fill).

    Do not use QTreeView::item {{ borders }} here — Qt's stylesheet item styling drops model
    BackgroundRole stripes; cell grid lines are painted in SoftRowSelectionDelegate instead.
    """
    mw = widget.window() if widget is not None else None
    tm = getattr(mw, "theme_manager", None)
    text_c = tm.get_color("text_table") if tm is not None else "#000000"
    return f"""
        QTreeView#{object_name}::item:selected,
        QTreeView#{object_name}::item:selected:active,
        QTreeView#{object_name}::item:selected:focus {{
            background: transparent;
            color: {text_c};
        }}
        """


def _treeview_grid_border_color(widget: QWidget | None) -> QColor:
    mw = widget.window() if widget is not None else None
    tm = getattr(mw, "theme_manager", None)
    border_c = tm.get_color("border") if tm is not None else "#d0d0d0"
    return QColor(border_c)


def _paint_treeview_cell_grid_lines(painter, rect, border: QColor) -> None:
    """Right + bottom edges to mimic QTableView gridlines (1px, theme border color)."""
    painter.save()
    try:
        pen = QPen(border)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
    finally:
        painter.restore()


def soft_row_selection_fill_colors(widget: QWidget | None) -> tuple[QColor, QColor, QColor]:
    """Row band (lighter), selected cell, selected cell with focus — aligned with Threads theme."""
    mw = widget.window() if widget is not None else None
    dark = bool(getattr(mw, "dark_mode", False))
    if dark:
        return QColor("#5a5a5a"), QColor("#4d4d4d"), QColor("#3a3a3a")
    return QColor("#ebebeb"), QColor("#d8d8d8"), QColor("#c5c5c5")


def _delegate_chain_has_media_column(inner: QStyledItemDelegate | None) -> bool:
    """True if wrapped chain includes MediaThumbnailDelegate (BorderedCellDelegate uses _html_delegate)."""
    d: QStyledItemDelegate | None = inner
    while d is not None:
        if type(d).__name__ == "MediaThumbnailDelegate":
            return True
        d = getattr(d, "_html_delegate", None)
    return False


def _as_bg_color(index) -> QColor | None:
    """Best-effort background color for the given index (respects model BackgroundRole)."""
    try:
        bg = index.data(Qt.BackgroundRole)
    except Exception:
        bg = None
    if isinstance(bg, QColor):
        return bg
    if isinstance(bg, QBrush):
        c = bg.color()
        return c if c.isValid() else None
    return None


def _blend(base: QColor, overlay: QColor, alpha: float) -> QColor:
    """Alpha-blend overlay on top of base. alpha in [0,1]."""
    a = max(0.0, min(1.0, float(alpha)))
    r = int(round(base.red() * (1.0 - a) + overlay.red() * a))
    g = int(round(base.green() * (1.0 - a) + overlay.green() * a))
    b = int(round(base.blue() * (1.0 - a) + overlay.blue() * a))
    out = QColor(r, g, b)
    out.setAlpha(255)
    return out


class SelectionChromeTableView(QTableView):
    """Per-cell selection (Shift/Ctrl); caches rows that contain any selected cell for delegate painting."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._xparser_soft_row_set: set[int] = set()
        self.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        # Prevent Qt default selection fill from fighting our delegate-based selection chrome.
        # Applies to all tables using this view class.
        self.setStyleSheet(
            """
            QTableView::item:selected,
            QTableView::item:selected:active,
            QTableView::item:selected:focus {
                background: transparent;
            }
            """
        )

    def setModel(self, model):  # noqa: N802
        prev = self.selectionModel()
        if prev is not None:
            try:
                prev.selectionChanged.disconnect(self._xparser_on_selection_changed)
            except TypeError:
                pass
        super().setModel(model)
        sm = self.selectionModel()
        if sm is not None:
            sm.selectionChanged.connect(self._xparser_on_selection_changed)
        self._xparser_on_selection_changed()

    def _xparser_on_selection_changed(self, *_args):
        sm = self.selectionModel()
        if sm is not None:
            keys: set = set()
            for i in sm.selectedIndexes():
                tid = i.internalId()
                keys.add(tid if tid else i.row())
            self._xparser_soft_row_set = keys
        else:
            self._xparser_soft_row_set = set()
        self.viewport().update()


class SelectionChromeTreeView(QTreeView):
    """Same selection-chrome contract as SelectionChromeTableView (per-index band keys)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._xparser_soft_row_set: set = set()
        self.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._xparser_tree_chrome_object_name = ""
        # Defer grid lines to SoftRowSelectionDelegate so QStyleSheet does not flatten row colors.
        self._xparser_paint_tree_cell_grid = True

    def setTreeSelectionChromeObjectName(self, name: str) -> None:
        """Stable object name for theme-aware grid + selection stylesheet (call refresh after parent is set)."""
        self._xparser_tree_chrome_object_name = name
        self.setObjectName(name)
        self.refresh_grid_selection_stylesheet()

    def refresh_grid_selection_stylesheet(self) -> None:
        if not self._xparser_tree_chrome_object_name:
            self.setStyleSheet("")
            return
        self.setStyleSheet(_tree_grid_selection_stylesheet(self._xparser_tree_chrome_object_name, self))
        self.viewport().update()

    def setModel(self, model):  # noqa: N802
        prev = self.selectionModel()
        if prev is not None:
            try:
                prev.selectionChanged.disconnect(self._xparser_on_selection_changed)
            except TypeError:
                pass
        super().setModel(model)
        sm = self.selectionModel()
        if sm is not None:
            sm.selectionChanged.connect(self._xparser_on_selection_changed)
        self._xparser_on_selection_changed()

    def _xparser_on_selection_changed(self, *_args):
        sm = self.selectionModel()
        if sm is not None:
            keys: set = set()
            for i in sm.selectedIndexes():
                tid = i.internalId()
                keys.add(tid if tid else i.row())
            self._xparser_soft_row_set = keys
        else:
            self._xparser_soft_row_set = set()
        self.viewport().update()


class SoftRowSelectionDelegate(QStyledItemDelegate):
    """
    Paints a light band on every cell in a row that has a selection, and a darker fill on
    actually selected cells. Inner delegate sees selection flags cleared so Qt does not
    double-draw; use with SelectionChromeTableView._xparser_soft_row_set.
    """

    def __init__(self, inner: QStyledItemDelegate | None, table: QTableView | QTreeView):
        super().__init__(table)
        self._inner = inner
        self._table = table

    @staticmethod
    def _band_key(index):
        tid = index.internalId()
        if tid:
            return tid
        return index.row()

    def _maybe_paint_tree_cell_grid(self, painter, option) -> None:
        if not isinstance(self._table, QTreeView):
            return
        if not getattr(self._table, "_xparser_paint_tree_cell_grid", False):
            return
        _paint_treeview_cell_grid_lines(painter, option.rect, _treeview_grid_border_color(self._table))

    def paint(self, painter, option, index):  # noqa: N802
        sm = self._table.selectionModel()
        soft_rows = getattr(self._table, "_xparser_soft_row_set", None)
        if soft_rows is None and sm is not None:
            soft_rows = {self._band_key(i) for i in sm.selectedIndexes()}
        elif soft_rows is None:
            soft_rows = set()

        is_sel = bool(sm and sm.isSelected(index))
        bkey = self._band_key(index)
        row_has_sel = bkey in soft_rows
        row_soft = row_has_sel and not is_sel

        soft_c, sel_c, focus_c = soft_row_selection_fill_colors(self._table)
        cur = sm.currentIndex() if sm is not None else None
        has_focus = self._table.hasFocus()

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)

        has_media = _delegate_chain_has_media_column(self._inner)
        base_bg = _as_bg_color(index)
        if base_bg is None or not base_bg.isValid():
            base_bg = opt.palette.color(QPalette.Base)

        if row_soft:
            # Keep the row's original color scheme; apply a subtle gray band on top.
            band = _blend(base_bg, soft_c, 0.35)
            inner_opt = QStyleOptionViewItem(opt)
            inner_opt.state &= ~QStyle.State_Selected
            inner_opt.state &= ~QStyle.State_HasFocus
            pal = QPalette(inner_opt.palette)
            pal.setColor(QPalette.Base, band)
            pal.setColor(QPalette.AlternateBase, band)
            inner_opt.palette = pal
            # Ensure inner delegates (HtmlDelegate via drawControl) cannot override our row band.
            inner_opt.backgroundBrush = QBrush(band)
            if self._inner is not None:
                self._inner.paint(painter, inner_opt, index)
            else:
                super().paint(painter, inner_opt, index)
            if has_media:
                ov = QColor(soft_c)
                ov.setAlpha(60)
                painter.fillRect(opt.rect, ov)
            self._maybe_paint_tree_cell_grid(painter, option)
            return

        if is_sel:
            fill = focus_c if (has_focus and cur == index) else sel_c
            # Keep the row's original color scheme; apply a stronger selection tint on top.
            sel_alpha = 0.55 if (has_focus and cur == index) else 0.45
            sel_fill = _blend(base_bg, fill, sel_alpha)
            inner_opt = QStyleOptionViewItem(opt)
            inner_opt.state &= ~QStyle.State_Selected
            inner_opt.state &= ~QStyle.State_HasFocus
            pal = QPalette(inner_opt.palette)
            pal.setColor(QPalette.Base, sel_fill)
            pal.setColor(QPalette.AlternateBase, sel_fill)
            inner_opt.palette = pal
            inner_opt.backgroundBrush = QBrush(sel_fill)
            if self._inner is not None:
                self._inner.paint(painter, inner_opt, index)
            else:
                super().paint(painter, inner_opt, index)
            if has_media:
                ov = QColor(fill)
                ov.setAlpha(85)
                painter.fillRect(opt.rect, ov)
            self._maybe_paint_tree_cell_grid(painter, option)
            return

        if self._inner is not None:
            self._inner.paint(painter, option, index)
        else:
            super().paint(painter, option, index)
        self._maybe_paint_tree_cell_grid(painter, option)

    def sizeHint(self, option, index):  # noqa: N802
        if self._inner is not None:
            return self._inner.sizeHint(option, index)
        return super().sizeHint(option, index)

    def editorEvent(self, event, model, option, index):  # noqa: N802
        if self._inner is not None:
            try:
                return self._inner.editorEvent(event, model, option, index)
            except Exception:
                return super().editorEvent(event, model, option, index)
        return super().editorEvent(event, model, option, index)

    def helpEvent(self, event, view, option, index):  # noqa: N802
        if self._inner is not None:
            try:
                return self._inner.helpEvent(event, view, option, index)
            except Exception:
                return super().helpEvent(event, view, option, index)
        return super().helpEvent(event, view, option, index)
