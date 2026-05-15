from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from .qt_chrome import message_question, strip_window_context_help


class EditNoteDialog(QDialog):
    """Ok/Cancel/Delete note. exec_() returns Accepted, Rejected, or RESULT_DELETE."""

    RESULT_DELETE = 2

    def __init__(self, *, title: str, note: str, parent=None, delete_confirm_message: str | None = None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle(title)
        self._delete_confirm_message = delete_confirm_message or (
            "Remove this conversation note permanently?"
        )
        self.resize(700, 450)
        self.text = QPlainTextEdit()
        self.text.setPlainText(note or "")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Note:"))
        layout.addWidget(self.text, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._del_btn = buttons.addButton("Delete note", QDialogButtonBox.DestructiveRole)
        self._del_btn.setEnabled(bool((note or "").strip()))
        self._del_btn.clicked.connect(self._on_delete)
        layout.addWidget(buttons)

    def _on_delete(self) -> None:
        if message_question(
            self,
            "Delete note",
            self._delete_confirm_message,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.done(EditNoteDialog.RESULT_DELETE)

    def get_note(self) -> str:
        return self.text.toPlainText().strip()


class ViewNotesDialog(QDialog):
    """List thread (conversation) and tweet notes; edit or delete."""

    def __init__(
        self,
        *,
        conversation_notes: dict[str, str],
        tweet_notes: dict[str, str] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        strip_window_context_help(self)
        self._conv_notes = conversation_notes
        self._tweet_notes = tweet_notes if tweet_notes is not None else {}
        self.setWindowTitle("All Notes")
        self.resize(900, 600)

        self.list_w = QListWidget()
        self._refresh_list()
        self.editor = QPlainTextEdit()
        self.editor.setReadOnly(True)

        btn_row = QHBoxLayout()
        self.btn_edit = QPushButton("Edit")
        self.btn_edit.clicked.connect(self._edit_selected)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.clicked.connect(self._delete_selected)
        btn_row.addWidget(self.btn_edit)
        btn_row.addWidget(self.btn_delete)
        btn_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Threads and tweets with notes:"))
        layout.addWidget(self.list_w, 1)
        layout.addLayout(btn_row)
        layout.addWidget(QLabel("Preview:"))
        layout.addWidget(self.editor, 1)

        self.list_w.currentItemChanged.connect(self._on_selection_changed)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _refresh_list(self) -> None:
        self.list_w.clear()
        for k in sorted(self._conv_notes.keys()):
            text = (self._conv_notes.get(k) or "").strip()
            if not text:
                continue
            item = QListWidgetItem(f"Thread — {k}")
            item.setData(Qt.UserRole, ("c", k))
            self.list_w.addItem(item)
        for k in sorted(self._tweet_notes.keys()):
            text = (self._tweet_notes.get(k) or "").strip()
            if not text:
                continue
            item = QListWidgetItem(f"Tweet — {k}")
            item.setData(Qt.UserRole, ("t", k))
            self.list_w.addItem(item)

    def _on_selection_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if not current:
            self.editor.clear()
            return
        role = current.data(Qt.UserRole)
        if not isinstance(role, (list, tuple)) or len(role) != 2:
            return
        kind, key = role[0], str(role[1])
        store = self._conv_notes if kind == "c" else self._tweet_notes
        self.editor.setPlainText(store.get(key, ""))

    def _current_entry(self) -> tuple[str, str] | None:
        it = self.list_w.currentItem()
        if not it:
            return None
        role = it.data(Qt.UserRole)
        if not isinstance(role, (list, tuple)) or len(role) != 2:
            return None
        return str(role[0]), str(role[1])

    def _edit_selected(self) -> None:
        ent = self._current_entry()
        if not ent:
            return
        kind, key = ent
        store = self._conv_notes if kind == "c" else self._tweet_notes
        title = f"Thread note: {key}" if kind == "c" else f"Tweet note: {key}"
        del_msg = (
            "Remove this conversation note permanently?"
            if kind == "c"
            else "Remove this tweet note permanently?"
        )
        dlg = EditNoteDialog(
            title=title,
            note=store.get(key, ""),
            parent=self,
            delete_confirm_message=del_msg,
        )
        code = dlg.exec_()
        if code == EditNoteDialog.RESULT_DELETE:
            store.pop(key, None)
            self._refresh_list()
            self.editor.clear()
        elif code == QDialog.Accepted:
            note = dlg.get_note()
            if note:
                store[key] = note
            else:
                store.pop(key, None)
            self._refresh_list()
            want = ("c", key) if kind == "c" else ("t", key)
            for i in range(self.list_w.count()):
                it = self.list_w.item(i)
                if not it:
                    continue
                data = it.data(Qt.UserRole)
                if isinstance(data, (list, tuple)) and len(data) == 2:
                    if str(data[0]) == want[0] and str(data[1]) == str(want[1]):
                        self.list_w.setCurrentItem(it)
                        break
            else:
                self.editor.clear()

    def _delete_selected(self) -> None:
        ent = self._current_entry()
        if not ent:
            return
        kind, key = ent
        store = self._conv_notes if kind == "c" else self._tweet_notes
        label = "thread" if kind == "c" else "tweet"
        if (
            message_question(
                self,
                "Delete note",
                f"Remove {label} note for {key!r}?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        store.pop(key, None)
        self._refresh_list()
        self.editor.clear()
