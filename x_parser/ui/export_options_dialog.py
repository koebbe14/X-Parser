from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QScrollArea,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .export_report import THREAD_EXPORT_COLS, TWEET_EXPORT_COLS
from .qt_chrome import message_warning, strip_window_context_help

RECORDS_EXPORT_BASE_COLS = ["Record Type", "Source"]
MEDIA_EXPORT_COLS = ["Thumbnail", "File Path", "Source Stem", "Tags"]
USERS_EXPORT_COLS = ["UserID", "Handle", "Source", "Occurrences"]


def _no_wheel_combo(combo: QComboBox):
    def _ignore(event):
        event.ignore()
    combo.wheelEvent = _ignore


def _scrollable_fields_group(title: str, col_names: list[str]) -> tuple[QGroupBox, QCheckBox, list[QCheckBox]]:
    """Build a fields group with a scroll area and Select all toggle."""
    group = QGroupBox(title)
    group.setStyleSheet(
        "QGroupBox { font-weight: bold; font-size: 10pt; }"
        "QGroupBox::title { subcontrol-origin: margin; padding: 2px 6px; }"
    )
    outer = QVBoxLayout()
    outer.setContentsMargins(4, 6, 4, 4)

    cb_all = QCheckBox("Select all")
    cb_all.setChecked(True)
    outer.addWidget(cb_all)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setMinimumHeight(120)
    scroll.setMaximumHeight(220)
    inner = QWidget()
    inner_l = QVBoxLayout(inner)
    inner_l.setContentsMargins(4, 2, 4, 2)
    inner_l.setSpacing(2)

    checkboxes: list[QCheckBox] = []
    for name in col_names:
        cb = QCheckBox(name)
        cb.setChecked(True)
        inner_l.addWidget(cb)
        checkboxes.append(cb)
    inner_l.addStretch()

    scroll.setWidget(inner)
    outer.addWidget(scroll)
    group.setLayout(outer)

    def _toggle(state):
        on = state == Qt.Checked
        for c in checkboxes:
            c.setChecked(on)
    cb_all.stateChanged.connect(_toggle)

    return group, cb_all, checkboxes


class ExportOptionsDialog(QDialog):
    """Unified export dialog supporting Threads, Tweets, Records, Media, and Users."""

    def __init__(
        self,
        parent=None,
        *,
        pre_select: str = "threads",
        conversation_info: list[tuple[str, bool, str]] | None = None,
        available_stems: list[tuple[str, str]] | None = None,
    ):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Export Options")
        from PyQt5.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            avail = scr.availableGeometry()
            self.resize(int(avail.width() * 0.50), int(avail.height() * 0.92))
        else:
            self.resize(960, 1020)
        self._conversation_info = conversation_info or []
        self._available_stems = available_stems or []

        main_l = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)

        # == Threads ==========================================================
        self.cb_threads = QCheckBox("Threads")
        self.cb_threads.setStyleSheet("font-weight: bold;")
        self.cb_threads.stateChanged.connect(self._sync_threads_ui)
        layout.addWidget(self.cb_threads)

        self._threads_scope_group = QButtonGroup(self)
        self.rb_threads_all = QRadioButton("All conversations")
        self.rb_threads_selected = QRadioButton("Selected conversations only")
        self.rb_threads_filtered = QRadioButton("Current filtered view")
        self.rb_threads_tagged = QRadioButton("Tagged messages only")
        self.rb_threads_all.setChecked(True)
        self._threads_radios = [
            self.rb_threads_all, self.rb_threads_selected,
            self.rb_threads_filtered, self.rb_threads_tagged,
        ]

        threads_indent = QVBoxLayout()
        threads_indent.setContentsMargins(24, 0, 0, 8)

        threads_indent.addWidget(self.rb_threads_all)
        self._threads_scope_group.addButton(self.rb_threads_all)

        threads_indent.addWidget(self.rb_threads_selected)
        self._threads_scope_group.addButton(self.rb_threads_selected)

        # Conversation tree sits directly under "Selected conversations only"
        self.rb_threads_selected.toggled.connect(self._toggle_conv_tree)
        self._conv_tree = QTreeWidget()
        self._conv_tree.setHeaderHidden(True)
        self._conv_tree.setMaximumHeight(200)
        self._conv_tree.setVisible(False)
        self._build_conv_tree()
        threads_indent.addWidget(self._conv_tree)

        threads_indent.addWidget(self.rb_threads_filtered)
        self._threads_scope_group.addButton(self.rb_threads_filtered)

        threads_indent.addWidget(self.rb_threads_tagged)
        self._threads_scope_group.addButton(self.rb_threads_tagged)

        # Threads fields (scrollable, inline)
        self._threads_fields_group, self._threads_fields_all_cb, self._threads_field_cbs = \
            _scrollable_fields_group("Threads fields to include", THREAD_EXPORT_COLS)
        threads_indent.addWidget(self._threads_fields_group)

        layout.addLayout(threads_indent)

        # == Tweets ===========================================================
        self.cb_tweets = QCheckBox("Tweets")
        self.cb_tweets.setStyleSheet("font-weight: bold;")
        self.cb_tweets.stateChanged.connect(self._sync_tweets_ui)
        layout.addWidget(self.cb_tweets)

        self._tweets_scope_group = QButtonGroup(self)
        self.rb_tweets_all = QRadioButton("All tweets in production")
        self.rb_tweets_filtered = QRadioButton("Current filtered view (table as shown)")
        self.rb_tweets_tagged = QRadioButton("Tagged tweets only")
        self.rb_tweets_all.setChecked(True)
        self._tweets_radios = [
            self.rb_tweets_all, self.rb_tweets_filtered, self.rb_tweets_tagged,
        ]
        tweets_indent = QVBoxLayout()
        tweets_indent.setContentsMargins(24, 0, 0, 8)
        for rb in self._tweets_radios:
            self._tweets_scope_group.addButton(rb)
            tweets_indent.addWidget(rb)

        # Tweets fields (scrollable, inline)
        self._tweets_fields_group, self._tweets_fields_all_cb, self._tweets_field_cbs = \
            _scrollable_fields_group("Tweets fields to include", TWEET_EXPORT_COLS)
        tweets_indent.addWidget(self._tweets_fields_group)

        layout.addLayout(tweets_indent)

        # == Records ==========================================================
        self.cb_records = QCheckBox("Records")
        self.cb_records.setStyleSheet("font-weight: bold;")
        self.cb_records.stateChanged.connect(self._sync_records_ui)
        layout.addWidget(self.cb_records)

        self._records_scope_group = QButtonGroup(self)
        self.rb_records_all = QRadioButton("All record types")
        self.rb_records_selected = QRadioButton("Selected record types")
        self.rb_records_tagged = QRadioButton("Tagged records only")
        self.rb_records_all.setChecked(True)
        self._records_radios = [
            self.rb_records_all, self.rb_records_selected, self.rb_records_tagged,
        ]

        records_indent = QVBoxLayout()
        records_indent.setContentsMargins(24, 0, 0, 8)

        records_indent.addWidget(self.rb_records_all)
        self._records_scope_group.addButton(self.rb_records_all)

        records_indent.addWidget(self.rb_records_selected)
        self._records_scope_group.addButton(self.rb_records_selected)

        # Stem tree sits directly under "Selected record types"
        self.rb_records_selected.toggled.connect(self._toggle_stem_tree)
        self._stem_tree = QTreeWidget()
        self._stem_tree.setHeaderHidden(True)
        self._stem_tree.setMaximumHeight(200)
        self._stem_tree.setVisible(False)
        self._build_stem_tree()
        records_indent.addWidget(self._stem_tree)

        records_indent.addWidget(self.rb_records_tagged)
        self._records_scope_group.addButton(self.rb_records_tagged)

        self._records_fields_note = QLabel(
            "<i>Record columns are determined per record type at export time.</i>"
        )
        self._records_fields_note.setWordWrap(True)
        records_indent.addWidget(self._records_fields_note)

        layout.addLayout(records_indent)

        # == Media ============================================================
        self.cb_media = QCheckBox("Media")
        self.cb_media.setStyleSheet("font-weight: bold;")
        self.cb_media.stateChanged.connect(self._sync_media_ui)
        layout.addWidget(self.cb_media)

        self._media_scope_group = QButtonGroup(self)
        self.rb_media_all = QRadioButton("All media files")
        self.rb_media_tagged = QRadioButton("Tagged media only")
        self.rb_media_all.setChecked(True)
        self._media_radios = [self.rb_media_all, self.rb_media_tagged]
        media_indent = QVBoxLayout()
        media_indent.setContentsMargins(24, 0, 0, 8)
        for rb in self._media_radios:
            self._media_scope_group.addButton(rb)
            media_indent.addWidget(rb)
        self._media_note = QLabel(
            "<i>Media attached to Threads or Tweets is exported with those "
            "categories separately. This exports standalone media files only.</i>"
        )
        self._media_note.setWordWrap(True)
        media_indent.addWidget(self._media_note)

        self._media_fields_group, self._media_fields_all_cb, self._media_field_cbs = \
            _scrollable_fields_group("Media fields to include", MEDIA_EXPORT_COLS)
        media_indent.addWidget(self._media_fields_group)

        layout.addLayout(media_indent)

        # == Users ============================================================
        self.cb_users = QCheckBox("Users")
        self.cb_users.setStyleSheet("font-weight: bold;")
        self.cb_users.stateChanged.connect(self._sync_users_ui)
        layout.addWidget(self.cb_users)

        users_indent = QVBoxLayout()
        users_indent.setContentsMargins(24, 0, 0, 8)
        self._users_lbl = QLabel("All users in directory")
        users_indent.addWidget(self._users_lbl)

        self._users_fields_group, self._users_fields_all_cb, self._users_field_cbs = \
            _scrollable_fields_group("Users fields to include", USERS_EXPORT_COLS)
        users_indent.addWidget(self._users_fields_group)

        layout.addLayout(users_indent)

        # == Shared options ===================================================
        layout.addSpacing(8)

        san_g = QGroupBox("Sanitize (exported HTML media)")
        san_l = QVBoxLayout()
        self.cb_blur_csam = QCheckBox("Blur CSAM-tagged media")
        self.cb_blur_child = QCheckBox("Blur Child Notable/Age Difficult-tagged media")
        self.cb_blur_all = QCheckBox("Blur all exported media")
        self.cb_blur_ui = QCheckBox("Blur media that is currently blurred in the app")
        san_l.addWidget(self.cb_blur_csam)
        san_l.addWidget(self.cb_blur_child)
        san_l.addWidget(self.cb_blur_all)
        san_l.addWidget(self.cb_blur_ui)
        san_g.setLayout(san_l)
        layout.addWidget(san_g)

        fmt_l = QHBoxLayout()
        fmt_l.addWidget(QLabel("Format:"))
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(["HTML", "CSV"])
        _no_wheel_combo(self.fmt_combo)
        fmt_l.addWidget(self.fmt_combo)
        fmt_l.addStretch()
        layout.addLayout(fmt_l)

        sort_l = QHBoxLayout()
        sort_l.addWidget(QLabel("Sort by:"))
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["User / conversation (default)", "Timestamp"])
        _no_wheel_combo(self.sort_combo)
        sort_l.addWidget(self.sort_combo)
        sort_l.addStretch()
        layout.addLayout(sort_l)

        cm_l = QHBoxLayout()
        cm_l.addWidget(QLabel("HTML color mode:"))
        self.color_mode = QComboBox()
        self.color_mode.addItems(["Light Mode", "Dark Mode"])
        _no_wheel_combo(self.color_mode)
        if hasattr(parent, "dark_mode") and getattr(parent, "dark_mode", False):
            self.color_mode.setCurrentText("Dark Mode")
        cm_l.addWidget(self.color_mode)
        cm_l.addStretch()
        layout.addLayout(cm_l)

        exp_g = QGroupBox("Additional export data")
        exp_l = QVBoxLayout()
        self.cb_include_url_data = QCheckBox("Include URL breakdown (adds Url Data Json column)")
        self.cb_include_url_data.setChecked(False)
        exp_l.addWidget(self.cb_include_url_data)
        exp_g.setLayout(exp_l)
        layout.addWidget(exp_g)

        # =====================================================================

        scroll.setWidget(inner)
        main_l.addWidget(scroll, 1)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        main_l.addWidget(btns)

        self._apply_pre_select(pre_select)
        self._sync_all_ui()

        if hasattr(parent, "theme_manager") and hasattr(parent, "dark_mode") and getattr(parent, "dark_mode", False):
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass

    # -- Tree builders --------------------------------------------------------

    def _build_conv_tree(self):
        self._conv_tree.clear()
        dm_parent = QTreeWidgetItem(["Direct Messages"])
        group_parent = QTreeWidgetItem(["Group Conversations"])
        dm_count = 0
        group_count = 0
        for conv_id, is_group, label in self._conversation_info:
            display = f"{label}  ({conv_id})"
            item = QTreeWidgetItem([display])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Unchecked)
            item.setData(0, Qt.UserRole, conv_id)
            if is_group:
                group_parent.addChild(item)
                group_count += 1
            else:
                dm_parent.addChild(item)
                dm_count += 1
        if dm_count:
            self._conv_tree.addTopLevelItem(dm_parent)
            dm_parent.setExpanded(True)
        if group_count:
            self._conv_tree.addTopLevelItem(group_parent)
            group_parent.setExpanded(True)

    def _build_stem_tree(self):
        self._stem_tree.clear()
        cats: dict[str, QTreeWidgetItem] = {}
        for stem, cat in self._available_stems:
            if cat not in cats:
                cats[cat] = QTreeWidgetItem([cat])
                self._stem_tree.addTopLevelItem(cats[cat])
            item = QTreeWidgetItem([stem])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Unchecked)
            item.setData(0, Qt.UserRole, stem)
            cats[cat].addChild(item)
        for cat_item in cats.values():
            cat_item.setExpanded(True)

    # -- UI sync helpers ------------------------------------------------------

    def _apply_pre_select(self, pre_select: str):
        mapping = {
            "threads": self.cb_threads,
            "tweets": self.cb_tweets,
            "records": self.cb_records,
            "media": self.cb_media,
            "users": self.cb_users,
        }
        target = mapping.get(pre_select, self.cb_threads)
        target.setChecked(True)

    def _sync_all_ui(self):
        self._sync_threads_ui()
        self._sync_tweets_ui()
        self._sync_records_ui()
        self._sync_media_ui()
        self._sync_users_ui()

    def _sync_threads_ui(self):
        on = self.cb_threads.isChecked()
        for rb in self._threads_radios:
            rb.setEnabled(on)
        self._conv_tree.setEnabled(on)
        self._toggle_conv_tree()
        self._threads_fields_group.setVisible(on)

    def _sync_tweets_ui(self):
        on = self.cb_tweets.isChecked()
        for rb in self._tweets_radios:
            rb.setEnabled(on)
        self._tweets_fields_group.setVisible(on)

    def _sync_records_ui(self):
        on = self.cb_records.isChecked()
        for rb in self._records_radios:
            rb.setEnabled(on)
        self._stem_tree.setEnabled(on)
        self._toggle_stem_tree()
        self._records_fields_note.setVisible(on)

    def _sync_media_ui(self):
        on = self.cb_media.isChecked()
        for rb in self._media_radios:
            rb.setEnabled(on)
        self._media_note.setVisible(on)
        self._media_fields_group.setVisible(on)

    def _sync_users_ui(self):
        on = self.cb_users.isChecked()
        self._users_lbl.setEnabled(on)
        self._users_fields_group.setVisible(on)

    def _toggle_conv_tree(self):
        show = self.cb_threads.isChecked() and self.rb_threads_selected.isChecked()
        self._conv_tree.setVisible(show)

    def _toggle_stem_tree(self):
        show = self.cb_records.isChecked() and self.rb_records_selected.isChecked()
        self._stem_tree.setVisible(show)

    # -- Checked items helpers ------------------------------------------------

    def _checked_conv_ids(self) -> list[str]:
        result: list[str] = []
        root = self._conv_tree.invisibleRootItem()
        for gi in range(root.childCount()):
            group = root.child(gi)
            for ci in range(group.childCount()):
                item = group.child(ci)
                if item.checkState(0) == Qt.Checked:
                    cid = item.data(0, Qt.UserRole)
                    if cid:
                        result.append(str(cid))
        return result

    def _checked_stems(self) -> list[str]:
        result: list[str] = []
        root = self._stem_tree.invisibleRootItem()
        for gi in range(root.childCount()):
            group = root.child(gi)
            for ci in range(group.childCount()):
                item = group.child(ci)
                if item.checkState(0) == Qt.Checked:
                    stem = item.data(0, Qt.UserRole)
                    if stem:
                        result.append(str(stem))
        return result

    # -- Accept ---------------------------------------------------------------

    def _on_accept(self):
        if not any([
            self.cb_threads.isChecked(),
            self.cb_tweets.isChecked(),
            self.cb_records.isChecked(),
            self.cb_media.isChecked(),
            self.cb_users.isChecked(),
        ]):
            message_warning(self, "Export", "Select at least one category to export.")
            return
        if self.cb_threads.isChecked() and self.rb_threads_selected.isChecked():
            if not self._checked_conv_ids():
                message_warning(self, "Export", "Check at least one conversation to export.")
                return
        if self.cb_records.isChecked() and self.rb_records_selected.isChecked():
            if not self._checked_stems():
                message_warning(self, "Export", "Check at least one record type to export.")
                return
        self.accept()

    # -- Options output -------------------------------------------------------

    def get_options(self) -> dict:
        def _threads_scope() -> str:
            if self.rb_threads_all.isChecked():
                return "all"
            if self.rb_threads_selected.isChecked():
                return "selected"
            if self.rb_threads_filtered.isChecked():
                return "filtered"
            return "tagged"

        def _tweets_scope() -> str:
            if self.rb_tweets_all.isChecked():
                return "all"
            if self.rb_tweets_filtered.isChecked():
                return "visible"
            return "tagged"

        def _records_scope() -> str:
            if self.rb_records_all.isChecked():
                return "all"
            if self.rb_records_selected.isChecked():
                return "selected"
            return "tagged"

        def _media_scope() -> str:
            if self.rb_media_all.isChecked():
                return "all"
            return "tagged"

        return {
            "threads_enabled": self.cb_threads.isChecked(),
            "threads_scope": _threads_scope(),
            "threads_selected_convs": self._checked_conv_ids(),
            "threads_fields": [cb.text() for cb in self._threads_field_cbs if cb.isChecked()],
            "tweets_enabled": self.cb_tweets.isChecked(),
            "tweets_scope": _tweets_scope(),
            "tweets_fields": [cb.text() for cb in self._tweets_field_cbs if cb.isChecked()],
            "records_enabled": self.cb_records.isChecked(),
            "records_scope": _records_scope(),
            "records_selected_stems": self._checked_stems(),
            "media_enabled": self.cb_media.isChecked(),
            "media_scope": _media_scope(),
            "media_fields": [cb.text() for cb in self._media_field_cbs if cb.isChecked()],
            "users_enabled": self.cb_users.isChecked(),
            "users_fields": [cb.text() for cb in self._users_field_cbs if cb.isChecked()],
            "blur_csam": self.cb_blur_csam.isChecked(),
            "blur_child_notable": self.cb_blur_child.isChecked(),
            "blur_all": self.cb_blur_all.isChecked(),
            "blur_currently_blurred": self.cb_blur_ui.isChecked(),
            "format": self.fmt_combo.currentText(),
            "sort_by": self.sort_combo.currentText(),
            "export_color_mode": self.color_mode.currentText(),
            "include_url_data": self.cb_include_url_data.isChecked(),
        }


ExportDialog = ExportOptionsDialog
