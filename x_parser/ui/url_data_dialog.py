from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
)

from .qt_chrome import strip_window_context_help
import json

from .url_inspector import KIND_LABELS, UrlEntry, extract_url_entries


class UrlDataDialog(QDialog):
    def __init__(self, *, title: str, raw: object, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle(title)
        self.resize(1560, 980)

        self._entries: list[UrlEntry] = list(extract_url_entries(raw))

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("URL data (deduped):"), 0)
        self._count = QLabel(str(len(self._entries)))
        f = QFont(self._count.font())
        f.setBold(True)
        self._count.setFont(f)
        top.addWidget(self._count, 0)
        top.addStretch(1)
        layout.addLayout(top)

        splitter = QSplitter(self)
        splitter.setOrientation(Qt.Horizontal)
        layout.addWidget(splitter, 1)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        splitter.addWidget(self.list)

        right = QPlainTextEdit()
        right.setReadOnly(True)
        right.setPlaceholderText("Select a URL entry to view details.")
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 2)
        self.detail = right

        for e in self._entries:
            label = KIND_LABELS.get(e.kind, e.kind)
            item = QListWidgetItem(f"{label}: {e.url}")
            item.setData(Qt.UserRole, e)
            self.list.addItem(item)

        self.list.currentItemChanged.connect(self._on_current_changed)

        btn_row = QHBoxLayout()
        self.btn_copy_selected = QPushButton("Copy selected")
        self.btn_copy_all = QPushButton("Copy all (JSON)")
        btn_row.addWidget(self.btn_copy_selected)
        btn_row.addWidget(self.btn_copy_all)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        self.btn_copy_selected.clicked.connect(self._copy_selected)
        self.btn_copy_all.clicked.connect(self._copy_all_json)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

    def _on_current_changed(self, cur: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if cur is None:
            self.detail.setPlainText("")
            return
        e = cur.data(Qt.UserRole)
        if not isinstance(e, UrlEntry):
            self.detail.setPlainText("")
            return
        label = KIND_LABELS.get(e.kind, e.kind)
        self.detail.setPlainText(
            f"Kind: {label}\n"
            f"URL: {e.url}\n"
            f"Meaning: {e.meaning}\n"
            f"Source: {e.source}\n"
        )

    def _copy_selected(self) -> None:
        items = self.list.selectedItems() or []
        if not items:
            return
        lines: list[str] = ["kind\turl\tmeaning\tsource"]
        for it in items:
            e = it.data(Qt.UserRole)
            if not isinstance(e, UrlEntry):
                continue
            # TSV; avoid newlines.
            def clean(s: str) -> str:
                return str(s).replace("\t", " ").replace("\r", " ").replace("\n", " ")

            lines.append(
                "\t".join([clean(e.kind), clean(e.url), clean(e.meaning), clean(e.source)])
            )
        QApplication.clipboard().setText("\n".join(lines))

    def _copy_all_json(self) -> None:
        payload = [
            {"kind": e.kind, "url": e.url, "meaning": e.meaning, "source": e.source}
            for e in self._entries
        ]
        QApplication.clipboard().setText(json.dumps(payload, ensure_ascii=False, indent=2))

