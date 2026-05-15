from __future__ import annotations

from dataclasses import dataclass

from PyQt5.QtCore import QDate
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .qt_chrome import strip_window_context_help


@dataclass
class ReviewFilters:
    from_date: QDate | None
    to_date: QDate | None
    sender_contains: str | None
    text_contains: str | None
    tagged_only: bool
    sender_exact: str | None  # display string from combo; None / "All senders" = off
    message_kind: str | None  # None / "All" / "dm" / "tweet"
    media_mode: str | None  # None / "All" / "with" / "without"


_DATE_DISPLAY = "MM-dd-yy"


class FilterDialog(QDialog):
    def __init__(
        self,
        current: ReviewFilters,
        unique_senders: list[str],
        parent=None,
        *,
        data_date_min: QDate | None = None,
        data_date_max: QDate | None = None,
    ):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Message filters")
        self.resize(700, 580)
        self._unique_senders = unique_senders

        app = QApplication.instance()
        body = QFont(app.font() if app else self.font())
        if body.pointSizeF() > 0:
            body.setPointSizeF(body.pointSizeF() + 2.0)
        elif body.pointSize() > 0:
            body.setPointSize(body.pointSize() + 2)
        else:
            body.setPointSize(12)
        self.setFont(body)

        today = QDate.currentDate()
        if data_date_min is not None and data_date_max is not None:
            self._range_from = data_date_min
            self._range_to = data_date_max
        else:
            self._range_from = today
            self._range_to = today

        layout = QVBoxLayout(self)

        date_group = QGroupBox("Date range (by message timestamp, best effort)")
        df = QFormLayout()
        self.from_date = QDateEdit()
        self.from_date.setCalendarPopup(True)
        self.from_date.setDisplayFormat(_DATE_DISPLAY)
        self.from_date.setSpecialValueText("")
        self.from_date.setDate(self._range_from)
        self.from_date.setEnabled(False)
        self.to_date = QDateEdit()
        self.to_date.setCalendarPopup(True)
        self.to_date.setDisplayFormat(_DATE_DISPLAY)
        self.to_date.setDate(self._range_to)
        self.to_date.setEnabled(False)
        self.cb_from = QCheckBox("Enable")
        self.cb_to = QCheckBox("Enable")
        self.cb_from.toggled.connect(self.from_date.setEnabled)
        self.cb_to.toggled.connect(self.to_date.setEnabled)
        df.addRow("From:", self._row(self.cb_from, self.from_date))
        df.addRow("To:", self._row(self.cb_to, self.to_date))
        date_group.setLayout(df)
        layout.addWidget(date_group)

        if current.from_date:
            self.cb_from.setChecked(True)
            self.from_date.setEnabled(True)
            self.from_date.setDate(current.from_date)
        if current.to_date:
            self.cb_to.setChecked(True)
            self.to_date.setEnabled(True)
            self.to_date.setDate(current.to_date)

        pick_group = QGroupBox("Quick filters")
        pf = QFormLayout()

        self.sender_pick = QComboBox()
        self.sender_pick.addItem("All senders")
        for s in sorted(unique_senders):
            self.sender_pick.addItem(s)
        se = current.sender_exact or "All senders"
        idx = self.sender_pick.findText(se)
        if idx >= 0:
            self.sender_pick.setCurrentIndex(idx)
        pf.addRow("Sender:", self.sender_pick)

        self.kind_pick = QComboBox()
        self.kind_pick.addItems(["All kinds", "Direct messages only", "Tweets only"])
        mapping = {None: 0, "All": 0, "dm": 1, "tweet": 2}
        self.kind_pick.setCurrentIndex(mapping.get(current.message_kind, 0))
        pf.addRow("Message kind:", self.kind_pick)

        self.media_pick = QComboBox()
        self.media_pick.addItems(["All", "With media only", "Without media"])
        mm = {None: 0, "All": 0, "with": 1, "without": 2}
        self.media_pick.setCurrentIndex(mm.get(current.media_mode, 0))
        pf.addRow("Media:", self.media_pick)

        pick_group.setLayout(pf)
        layout.addWidget(pick_group)

        adv = QGroupBox("Text contains (substring)")
        af = QFormLayout()
        self.sender = QLineEdit()
        self.sender.setPlaceholderText("Sender field contains…")
        self.text = QLineEdit()
        self.text.setPlaceholderText("Message text contains…")
        self.tagged_only = QCheckBox("Tagged only")
        self.sender.setText(current.sender_contains or "")
        self.text.setText(current.text_contains or "")
        self.tagged_only.setChecked(bool(current.tagged_only))
        af.addRow("Sender contains:", self.sender)
        af.addRow("Text contains:", self.text)
        af.addRow("", self.tagged_only)
        adv.setLayout(af)
        layout.addWidget(adv)

        clear_row = QHBoxLayout()
        clear_btn = QPushButton("Clear all filters")
        clear_btn.clicked.connect(self._reset)
        clear_row.addWidget(clear_btn)
        clear_row.addStretch()
        layout.addLayout(clear_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        for w in self.findChildren(QWidget):
            w.setFont(body)

    def _row(self, cb: QCheckBox, edit: QDateEdit):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(cb)
        h.addWidget(edit, 1)
        return w

    def _reset(self):
        self.cb_from.setChecked(False)
        self.cb_to.setChecked(False)
        self.from_date.setDate(self._range_from)
        self.to_date.setDate(self._range_to)
        self.sender_pick.setCurrentIndex(0)
        self.kind_pick.setCurrentIndex(0)
        self.media_pick.setCurrentIndex(0)
        self.sender.setText("")
        self.text.setText("")
        self.tagged_only.setChecked(False)

    def get_filters(self) -> ReviewFilters:
        kind = self.kind_pick.currentIndex()
        message_kind = None if kind == 0 else ("dm" if kind == 1 else "tweet")
        media_i = self.media_pick.currentIndex()
        media_mode = None if media_i == 0 else ("with" if media_i == 1 else "without")
        sender_ex = self.sender_pick.currentText().strip()
        if not sender_ex or sender_ex == "All senders":
            sender_ex = None
        return ReviewFilters(
            from_date=self.from_date.date() if self.cb_from.isChecked() else None,
            to_date=self.to_date.date() if self.cb_to.isChecked() else None,
            sender_contains=self.sender.text().strip() or None,
            text_contains=self.text.text().strip() or None,
            tagged_only=bool(self.tagged_only.isChecked()),
            sender_exact=sender_ex,
            message_kind=message_kind,
            media_mode=media_mode,
        )
