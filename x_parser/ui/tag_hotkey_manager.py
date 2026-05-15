from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QColorDialog,
    QKeySequenceEdit,
)


from collections.abc import Callable

from .qt_chrome import message_information, message_question, message_warning, strip_window_context_help


PROTECTED_TAGS = {"CSAM", "Evidence", "Of Interest", "Child Notable/Age Difficult"}

TAG_HOTKEY_UI_EXTRA_PT = 2.0


def _tag_hotkey_ui_font() -> QFont:
    app = QApplication.instance()
    f = QFont(app.font() if app is not None else QFont())
    if f.pointSizeF() > 0:
        f.setPointSizeF(f.pointSizeF() + TAG_HOTKEY_UI_EXTRA_PT)
    elif f.pointSize() > 0:
        f.setPointSize(f.pointSize() + int(TAG_HOTKEY_UI_EXTRA_PT))
    else:
        f.setPointSize(12)
    return f


class TagHotkeyManagerDialog(QDialog):
    def __init__(
        self,
        *,
        tag_colors: dict[str, str],
        hotkeys: dict[str, str],
        parent=None,
        on_tag_renamed: Callable[[str, str], None] | None = None,
    ):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Manage tags & hotkeys")
        self.setFont(_tag_hotkey_ui_font())
        self.resize(880, 580)
        self._tag_colors = dict(tag_colors)
        self._hotkeys = dict(hotkeys)
        self._on_tag_renamed = on_tag_renamed

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Default tags cannot be removed or renamed; clear the hotkey to disable. "
            "Custom tags can be added or removed below."
        )
        hint.setWordWrap(True)
        hint.setFont(self.font())
        layout.addWidget(hint)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Tag", "Color", "Hotkey"])
        hdr = self.table.horizontalHeader()
        _hf = QFont(self.font())
        _hf.setBold(True)
        hdr.setFont(_hf)
        vh = self.table.verticalHeader()
        vh.setDefaultSectionSize(32)
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("Add tag")
        self.remove_btn = QPushButton("Remove selected tag")
        self.rename_btn = QPushButton("Rename selected tag")
        self.add_btn.clicked.connect(self._add_tag)
        self.remove_btn.clicked.connect(self._remove_tag)
        self.rename_btn.clicked.connect(self._rename_tag)
        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(self.rename_btn)
        btn_row.addWidget(self.remove_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        for b in self.findChildren(QPushButton):
            b.setFont(self.font())

        self._populate()

    def _all_tags(self) -> list[str]:
        tags = sorted(set(self._tag_colors.keys()) | set(self._hotkeys.keys()))
        priority = sorted(PROTECTED_TAGS)
        rest = sorted(t for t in tags if t not in PROTECTED_TAGS and t != "Reviewed")
        return priority + rest

    def _populate(self):
        tags = self._all_tags()
        self.table.setRowCount(len(tags))
        for r, tag in enumerate(tags):
            item = QTableWidgetItem(tag)
            item.setFont(self.font())
            if tag in PROTECTED_TAGS:
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                item.setToolTip("Protected tag label")
            self.table.setItem(r, 0, item)

            color_btn = QPushButton(self._tag_colors.get(tag, "#ffffff"))
            color_btn.setFont(self.font())
            color_btn.clicked.connect(lambda _=False, t=tag, b=color_btn: self._pick_color(t, b))
            self.table.setCellWidget(r, 1, color_btn)

            key_edit = QKeySequenceEdit()
            key_edit.setFont(self.font())
            key_edit.setKeySequence(QKeySequence(self._hotkeys.get(tag, "")))
            self.table.setCellWidget(r, 2, key_edit)
        self.table.resizeColumnsToContents()

    def _pick_color(self, tag: str, btn: QPushButton):
        current = QColor(self._tag_colors.get(tag, "#ffffff"))
        picked = QColorDialog.getColor(current, self, f"Color for {tag}")
        if not picked.isValid():
            return
        hx = picked.name()
        self._tag_colors[tag] = hx
        btn.setText(hx)

    def _add_tag(self):
        name, ok = QInputDialog.getText(self, "New tag", "Tag label:")
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in PROTECTED_TAGS:
            message_warning(self, "Tags", "That label is reserved.")
            return
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.text().lower() == name.lower():
                message_warning(self, "Tags", "A tag with that label already exists.")
                return
        self._tag_colors.setdefault(name, "#ffffff")
        self._hotkeys.setdefault(name, "")
        self._populate()
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)

    def _rename_tag(self):
        r = self.table.currentRow()
        if r < 0:
            message_information(self, "Tags", "Select a row.")
            return
        it = self.table.item(r, 0)
        if not it:
            return
        old = it.text()
        if old in PROTECTED_TAGS:
            message_warning(self, "Tags", "Cannot rename a protected tag.")
            return
        name, ok = QInputDialog.getText(self, "Rename tag", "New label:", text=old)
        if not ok or not name.strip():
            return
        name = name.strip()
        if name != old and name in PROTECTED_TAGS:
            message_warning(self, "Tags", "That label is reserved.")
            return
        for rr in range(self.table.rowCount()):
            oit = self.table.item(rr, 0)
            if oit and oit.text() == name and rr != r:
                message_warning(self, "Tags", "A tag with that label already exists.")
                return
        c = self._tag_colors.pop(old, "#ffffff")
        self._tag_colors[name] = c
        h = self._hotkeys.pop(old, "")
        if h:
            self._hotkeys[name] = h
        if self._on_tag_renamed and name != old:
            self._on_tag_renamed(old, name)
        self._populate()

    def _remove_tag(self):
        r = self.table.currentRow()
        if r < 0:
            message_information(self, "Tags", "Select a row.")
            return
        it = self.table.item(r, 0)
        if not it:
            return
        tag = it.text()
        if tag in PROTECTED_TAGS:
            message_warning(
                self,
                "Tags",
                f"Cannot remove protected tag '{tag}'. Clear its hotkey if you want to hide it from quick use.",
            )
            return
        if message_question(self, "Tags", f"Remove custom tag '{tag}'?", QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        self._tag_colors.pop(tag, None)
        self._hotkeys.pop(tag, None)
        self._populate()

    def get_data(self) -> tuple[dict[str, str], dict[str, str]]:
        tag_colors: dict[str, str] = {}
        hotkeys: dict[str, str] = {}
        for r in range(self.table.rowCount()):
            tag_it = self.table.item(r, 0)
            if not tag_it:
                continue
            tag = tag_it.text().strip()
            if not tag:
                continue
            btn = self.table.cellWidget(r, 1)
            if isinstance(btn, QPushButton):
                tag_colors[tag] = btn.text()
            else:
                tag_colors[tag] = self._tag_colors.get(tag, "#ffffff")
            key_edit = self.table.cellWidget(r, 2)
            if hasattr(key_edit, "keySequence"):
                seq = key_edit.keySequence().toString()
                if seq:
                    hotkeys[tag] = seq
        return tag_colors, hotkeys
