from __future__ import annotations

import json
import re
from collections.abc import Callable

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QShortcut,
    QVBoxLayout,
)

from .html_delegate import HtmlDelegate
from .media_delegate import MediaRenderState, MediaThumbnailDelegate
from .models import SimpleTableModel
from .qt_chrome import message_information, strip_window_context_help
from .selection_chrome import SelectionChromeTableView, SoftRowSelectionDelegate

_CONV_COL = "Conversation ID /Participants"


def html_escape(s: str) -> str:
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def highlight_plain(text: str, query: str, exact: bool) -> str:
    if not query:
        return html_escape(text)
    flags = re.IGNORECASE
    pat = re.escape(query)
    if exact:
        pat = rf"(?<!\w){pat}(?!\w)"
    out: list[str] = []
    last = 0
    for m in re.finditer(pat, text, flags):
        out.append(html_escape(text[last : m.start()]))
        out.append(f'<span style="background-color: yellow;">{html_escape(m.group(0))}</span>')
        last = m.end()
    out.append(html_escape(text[last:]))
    return "".join(out)


def highlight_terms_plain(text: str, terms: list[str], *, bg_color: str = "#ffeb3b") -> str:
    """Whole-word, case-insensitive highlight for multiple OR terms."""
    plain = str(text or "")
    if not plain:
        return ""
    parts = sorted({str(t).strip() for t in terms if str(t).strip()}, key=len, reverse=True)
    if not parts:
        return html_escape(plain)
    flags = re.IGNORECASE
    pat = "|".join(rf"\b{re.escape(t)}\b" for t in parts)
    try:
        rx = re.compile(pat, flags)
    except re.error:
        return html_escape(plain)
    out: list[str] = []
    last = 0
    for m in rx.finditer(plain):
        out.append(html_escape(plain[last : m.start()]))
        out.append(f'<span style="background-color: {bg_color};">{html_escape(m.group(0))}</span>')
        last = m.end()
    out.append(html_escape(plain[last:]))
    return "".join(out)


_UID_IN_PARENS = re.compile(r"\(([0-9]{5,20})\)")


def _rich_conversation_cell(text: str) -> str:
    """Style long numeric IDs like group/user identifiers (visual parity with link hints)."""
    if not text:
        return html_escape(text)
    s = html_escape(text)

    def repl(m: re.Match) -> str:
        uid = m.group(1)
        return f'(<a style="color:#1565c0;text-decoration:underline;" href="#uid:{uid}">{uid}</a>)'

    return _UID_IN_PARENS.sub(repl, s)


class MessageViewerDialog(QDialog):
    """Spreadsheet-style viewer: HTML cells, sender tint, search highlights, media thumbnails, navigation."""

    def __init__(
        self,
        *,
        title: str,
        columns: list[str],
        table_rows: list[dict],
        tag_colors: dict[str, str],
        highlight_query: str = "",
        exact_match: bool = False,
        on_row_activate: Callable[[dict], None] | None = None,
        parent=None,
        media_selection_bg_fn=None,
    ):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle(title)
        self.resize(1180, 720)
        self._columns = list(columns)
        self._source_rows: list[dict] = [dict(r) for r in table_rows]
        self._on_row_activate = on_row_activate
        q = (highlight_query or "").strip()
        ex = bool(exact_match)

        display_rows: list[dict] = []
        last_sender = None
        alt = False
        for raw in table_rows:
            row_d: dict = {}
            sender = str(raw.get("sender") or "")
            if sender != last_sender:
                alt = not alt if last_sender is not None else False
                last_sender = sender
            row_d["_alt_sender"] = alt
            row_d["_tags"] = raw.get("_tags") or set()
            sk = raw.get("_stable_key", "")
            for c in columns:
                val = str(raw.get(c, "") or "")
                if c == _CONV_COL:
                    row_d[c] = _rich_conversation_cell(val) if val else ""
                elif q:
                    row_d[c] = highlight_plain(val, q, ex)
                else:
                    if val and "<" in val and ">" in val:
                        row_d[c] = val
                    else:
                        row_d[c] = html_escape(val)
            row_d["_media_paths"] = raw.get("_media_paths", [])
            row_d["_raw"] = raw.get("_raw")
            row_d["_stable_key"] = sk
            display_rows.append(row_d)

        layout = QVBoxLayout(self)
        hint_txt = (
            "DoubleClick: open conversation in Threads. Ctrl+C: TSV copy."
            if on_row_activate
            else "Double-click a row for JSON summary. Ctrl+C: TSV copy."
        )
        hint = QHBoxLayout()
        hint.addWidget(QLabel(hint_txt))
        hint.addStretch()
        layout.addLayout(hint)

        self._table = SelectionChromeTableView()
        html_del = HtmlDelegate(self._table)

        self._model = SimpleTableModel(display_rows, columns)
        self._table.setModel(self._model)

        def row_brush(r: int) -> QBrush:
            obj = self._model.rowObject(r) or {}
            tags = obj.get("_tags") or set()
            if isinstance(tags, list):
                tags = set(tags)
            for t in ["CSAM", "Evidence", "Child Notable/Age Difficult", "Of Interest"]:
                if t in tags and t in tag_colors:
                    return QBrush(QColor(tag_colors[t]).lighter(130))
            for t in sorted(tags):
                if t in tag_colors:
                    return QBrush(QColor(tag_colors[t]).lighter(130))
            alt_f = bool(obj.get("_alt_sender"))
            if alt_f:
                return QBrush(QColor(211, 211, 211))
            return QBrush(QColor(173, 216, 230))

        self._model.setRowBrushProvider(row_brush)

        media_inner = None
        if "media" in columns:
            media_col = columns.index("media")
            media_inner = MediaThumbnailDelegate(
                self._table,
                get_row_object=lambda row: self._model.rowObject(row) or {},
                get_state=lambda: MediaRenderState(blur_all=False, blurred_paths=set()),
                get_media_column=lambda: media_col,
                selection_bg_fn=media_selection_bg_fn,
            )
        for c in range(self._model.columnCount()):
            if "media" in columns and c == columns.index("media"):
                self._table.setItemDelegateForColumn(
                    c, SoftRowSelectionDelegate(media_inner, self._table)
                )
            else:
                self._table.setItemDelegateForColumn(c, SoftRowSelectionDelegate(html_del, self._table))

        self._table.doubleClicked.connect(self._on_double_click)

        copy_sc = QShortcut(QKeySequence.Copy, self._table)
        copy_sc.setContext(Qt.WidgetWithChildrenShortcut)
        copy_sc.activated.connect(self._copy_tsv)

        copy_row = QHBoxLayout()
        copy_row.addStretch()
        cp = QPushButton("Copy selected rows (TSV)")
        cp.clicked.connect(self._copy_tsv)
        copy_row.addWidget(cp)
        layout.addLayout(copy_row)
        layout.addWidget(self._table, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

        if hasattr(parent, "theme_manager") and hasattr(parent, "dark_mode") and getattr(parent, "dark_mode", False):
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass

    def _on_double_click(self, index):
        if not index.isValid():
            return
        r = index.row()
        if self._on_row_activate and 0 <= r < len(self._source_rows):
            self._on_row_activate(dict(self._source_rows[r]))
        elif 0 <= r < len(self._source_rows):
            self.show_json_for_row(r)

    def _copy_tsv(self):
        sm = self._table.selectionModel()
        if not sm:
            return
        idxs = sm.selectedIndexes()
        if not idxs:
            return
        rows = sorted({ix.row() for ix in idxs})
        cols = list(self._model._columns)
        lines = ["\t".join(cols)]
        for r in rows:
            src = self._source_rows[r] if r < len(self._source_rows) else {}
            line = []
            for c in cols:
                line.append(str(src.get(c, "")).replace("\n", " "))
            lines.append("\t".join(line))
        QApplication.clipboard().setText("\n".join(lines))

    def show_json_for_row(self, r: int) -> None:
        if r < 0 or r >= len(self._source_rows):
            return
        payload = self._source_rows[r].get("_raw")
        if payload is None:
            payload = {k: v for k, v in self._source_rows[r].items() if not str(k).startswith("_")}
        try:
            txt = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
        except TypeError:
            txt = str(payload)
        message_information(self, "Row JSON", txt[:8000] + ("…" if len(txt) > 8000 else ""))
