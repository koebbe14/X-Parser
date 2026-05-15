from __future__ import annotations

import re

from PyQt5.QtCore import QUrl, Qt
from PyQt5.QtGui import QBrush, QColor, QDesktopServices, QFont, QGuiApplication
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAction,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..user_directory import (
    USER_MANUAL_HANDLE_STEM,
    append_manual_handle_evidence,
    preferred_handle_evidence_source,
    remove_all_manual_handle_evidence,
)
from .layout_tuning_constants import TABLE_PREFS_PROPERTY
from .models import SimpleTableModel
from .selection_chrome import SelectionChromeTableView, SoftRowSelectionDelegate

_NUMERIC_USER_ID_RE = re.compile(r"^\d+$")

# Users tab toolbar (formatchange#5.json)
_USERS_CHROME_PT = 12.0


def _users_chrome_controls_font(reference: QWidget) -> QFont:
    f = QFont(reference.font())
    f.setPointSizeF(_USERS_CHROME_PT)
    return f

_USERS_TABLE_OBJECT_NAME = "xparser_users_table"

_USERS_HEADER_TOOLTIPS = {
    "Source": "Production: preferred handle from export data. Manual: entered here after a web lookup.",
}


def _x_numeric_profile_url(user_id: str) -> str:
    return f"https://x.com/i/user/{user_id}"


class _UsersTableModel(SimpleTableModel):
    """Tooltips for Source column without affecting DisplayRole."""

    def data(self, index, role: int = Qt.DisplayRole):
        if index.isValid() and role == Qt.ToolTipRole:
            c = index.column()
            if 0 <= c < len(self._columns) and self._columns[c] == "Source":
                row = self._rows[index.row()]
                v = str(row.get("Source") or "")
                if v == "Manual":
                    return "Entered on Users tab; not from production export."
                if v == "Production":
                    return "Preferred handle comes from production export data."
        return super().data(index, role)


class UserDirectoryTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        _uch = _users_chrome_controls_font(self)
        heading = QLabel("User Directory (recognized IDs → best-effort handles)")
        heading.setObjectName("xparser_users_lbl_title")
        heading.setFont(_uch)
        layout.addWidget(heading)
        hint = QLabel(
            "Occurrences: number of production rows where this user ID appears. "
            "Use Look up on X to open the profile in your browser when the handle is unknown or you want to verify it on the live site. "
            "After checking X, use Add handle to record a username. Source shows whether the preferred handle came from the export or was entered manually."
        )
        hint.setWordWrap(True)
        hint.setObjectName("xparser_users_lbl_hint")
        hint.setFont(QFont(self.font()))
        layout.addWidget(hint)

        row_btns = QHBoxLayout()
        self.look_up_x_btn = QPushButton("Look up on X")
        self.look_up_x_btn.setObjectName("xparser_users_btn_lookup_x")
        self.look_up_x_btn.setFont(_uch)
        self.look_up_x_btn.setToolTip("Opens https://x.com/i/user/{numeric_id} in your default browser")
        self.look_up_x_btn.clicked.connect(self._open_x_lookup)
        row_btns.addWidget(self.look_up_x_btn)

        self.add_handle_btn = QPushButton("Add handle")
        self.add_handle_btn.setObjectName("xparser_users_btn_add_handle")
        self.add_handle_btn.setFont(_uch)
        self.add_handle_btn.setToolTip("Record a handle for the selected user")
        self.add_handle_btn.clicked.connect(self._add_manual_handle)
        row_btns.addWidget(self.add_handle_btn)

        row_btns.addStretch(1)
        layout.addLayout(row_btns)

        self.table = SelectionChromeTableView()
        self.table.setObjectName(_USERS_TABLE_OBJECT_NAME)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_context_menu)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setShowGrid(True)
        layout.addWidget(self.table, 1)

        self.model = _UsersTableModel(
            [],
            ["UserID", "Handle", "Source", "Occurrences"],
            get_row_brush=self._users_row_brush,
            header_tooltips=_USERS_HEADER_TOOLTIPS,
        )
        self.table.setModel(self.model)
        self.table.setProperty(TABLE_PREFS_PROPERTY, "users_directory_table")
        self.table.setItemDelegate(SoftRowSelectionDelegate(None, self.table))
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection_changed)

        self._directory: dict = {}
        self.keyword_specs: list[tuple[str, bool]] = []

        self.apply_users_table_chrome()
        self._refresh_lookup_actions()

    def _users_row_brush(self, row: int):
        from .keyword_match import text_matches_keyword_specs_ci

        obj = self.model.rowObject(row) or {}
        hay = " ".join(str(obj.get(c, "") or "") for c in ("UserID", "Handle", "Source", "Occurrences"))
        if self.keyword_specs and text_matches_keyword_specs_ci(hay, self.keyword_specs):
            return QBrush(QColor("#ffffe0" if row % 2 == 0 else "#9fe780"))
        return QBrush(QColor("#f3f6f4" if row % 2 == 0 else "#9fc5e8"))

    def apply_users_table_chrome(self) -> None:
        mw = self.window()
        tm = getattr(mw, "theme_manager", None)
        text_c = tm.get_color("text_table") if tm is not None else "#000000"
        border_c = tm.get_color("border") if tm is not None else "#d0d0d0"
        name = _USERS_TABLE_OBJECT_NAME
        self.table.setObjectName(name)
        # Do not style QTableView::item with borders — Qt's stylesheet item painting can drop
        # model BackgroundRole stripes and fight SoftRowSelectionDelegate (same pattern as
        # _tree_grid_selection_stylesheet in selection_chrome.py).
        self.table.setStyleSheet(
            f"""
            QTableView#{name} {{
                color: {text_c};
                gridline-color: {border_c};
            }}
            QTableView#{name}::item:selected,
            QTableView#{name}::item:selected:active,
            QTableView#{name}::item:selected:focus {{
                background: transparent;
                color: {text_c};
            }}
            """
        )
        self.table.viewport().update()

    @staticmethod
    def _x_profile_url_for_qurl(user_id: str) -> QUrl:
        return QUrl(_x_numeric_profile_url(user_id))

    def _current_row_uid(self) -> str | None:
        idx = self.table.currentIndex()
        if not idx.isValid() or idx.row() < 0:
            return None
        obj = self.model.rowObject(idx.row()) or {}
        uid = obj.get("_uid")
        return str(uid).strip() if uid else None

    def _current_numeric_user_id(self) -> str | None:
        uid = self._current_row_uid()
        if uid and _NUMERIC_USER_ID_RE.match(uid):
            return uid
        return None

    def _refresh_lookup_actions(self) -> None:
        row_uid = self._current_row_uid()
        numeric_ok = self._current_numeric_user_id() is not None
        has_entry = bool(row_uid) and row_uid in self._directory
        self.look_up_x_btn.setEnabled(numeric_ok)
        self.add_handle_btn.setEnabled(has_entry)

    def _reselect_uid(self, uid: str | None) -> None:
        if not uid:
            return
        for r in range(self.model.rowCount()):
            obj = self.model.rowObject(r) or {}
            if obj.get("_uid") == uid:
                self.table.selectRow(r)
                break

    def select_user_id(self, uid: str) -> None:
        """Select the Users table row for this numeric user id (if present)."""
        want = str(uid or "").strip()
        if not want:
            return
        for r in range(self.model.rowCount()):
            obj = self.model.rowObject(r) or {}
            if str(obj.get("_uid", "")) == want or str(obj.get("UserID", "")) == want:
                self.table.selectRow(r)
                self.table.scrollTo(self.model.index(r, 0))
                return

    def _source_display(self, entry) -> str:
        src = preferred_handle_evidence_source(entry)
        if src == "manual":
            return "Manual"
        if src == "production":
            return "Production"
        return "—"

    def _rebuild_user_table_rows(self, *, preserve_selection: bool) -> None:
        selected_uid = self._current_row_uid() if preserve_selection else None
        rows: list[dict] = []
        for uid, entry in sorted(self._directory.items(), key=lambda kv: (-getattr(kv[1], "occurrences", 0), kv[0])):
            rows.append(
                {
                    "UserID": uid,
                    "Handle": f"@{entry.preferred_handle}" if getattr(entry, "preferred_handle", None) else "",
                    "Source": self._source_display(entry),
                    "Occurrences": str(getattr(entry, "occurrences", 0)),
                    "_uid": uid,
                }
            )
        self.model.setRows(rows, ["UserID", "Handle", "Source", "Occurrences"])
        self.table.resizeColumnsToContents()
        if preserve_selection and selected_uid:
            self._reselect_uid(selected_uid)
        self._refresh_lookup_actions()

    def _on_table_selection_changed(self, *_args) -> None:
        self._refresh_lookup_actions()

    def setDirectory(self, directory: dict):  # noqa: N802
        self._directory = directory or {}
        self._rebuild_user_table_rows(preserve_selection=False)

    def _open_x_lookup(self) -> None:
        uid = self._current_numeric_user_id()
        if not uid:
            QMessageBox.information(self, "Look up on X", "Select a row with a numeric User ID.")
            return
        caution = QMessageBox.warning(
            self,
            "Look up on X — operational security",
            "If you continue, this app will open the profile link in your system default web browser. "
            "X will load in that browser using the X account that is already signed in there—there is "
            "no way for this tool to choose a different account.\n\n"
            "That session can associate the logged-in identity with the profile you are viewing.\n\n"
            "For law enforcement use, prefer a dedicated undercover or agency-appropriate X session "
            "(separate browser profile, container, or machine)—not a personal account—so routine "
            "lookups do not tie personal credentials to potential targets or subjects of investigation.\n\n"
            "Open the profile URL in the default browser now?",
            QMessageBox.Ok | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if caution != QMessageBox.Ok:
            return
        QDesktopServices.openUrl(self._x_profile_url_for_qurl(uid))

    def _copy_user_id(self) -> None:
        uid = self._current_numeric_user_id()
        if not uid:
            QMessageBox.information(self, "Copy User ID", "Select a row with a numeric User ID.")
            return
        QGuiApplication.clipboard().setText(uid)

    def _copy_lookup_url(self) -> None:
        uid = self._current_numeric_user_id()
        if not uid:
            QMessageBox.information(self, "Copy lookup URL", "Select a row with a numeric User ID.")
            return
        QGuiApplication.clipboard().setText(_x_numeric_profile_url(uid))

    def _add_manual_handle(self) -> None:
        uid = self._current_row_uid()
        if not uid or uid not in self._directory:
            QMessageBox.information(self, "Add handle", "Select a user row.")
            return
        text, ok = QInputDialog.getText(
            self,
            "Add handle",
            "Handle / username (without @):",
            QLineEdit.Normal,
            "",
        )
        if not ok:
            return
        entry = self._directory[uid]
        if not append_manual_handle_evidence(entry, text.strip()):
            QMessageBox.information(
                self,
                "Add handle",
                "That handle is already recorded for this user with the same source.",
            )
            return
        self._rebuild_user_table_rows(preserve_selection=True)

    def _edit_manual_handle_for_uid(self, uid: str) -> None:
        entry = self._directory.get(uid)
        if not entry or preferred_handle_evidence_source(entry) != "manual":
            return
        cur = (entry.preferred_handle or "").strip()
        text, ok = QInputDialog.getText(
            self,
            "Edit manually entered handle",
            "Handle / username (without @):",
            QLineEdit.Normal,
            cur,
        )
        if not ok:
            return
        h = text.strip().lstrip("@")
        if not h:
            QMessageBox.information(self, "Edit handle", "Handle cannot be empty.")
            return
        remove_all_manual_handle_evidence(entry)
        if not append_manual_handle_evidence(entry, h):
            QMessageBox.warning(self, "Edit handle", "Could not save the updated handle.")
            return
        self._rebuild_user_table_rows(preserve_selection=True)

    def _remove_manual_handle_for_uid(self, uid: str) -> None:
        entry = self._directory.get(uid)
        if not entry or preferred_handle_evidence_source(entry) != "manual":
            return
        r = QMessageBox.question(
            self,
            "Remove manually entered handle",
            "Remove the manually entered handle for this user? "
            "The listing will fall back to production evidence if any exists.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if r != QMessageBox.Yes:
            return
        if remove_all_manual_handle_evidence(entry) > 0:
            self._rebuild_user_table_rows(preserve_selection=True)

    def _table_context_menu(self, pos) -> None:
        uid = self._current_numeric_user_id()
        row_uid = self._current_row_uid()
        ok_num = uid is not None
        has_entry = bool(row_uid) and row_uid in self._directory

        idx = self.table.indexAt(pos)
        click_uid: str | None = None
        on_handle_col = False
        manual_handle_cell = False
        if idx.isValid() and 0 <= idx.column() < len(self.model._columns):
            key = self.model._columns[idx.column()]
            on_handle_col = key == "Handle"
            robj = self.model.rowObject(idx.row()) or {}
            cu = robj.get("_uid")
            if cu:
                click_uid = str(cu).strip()
                ent = self._directory.get(click_uid)
                if ent and on_handle_col and preferred_handle_evidence_source(ent) == "manual":
                    manual_handle_cell = True

        menu = QMenu(self)
        act_open = menu.addAction("Look up on X")
        act_open.setEnabled(ok_num)
        act_add = menu.addAction("Add handle")
        act_add.setEnabled(has_entry)
        act_edit_m: QAction | None = None
        act_del_m: QAction | None = None
        if manual_handle_cell and click_uid:
            menu.addSeparator()
            act_edit_m = menu.addAction("Edit manually entered handle…")
            act_del_m = menu.addAction("Remove manually entered handle")
        menu.addSeparator()
        act_copy_id = menu.addAction("Copy User ID")
        act_copy_id.setEnabled(ok_num)
        act_copy_url = menu.addAction("Copy lookup URL")
        act_copy_url.setEnabled(ok_num)
        chosen = menu.exec_(self.table.viewport().mapToGlobal(pos))
        if chosen == act_open:
            self._open_x_lookup()
        elif chosen == act_add:
            self._add_manual_handle()
        elif act_edit_m is not None and chosen == act_edit_m and click_uid:
            self._edit_manual_handle_for_uid(click_uid)
        elif act_del_m is not None and chosen == act_del_m and click_uid:
            self._remove_manual_handle_for_uid(click_uid)
        elif chosen == act_copy_id:
            self._copy_user_id()
        elif chosen == act_copy_url:
            self._copy_lookup_url()
