from __future__ import annotations

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from .keyword_manager import decode_keyword_lists
from .keyword_match import text_matches_any_terms_ci, text_matches_whole_word_ci
from .message_viewer_dialog import MessageViewerDialog
from .qt_chrome import message_information, strip_window_context_help


class ThreadsSearchDialog(QDialog):
    """Search all DM rows across columns; optional keyword lists (OR)."""

    def __init__(self, *, settings, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self._settings = settings
        self.setWindowTitle("Threads search (all messages)")
        self.resize(720, 280)
        layout = QVBoxLayout(self)

        qg = QGroupBox("Query (matches any column text)")
        ql = QVBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("keyword, message id, handle snippet, source path… (whole-word match)")
        ql.addWidget(self.query)
        qg.setLayout(ql)
        layout.addWidget(qg)

        kg = QGroupBox("Optional keyword list (OR with query)")
        kl = QHBoxLayout()
        kl.addWidget(QLabel("List:"))
        self.kw_list = QComboBox()
        self.kw_list.addItem("None")
        lists = decode_keyword_lists(settings)
        for name in sorted(lists.keys()):
            self.kw_list.addItem(name)
        kl.addWidget(self.kw_list, 1)
        kg.setLayout(kl)
        layout.addWidget(kg)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

    def params(self) -> tuple[str, str | None]:
        lst = self.kw_list.currentText()
        return (
            self.query.text().strip(),
            None if lst == "None" else lst,
        )


def row_matches(
    row: dict,
    cols: list[str],
    *,
    query: str,
    list_terms: list[str],
) -> bool:
    hay_parts = [str(row.get(c, "") or "") for c in cols]
    hay = "\n".join(hay_parts)
    if list_terms and text_matches_any_terms_ci(hay, list_terms):
        return True
    if query and text_matches_whole_word_ci(hay, query):
        return True
    return False


def open_threads_search(parent, review_tab, settings, on_navigate=None) -> None:
    dlg = ThreadsSearchDialog(settings=settings, parent=parent)
    if dlg.exec_() != dlg.Accepted:
        return
    query, list_name = dlg.params()
    list_terms: list[str] = []
    if list_name:
        lst = decode_keyword_lists(settings).get(list_name, {})
        for w in lst.get("keywords", []):
            if w:
                list_terms.append(str(w))
    if not query and not list_terms:
        message_information(parent, "Search", "Enter a query and/or pick a keyword list.")
        return

    from .review_tab import CONVERSATION_COLUMN, DM_TIMELINE_COLUMNS

    cols = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
    flat = review_tab.collect_flat_dm_rows()
    hits = [r for r in flat if row_matches(r, cols, query=query, list_terms=list_terms)]
    if not hits:
        message_information(parent, "Search", "No messages matched.")
        return
    viewer = MessageViewerDialog(
        title=f"Threads search — {len(hits)} message(s)",
        columns=cols,
        table_rows=hits,
        tag_colors=review_tab.tag_colors,
        highlight_query=query,
        exact_match=True,
        on_row_activate=on_navigate,
        parent=parent,
        media_selection_bg_fn=review_tab._timeline_media_selection_fill,
    )
    viewer.exec_()
