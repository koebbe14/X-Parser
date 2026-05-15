from __future__ import annotations

import json

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

KEYWORD_DIALOG_FONT_EXTRA_PT = 2.0


def _keyword_ui_font() -> QFont:
    app = QApplication.instance()
    f = QFont(app.font() if app is not None else QFont())
    if f.pointSizeF() > 0:
        f.setPointSizeF(f.pointSizeF() + KEYWORD_DIALOG_FONT_EXTRA_PT)
    elif f.pointSize() > 0:
        f.setPointSize(f.pointSize() + int(KEYWORD_DIALOG_FONT_EXTRA_PT))
    else:
        f.setPointSize(12)
    return f

from ..app_config import SettingsLike
from .qt_chrome import message_question, message_warning, strip_window_context_help


def decode_keyword_lists(settings: SettingsLike) -> dict[str, dict]:
    raw = settings.value("keyword_lists_json", "", type=str)
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return {str(k): v for k, v in data.items() if isinstance(v, dict)}
        except Exception:
            pass
    return {"Default": {"keywords": []}}


def save_keyword_lists(settings: SettingsLike, data: dict[str, dict]) -> None:
    settings.setValue("keyword_lists_json", json.dumps(data, indent=2))


def highlight_specs_from_settings(settings: SettingsLike) -> list[tuple[str, bool]]:
    lists = decode_keyword_lists(settings)
    try:
        hl = json.loads(settings.value("keyword_highlight_json", '["Default"]', type=str) or '["Default"]')
    except Exception:
        hl = ["Default"]
    if not isinstance(hl, list):
        hl = ["Default"]
    specs: list[tuple[str, bool]] = []
    for name in hl:
        info = lists.get(str(name), {})
        for w in info.get("keywords", []):
            if w:
                specs.append((str(w), True))
    return specs


def search_keyword_terms_from_settings(settings: SettingsLike) -> list[tuple[str, bool]]:
    lists = decode_keyword_lists(settings)
    try:
        sr = json.loads(settings.value("keyword_search_json", '["Default"]', type=str) or '["Default"]')
    except Exception:
        sr = ["Default"]
    if not isinstance(sr, list):
        sr = ["Default"]
    terms: list[tuple[str, bool]] = []
    for name in sr:
        info = lists.get(str(name), {})
        for w in info.get("keywords", []):
            if w:
                terms.append((str(w), True))
    return terms


class KeywordManagerDialog(QDialog):
    def __init__(self, *, settings: SettingsLike, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Manage keyword lists")
        self.setFont(_keyword_ui_font())
        self.resize(1040, 720)
        self._settings = settings
        self._lists = decode_keyword_lists(settings)
        self._current: str | None = None

        main = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Lists"))
        self.names = QListWidget()
        self.names.currentRowChanged.connect(self._switch_list)
        left.addWidget(self.names, 1)
        row = QHBoxLayout()
        self.btn_new = QPushButton("New list")
        self.btn_ren = QPushButton("Rename")
        self.btn_del = QPushButton("Delete")
        row.addWidget(self.btn_new)
        row.addWidget(self.btn_ren)
        row.addWidget(self.btn_del)
        left.addLayout(row)

        right = QVBoxLayout()
        self.title = QLabel("None selected")
        self.editor = QTextEdit()
        self.editor.setPlaceholderText("One keyword per line (whole-word match, case-insensitive)")
        right.addWidget(self.title)
        right.addWidget(self.editor, 1)

        main.addLayout(left, 1)
        main.addLayout(right, 2)

        lay = QVBoxLayout(self)
        lay.addLayout(main)

        act = QGroupBox("Which lists are active")
        alay = QVBoxLayout(act)

        alay.addWidget(QLabel("Highlighting (all tables):"))
        self._hl_panel = QWidget()
        self._hl_checks_layout = QVBoxLayout(self._hl_panel)
        self._hl_checks_layout.setContentsMargins(0, 0, 0, 0)
        self._hl_scroll = QScrollArea()
        self._hl_scroll.setWidgetResizable(True)
        self._hl_scroll.setMinimumHeight(140)
        self._hl_scroll.setWidget(self._hl_panel)
        alay.addWidget(self._hl_scroll)

        alay.addWidget(QLabel("Global search:"))
        self._sr_panel = QWidget()
        self._sr_checks_layout = QVBoxLayout(self._sr_panel)
        self._sr_checks_layout.setContentsMargins(0, 0, 0, 0)
        self._sr_scroll = QScrollArea()
        self._sr_scroll.setWidgetResizable(True)
        self._sr_scroll.setMinimumHeight(140)
        self._sr_scroll.setWidget(self._sr_panel)
        alay.addWidget(self._sr_scroll)

        self._hl_checks: dict[str, QCheckBox] = {}
        self._sr_checks: dict[str, QCheckBox] = {}
        lay.addWidget(act)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self._apply_keyword_widget_fonts()

        self.btn_new.clicked.connect(self._new_list)
        self.btn_ren.clicked.connect(self._rename_list)
        self.btn_del.clicked.connect(self._delete_list)
        self.editor.textChanged.connect(self._schedule_save_editor)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._flush_editor)

        try:
            hl_names = json.loads(self._settings.value("keyword_highlight_json", '["Default"]', type=str) or '["Default"]')
        except Exception:
            hl_names = ["Default"]
        try:
            sr_names = json.loads(self._settings.value("keyword_search_json", '["Default"]', type=str) or '["Default"]')
        except Exception:
            sr_names = ["Default"]
        self._hl_active = set(hl_names) if isinstance(hl_names, list) else {"Default"}
        self._sr_active = set(sr_names) if isinstance(sr_names, list) else {"Default"}

        if "Default" not in self._lists:
            self._lists["Default"] = {"keywords": []}
        self._populate_names()
        QTimer.singleShot(0, self._pick_initial)

    def _apply_keyword_widget_fonts(self) -> None:
        f = self.font()
        for w in self.findChildren(QLabel):
            w.setFont(f)
        for w in self.findChildren(QPushButton):
            w.setFont(f)
        for w in self.findChildren(QCheckBox):
            w.setFont(f)
        for w in self.findChildren(QGroupBox):
            w.setFont(f)
        for lw in (self.names,):
            lw.setFont(f)
        self.editor.setFont(f)
        for cb in (*self._hl_checks.values(), *self._sr_checks.values()):
            cb.setFont(f)

    def _font_for_list_items(self, w: QListWidget) -> None:
        f = self.font()
        for i in range(w.count()):
            it = w.item(i)
            if it is not None:
                it.setFont(f)

    def _rebuild_active_list_checkboxes(self) -> None:
        f = self.font()

        def clear_layout(layout: QVBoxLayout) -> None:
            while layout.count():
                item = layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()

        clear_layout(self._hl_checks_layout)
        clear_layout(self._sr_checks_layout)
        self._hl_checks = {}
        self._sr_checks = {}

        for n in sorted(self._lists.keys()):
            hlc = QCheckBox(n)
            hlc.setChecked(n in self._hl_active)
            hlc.setFont(f)
            self._hl_checks[n] = hlc
            self._hl_checks_layout.addWidget(hlc)

            src = QCheckBox(n)
            src.setChecked(n in self._sr_active)
            src.setFont(f)
            self._sr_checks[n] = src
            self._sr_checks_layout.addWidget(src)

        self._hl_checks_layout.addStretch(1)
        self._sr_checks_layout.addStretch(1)

    def _populate_names(self):
        self.names.blockSignals(True)
        self.names.clear()
        for n in sorted(self._lists.keys()):
            self.names.addItem(n)
        self.names.blockSignals(False)

        self._rebuild_active_list_checkboxes()
        self._font_for_list_items(self.names)

    def _checked_active_names(self, mapping: dict[str, QCheckBox]) -> set[str]:
        return {n for n, cb in mapping.items() if cb.isChecked()}

    def _pick_initial(self):
        if self.names.count() > 0:
            self.names.setCurrentRow(0)

    def _switch_list(self, row: int):
        self._flush_editor()
        if row < 0 or row >= self.names.count():
            self._current = None
            self.title.setText("None selected")
            self.editor.blockSignals(True)
            self.editor.clear()
            self.editor.blockSignals(False)
            return
        name = self.names.item(row).text()
        self._current = name
        self.title.setText(name)
        info = self._lists.get(name, {"keywords": []})
        words_ = info.get("keywords", [])
        words: list[str] = [str(w) for w in words_ if w]
        self.editor.blockSignals(True)
        self.editor.setPlainText("\n".join(words))
        self.editor.blockSignals(False)

    def _schedule_save_editor(self):
        self._timer.start(400)

    def _flush_editor(self):
        if not self._current:
            return
        lines = [ln.strip() for ln in self.editor.toPlainText().splitlines() if ln.strip()]
        info = self._lists.setdefault(self._current, {"keywords": []})
        info["keywords"] = lines
        info.pop("whole_word", None)
        save_keyword_lists(self._settings, self._lists)

    def _new_list(self):
        name, ok = QInputDialog.getText(self, "New list", "List name:")
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in self._lists:
            message_warning(self, "Keywords", f"List '{name}' already exists.")
            return
        self._lists[name] = {"keywords": []}
        save_keyword_lists(self._settings, self._lists)
        self._populate_names()
        items = self.names.findItems(name, Qt.MatchExactly)
        if items:
            self.names.setCurrentItem(items[0])

    def _rename_list(self):
        if not self._current:
            return
        old = self._current
        new, ok = QInputDialog.getText(self, "Rename list", "New name:", text=old)
        if not ok or not new.strip() or new.strip() == old:
            return
        new = new.strip()
        if new in self._lists:
            message_warning(self, "Keywords", f"List '{new}' already exists.")
            return
        self._lists[new] = self._lists.pop(old)
        self._hl_active = {new if x == old else x for x in self._hl_active}
        self._sr_active = {new if x == old else x for x in self._sr_active}
        save_keyword_lists(self._settings, self._lists)
        self._populate_names()
        items = self.names.findItems(new, Qt.MatchExactly)
        if items:
            self.names.setCurrentItem(items[0])

    def _delete_list(self):
        if not self._current:
            return
        name = self._current
        if (
            message_question(self, "Delete list", f"Delete '{name}'?", QMessageBox.Yes | QMessageBox.No)
            != QMessageBox.Yes
        ):
            return
        del self._lists[name]
        self._hl_active.discard(name)
        self._sr_active.discard(name)
        save_keyword_lists(self._settings, self._lists)
        self._current = None
        self._populate_names()
        if self.names.count():
            self.names.setCurrentRow(0)

    def _accept(self):
        self._flush_editor()
        hl = self._checked_active_names(self._hl_checks)
        sr = self._checked_active_names(self._sr_checks)
        if not hl:
            message_warning(self, "Keywords", "Select at least one list for highlighting.")
            return
        self._settings.setValue("keyword_highlight_json", json.dumps(sorted(hl)))
        self._settings.setValue("keyword_search_json", json.dumps(sorted(sr)))
        self.accept()
