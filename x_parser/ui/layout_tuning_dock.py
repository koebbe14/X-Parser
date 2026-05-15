"""
Temporary layout tuning inspector — remove when default sizing is finalized.

Pick with Ctrl+Shift+left-click; dock shows identifiers, font/column widths, optional apply + JSON export.
"""

from __future__ import annotations

import json
from datetime import datetime

from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtGui import QFont, QGuiApplication
from PyQt5.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QHeaderView,
    QTableView,
    QTabBar,
)

from ..app_config import app_config_dir
from .layout_tuning_constants import TABLE_PREFS_PROPERTY
from .models import HEADER_KEY_ROLE
from .qt_chrome import strip_window_context_help


def _window_title_for(w: QWidget | None) -> str:
    win = w.window() if w else None
    try:
        return str(win.windowTitle() or "") if win else ""
    except Exception:
        return ""


def _human_label(widget: QWidget | None) -> str:
    if widget is None:
        return ""
    try:
        from PyQt5.QtWidgets import QGroupBox, QLabel, QTextEdit

        if isinstance(widget, QAbstractButton):
            return str(widget.text() or "")
        if isinstance(widget, QLabel):
            return str(widget.text() or "")
        if isinstance(widget, QLineEdit):
            return str(widget.placeholderText() or widget.text() or "")
        if isinstance(widget, QTextEdit):
            return str(widget.placeholderText() or "")
        if isinstance(widget, QComboBox):
            return str(widget.currentText() or "")
        if isinstance(widget, QGroupBox):
            return str(widget.title() or "")
    except Exception:
        pass
    return ""


def _fallback_id(widget: QWidget | None) -> str:
    if widget is None:
        return "nil"
    name = str(widget.objectName() or "").strip()
    if name:
        return name
    return f"class::{widget.metaObject().className()}#0x{id(widget):x}"


def _chain_summary(widget: QWidget | None, max_parts: int = 8) -> str:
    parts: list[str] = []
    cur = widget
    for _ in range(max_parts):
        if cur is None:
            break
        nm = str(cur.objectName() or "").strip()
        cls = cur.metaObject().className()
        parts.append(f"{cls}({nm})" if nm else cls)
        cur = cur.parentWidget()
    return " / ".join(parts)


def _stylesheet_note(widget: QWidget | None) -> str:
    if widget is None:
        return ""
    try:
        if isinstance(widget, QTabBar):
            return "May be overridden by app QTabBar stylesheet (theme)."
        if (widget.styleSheet() or "").strip():
            return "Widget has stylesheet — sizing may ignore setFont/size."
    except Exception:
        pass
    return ""


def _prefs_key_for_table(table: QTableView) -> str:
    pk = table.property(TABLE_PREFS_PROPERTY)
    if isinstance(pk, str) and pk.strip():
        return pk.strip()
    on = str(table.objectName() or "").strip()
    return on if on else "unknown_table"


class LayoutPickFilter(QObject):
    """When armed: next Ctrl+Shift+left-click inspects and consumes the click."""

    def __init__(self, dock: "LayoutTuningDock") -> None:
        super().__init__(dock)
        self._dock = dock
        self._armed = False

    def set_armed(self, on: bool) -> None:
        self._armed = on

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if not self._armed or event.type() != QEvent.MouseButtonPress:
            return False
        if event.button() != Qt.LeftButton:
            return False
        mods = event.modifiers()
        if not (mods & Qt.ControlModifier and mods & Qt.ShiftModifier):
            return False
        target = QApplication.widgetAt(event.globalPos())
        if target is None:
            self._armed = False
            self._dock.on_pick_finished()
            return False
        self._dock.inspect_at_global_pos(target, event.globalPos())
        self._armed = False
        self._dock.on_pick_finished()
        return True


class LayoutTuningDock(QDockWidget):
    def __init__(self, main_window) -> None:
        super().__init__("Layout tuning (temporary)", main_window)
        strip_window_context_help(self)
        self._mw = main_window
        self._filter = LayoutPickFilter(self)
        self._report_rows: list[dict] = []
        self._current: dict | None = None

        cw = QWidget()
        lay = QVBoxLayout(cw)

        hint = QLabel(
            "Arm pick → Ctrl+Shift+left-click a control or table header.\n"
            'Use "Add to export list", then Copy JSON or Save JSON…'
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        row = QHBoxLayout()
        self._btn_pick = QPushButton("Arm pick target")
        self._btn_pick.setToolTip("Next Ctrl+Shift+left-click anywhere will inspect that widget.")
        self._btn_pick.clicked.connect(self._on_arm_pick)
        row.addWidget(self._btn_pick)
        lay.addLayout(row)

        self._lbl_status = QLabel("")
        lay.addWidget(self._lbl_status)

        cur_box = QGroupBox("Selection")
        cur_lay = QVBoxLayout(cur_box)
        self._detail = QTextEdit()
        self._detail.setReadOnly(True)
        self._detail.setMinimumHeight(120)
        cur_lay.addWidget(self._detail)

        frm = QHBoxLayout()
        self._spin_font = QDoubleSpinBox()
        self._spin_font.setRange(6.0, 72.0)
        self._spin_font.setDecimals(1)
        self._spin_font.setPrefix("Font pt ")
        frm.addWidget(self._spin_font)

        self._spin_min_w = QSpinBox()
        self._spin_min_w.setRange(0, 6400)
        self._spin_min_w.setSpecialValueText("unchanged")
        self._spin_min_w.setPrefix("Min W ")
        frm.addWidget(self._spin_min_w)

        self._spin_fix_w = QSpinBox()
        self._spin_fix_w.setRange(0, 6400)
        self._spin_fix_w.setSpecialValueText("unset")
        self._spin_fix_w.setPrefix("Fixed W ")
        frm.addWidget(self._spin_fix_w)

        self._spin_col_w = QSpinBox()
        self._spin_col_w.setRange(20, 8000)
        self._spin_col_w.setPrefix("Column W ")
        self._spin_col_w.setEnabled(False)
        frm.addWidget(self._spin_col_w)

        cur_lay.addLayout(frm)

        self._cb_prefs = QCheckBox("Persist column width to saved table prefs")
        self._cb_prefs.setToolTip("Writes widths_by_name into your config JSON when applying a column.")
        cur_lay.addWidget(self._cb_prefs)

        btn_row = QHBoxLayout()
        ap = QPushButton("Apply")
        ap.clicked.connect(self._on_apply)
        btn_row.addWidget(ap)
        rs = QPushButton("Revert pick")
        rs.clicked.connect(self._on_revert)
        rs.setToolTip("Restores font + sizes captured at pick time.")
        btn_row.addWidget(rs)
        add_rep = QPushButton("Add to export list")
        add_rep.clicked.connect(self._on_add_report)
        btn_row.addWidget(add_rep)
        cur_lay.addLayout(btn_row)
        lay.addWidget(cur_box)

        rep_box = QGroupBox("Session export")
        rep_lay = QVBoxLayout(rep_box)
        self._rep_summary = QLabel("Entries: 0")
        rep_lay.addWidget(self._rep_summary)
        br = QHBoxLayout()
        b_copy = QPushButton("Copy JSON")
        b_copy.clicked.connect(self._on_copy_report)
        br.addWidget(b_copy)
        b_save = QPushButton("Save JSON…")
        b_save.clicked.connect(self._on_save_report)
        br.addWidget(b_save)
        b_clear = QPushButton("Clear list")
        b_clear.clicked.connect(self._on_clear_report)
        br.addWidget(b_clear)
        rep_lay.addLayout(br)
        lay.addWidget(rep_box)

        self.setWidget(cw)
        self._reset_inspector_spins_only()
        self._filter_installed = False

    def install_app_filter(self) -> None:
        app = QApplication.instance()
        if app is None or self._filter_installed:
            return
        app.installEventFilter(self._filter)
        self._filter_installed = True

    def remove_app_filter(self) -> None:
        try:
            app = QApplication.instance()
            if app is None:
                return
            app.removeEventFilter(self._filter)
        except Exception:
            pass
        self._filter_installed = False

    def shutdown(self) -> None:
        self._filter.set_armed(False)
        self.remove_app_filter()

    def _reset_inspector_spins_only(self) -> None:
        self._spin_font.setValue(11.0)
        self._spin_min_w.setValue(0)
        self._spin_fix_w.setValue(0)
        self._spin_col_w.setEnabled(False)
        self._spin_col_w.setValue(240)

    def _on_arm_pick(self) -> None:
        self._filter.set_armed(True)
        self._lbl_status.setText("Armed: Ctrl+Shift+left-click a control…")

    def on_pick_finished(self) -> None:
        self._lbl_status.setText("Pick complete.")

    def inspect_at_global_pos(self, clicked: QWidget, global_pos) -> None:
        if clicked is None:
            return
        cur: QWidget | None = clicked
        for _ in range(80):
            if cur is None:
                break
            if isinstance(cur, QHeaderView) and cur.orientation() == Qt.Horizontal:
                parent = cur.parentWidget()
                if isinstance(parent, QTableView):
                    hp = cur.mapFromGlobal(global_pos)
                    lx = cur.logicalIndexAt(hp.x())
                    if lx >= 0:
                        self._set_table_column(parent, lx)
                        return
                    self._set_widget_target(parent)
                    return
            cur = cur.parentWidget()

        cur = clicked
        for _ in range(80):
            if cur is None:
                break
            if isinstance(cur, QTableView):
                vp = cur.viewport()
                if vp is None:
                    cur = cur.parentWidget()
                    continue
                lp = vp.mapFromGlobal(global_pos)
                idx = cur.indexAt(lp)
                if idx.isValid():
                    self._set_table_column(cur, idx.column())
                else:
                    self._set_widget_target(cur)
                return
            cur = cur.parentWidget()

        self._set_widget_target(clicked)

    def _set_widget_target(self, w: QWidget) -> None:
        oid = _fallback_id(w)
        lbl = _human_label(w)
        f = w.font()
        fp = float(f.pointSizeF()) if f.pointSizeF() > 0 else float(f.pointSize())

        mw0 = int(w.minimumWidth())
        mxw0 = int(w.maximumWidth())
        notes_parts = [_stylesheet_note(w)]
        notes = "; ".join(p for p in notes_parts if p)

        self._current = {
            "kind": "widget",
            "object_id": oid,
            "class_name": w.metaObject().className(),
            "human_label": lbl,
            "chain": _chain_summary(w),
            "window_title": _window_title_for(w),
            "font_original": fp,
            "min_w_original": mw0,
            "max_w_original": mxw0,
            "widget_ref": w,
            "column_logical": None,
            "table_ref": None,
            "logical_index": -1,
            "prefs_key_used": None,
            "column_width_original": None,
            "notes": notes,
        }
        lines = [
            f"id: {oid}",
            f"class: {self._current['class_name']}",
            f"label: {lbl!r}",
            f"window: {self._current['window_title']!r}",
            f"path: {_chain_summary(w)}",
            "",
            _stylesheet_note(w) or "",
        ]
        self._detail.setPlainText("\n".join(lines).strip())

        self._spin_font.setValue(fp)
        self._spin_min_w.setValue(0)
        self._spin_fix_w.setValue(0 if w.maximumWidth() >= 16777214 else mxw0)
        self._spin_col_w.setEnabled(False)

    def _set_table_column(self, table: QTableView, logical_index: int) -> None:
        model = table.model()
        col_name = ""
        if model is not None:
            col_name = str(model.headerData(logical_index, Qt.Horizontal, HEADER_KEY_ROLE) or "")
        hdr = table.horizontalHeader()
        cw0 = hdr.sectionSize(logical_index) if hdr else table.columnWidth(logical_index)
        prefs_key = _prefs_key_for_table(table)

        oid = _fallback_id(table)
        fid = f"{prefs_key}/{col_name}/width" if col_name else f"{prefs_key}/col_{logical_index}/width"

        f = table.font()
        fp = float(f.pointSizeF()) if f.pointSizeF() > 0 else float(f.pointSize())

        mw0 = int(table.minimumWidth())
        mxw0 = int(table.maximumWidth())
        notes = "; ".join(
            filter(None, [_stylesheet_note(table), f'logical_column="{col_name}"'])
        )

        self._current = {
            "kind": "table_column",
            "object_id": fid,
            "class_name": f"{table.metaObject().className()}::{col_name or logical_index}",
            "human_label": col_name,
            "chain": _chain_summary(table),
            "window_title": _window_title_for(table),
            "font_original": fp,
            "min_w_original": mw0,
            "max_w_original": mxw0,
            "widget_ref": table,
            "column_logical": col_name if col_name else str(logical_index),
            "table_ref": table,
            "logical_index": logical_index,
            "prefs_key_used": prefs_key,
            "column_width_original": int(cw0),
            "notes": notes,
        }

        lines = [
            f"id: {fid}",
            f"fallback_widget: {oid}",
            f"table_prefs_key: {prefs_key}",
            f'column_logical: "{col_name}"',
            f"logical_index: {logical_index}",
            f"column_width_px: {cw0}",
            f"path: {_chain_summary(table)}",
            "",
            notes,
        ]
        self._detail.setPlainText("\n".join(lines).strip())

        self._spin_font.setValue(fp)
        self._spin_min_w.setValue(0)
        self._spin_fix_w.setValue(0 if table.maximumWidth() >= 16777214 else mxw0)
        self._spin_col_w.setEnabled(True)
        self._spin_col_w.setValue(int(cw0))

    def _on_apply(self) -> None:
        if not self._current:
            return
        cur = self._current
        if cur["kind"] == "widget":
            w = cur["widget_ref"]
            if w is None:
                return
            f = QFont(w.font())
            f.setPointSizeF(float(self._spin_font.value()))
            w.setFont(f)
            if self._spin_min_w.value() > 0:
                w.setMinimumWidth(int(self._spin_min_w.value()))
            if self._spin_fix_w.value() > 0:
                w.setMaximumWidth(int(self._spin_fix_w.value()))
                w.setMinimumWidth(min(w.minimumWidth(), int(self._spin_fix_w.value())))
            else:
                try:
                    w.setMaximumWidth(16777215)
                except Exception:
                    pass
            try:
                w.updateGeometry()
                w.update()
            except Exception:
                pass
            return

        if cur["kind"] == "table_column":
            table: QTableView = cur["table_ref"]
            li = int(cur["logical_index"])
            hdr = table.horizontalHeader()
            wcol = int(self._spin_col_w.value())
            if hdr:
                hdr.resizeSection(li, wcol)
            else:
                table.setColumnWidth(li, wcol)

            f = QFont(table.font())
            f.setPointSizeF(float(self._spin_font.value()))
            table.setFont(f)

            if self._cb_prefs.isChecked() and cur.get("prefs_key_used") and cur.get("column_logical"):
                try:
                    st = getattr(self._mw, "settings", None)
                    pk = str(cur["prefs_key_used"])
                    cname = str(cur["column_logical"])
                    widths = st.value(f"{pk}/widths_by_name", {}) or {}
                    if not isinstance(widths, dict):
                        widths = {}
                    widths = dict(widths)
                    widths[cname] = int(wcol)
                    st.setValue(f"{pk}/widths_by_name", widths)
                except Exception:
                    pass

    def _on_revert(self) -> None:
        if not self._current:
            return
        cur = self._current
        try:
            if cur["kind"] == "widget":
                w = cur["widget_ref"]
                if w:
                    ff = QFont(w.font())
                    ff.setPointSizeF(float(cur["font_original"]))
                    w.setFont(ff)
                    w.setMinimumWidth(int(cur["min_w_original"]))
                    mw = cur["max_w_original"]
                    w.setMaximumWidth(int(mw))
            elif cur["kind"] == "table_column":
                table: QTableView = cur["table_ref"]
                li = int(cur["logical_index"])
                hdr = table.horizontalHeader()
                w0 = int(cur["column_width_original"] or 0)
                if w0 > 0:
                    if hdr:
                        hdr.resizeSection(li, w0)
                    else:
                        table.setColumnWidth(li, w0)
                ff = QFont(table.font())
                ff.setPointSizeF(float(cur["font_original"]))
                table.setFont(ff)
                self._spin_col_w.setValue(w0 if w0 > 0 else self._spin_col_w.value())

            self._spin_font.setValue(float(cur["font_original"]))
        except Exception:
            pass

    def _export_dict_for_current(self) -> dict:
        if not self._current:
            return {}
        c = self._current
        out = {
            "kind": c["kind"],
            "id": c["object_id"],
            "class_name": c["class_name"],
            "human_label": c["human_label"],
            "parent_chain": c["chain"],
            "window_title": c["window_title"],
            "font_pt": float(self._spin_font.value()),
            "min_width": int(self._spin_min_w.value()) if self._spin_min_w.value() > 0 else None,
            "fixed_width": int(self._spin_fix_w.value()) if self._spin_fix_w.value() > 0 else None,
            "table_prefs_key": c.get("prefs_key_used"),
            "column": c.get("column_logical"),
            "column_width": int(self._spin_col_w.value()) if c["kind"] == "table_column" else None,
            "notes": c.get("notes") or "",
        }
        return out

    def _on_add_report(self) -> None:
        if not self._current:
            return
        self._report_rows.append(self._export_dict_for_current())
        self._rep_summary.setText(f"Entries: {len(self._report_rows)}")

    def _on_clear_report(self) -> None:
        self._report_rows.clear()
        self._rep_summary.setText("Entries: 0")

    def _report_json_text(self) -> str:
        return json.dumps({"generated": datetime.now().isoformat(), "entries": self._report_rows}, indent=2)

    def _on_copy_report(self) -> None:
        QGuiApplication.clipboard().setText(self._report_json_text())

    def _on_save_report(self) -> None:
        default_dir = app_config_dir()
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save layout tuning report",
            f"{default_dir}/layout_tuning_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            "JSON (*.json)",
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(self._report_json_text())
        except Exception as e:
            QMessageBox.warning(self, "Save", str(e))


# Re-export QAbstractButton imported only for typing _human_label
__all__ = ["LayoutTuningDock"]
