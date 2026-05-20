from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from datetime import timezone
from pathlib import Path

from PyQt5.QtCore import QDate, Qt, QSize, QItemSelectionModel, QEvent, QTimer
from PyQt5.QtGui import QBrush, QColor, QFont, QIcon, QKeySequence, QPixmap
from PyQt5.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QAbstractItemView,
    QShortcut,
    QTableView,
    QVBoxLayout,
    QWidget,
    QMenu,
    QStyle,
    QStyleOptionViewItem,
)

from ..json_flatten import flatten_json
from ..media_index import MediaIndex
from ..tags import DEFAULT_TAGS
from .models import STABLE_KEY_ROLE, SimpleTableModel
from .media_delegate import VIDEO_EXT, MediaRenderState, MediaThumbnailDelegate
from .bordered_delegate import BorderedCellDelegate
from .column_config_dialog import ColumnConfigDialog
from .filter_dialog import ReviewFilters
from .html_delegate import HtmlDelegate
from .layout_tuning_constants import TABLE_PREFS_PROPERTY
from .qt_chrome import message_information, strip_window_context_help
from .selection_chrome import SelectionChromeTableView, SoftRowSelectionDelegate
from .tweet_timeline import parse_created_at, row_calendar_datetime, row_sort_key


def _font_point_size_plus(font: QFont, delta: float) -> QFont:
    """Copy of font with point size increased by delta (falls back like timeline zoom)."""
    out = QFont(font)
    psf = out.pointSizeF()
    if psf > 0:
        out.setPointSizeF(psf + delta)
    elif out.pointSize() > 0:
        out.setPointSize(out.pointSize() + int(round(delta)))
    else:
        out.setPointSizeF(9.0 + delta)
    return out


def _parse_dt(s: str) -> str:
    if not s:
        return ""
    return s


def _format_date_time_utc(r: dict) -> str:
    dt = row_calendar_datetime(r)
    if not dt:
        return str(r.get("createdAt", "") or "")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    utc = dt.astimezone(timezone.utc)
    return utc.strftime("%m-%d-%Y %H:%M:%S") + " UTC"


DM_TIMELINE_COLUMNS = [
    "Message ID",
    "Date / Time",
    "sender",
    "recipient",
    "text",
    "media",
    "Source",
]

REVIEW_TABLE_SETTINGS_KEY = "review_table"

ALL_CONVERSATIONS_ID = "__all__"

# Shown only in "All conversations" timeline (leading column).
CONVERSATION_COLUMN = "Conversation ID /Participants"

DM_COLUMN_HEADER_TOOLTIPS: dict[str, str] = {
    CONVERSATION_COLUMN: "IDs of Conversation Participants",
    "Message ID": "Unique identifier for the message",
    "Date / Time": "Message time formatted in UTC (MM-DD-YYYY HH:MM:SS) from createdAt / timestamp fields.",
    "sender": "Sending account",
    "recipient": "Receiving account or group",
    "text": "Message body text; may include shortened URLs from the archive.",
    "media": "Thumbnails or placeholders for media files",
    "Source": "Which production record the data came from (e.g. direct-messages.txt, deleted-direct-messages-group.txt).",
}

# README dataset stem -> MediaIndex kind (folder suffix before media files).
STEM_TO_MEDIA_KIND = {
    "direct-messages": "direct_messages_media",
    "direct-messages-group": "direct_messages_group_media",
    "deleted-direct-messages": "deleted_direct_messages_media",
    "deleted-direct-messages-group": "deleted_direct_messages_group_media",
}

_DM_MEDIA_KINDS = tuple(STEM_TO_MEDIA_KIND.values())

# Threads header row typography (exported defaults: formatchange#1.json)
_THREADS_CHROME_PT = 12.0

# Threads timeline table body/header base pt at zoom=1.0 (formatchange#2.json)
_THREAD_TIMELINE_TABLE_PT = 10.1


def _threads_header_row_font(reference: QWidget) -> QFont:
    f = QFont(reference.font())
    f.setPointSizeF(_THREADS_CHROME_PT)
    return f


_CONV_SELECTOR_CSS = """QComboBox {
  min-height: 44px;
  font-size: 13pt;
  padding: 4px 10px;
}
QComboBox QAbstractItemView { font-size: 13pt; }
QComboBox QAbstractItemView::item { min-height: 36px; padding: 6px; }
"""

_CONV_SELECTOR_CSS_GREEN = """QComboBox {
  min-height: 44px;
  font-size: 13pt;
  padding: 4px 10px;
  background-color: rgb(232, 245, 233);
}
QComboBox QAbstractItemView { font-size: 13pt; }
QComboBox QAbstractItemView::item { min-height: 36px; padding: 6px; }
"""


class ReviewTab(QWidget):
    """
    DM threads: direct-message conversations and enriched timeline (DM columns only).
    """

    def __init__(self, parent=None, *, table_settings=None):
        super().__init__(parent)
        self._table_settings = table_settings
        self._datasets = {}
        self._user_dir = {}
        self._production_root: Path | None = None
        self._media_index: MediaIndex | None = None
        self._conversations = defaultdict(list)  # conv_id -> list[dict]
        self.blur_all = False
        self.blurred_media_paths: set[str] = set()
        self.tag_colors = {t.name: t.color_hex for t in DEFAULT_TAGS}
        self.show_tagged_only = False
        self.keywords: list[str] = []
        self.keyword_whole_word: bool = False
        self.keyword_specs: list[tuple[str, bool]] = []
        self.reviewed_conversations: set[str] = set()
        self.conversation_notes: dict[str, str] = {}
        self._tag_map: dict[str, set[str]] = {}
        self.cell_borders: set[tuple[str, int]] = set()
        # Each region is the set of (stable_key, column) cells in a saved rectangle; renders on any view.
        self.selection_borders: set[frozenset[tuple[str, int]]] = set()
        self._legacy_selection_rects: list[tuple[int, int, int, int]] = []
        self.cell_border_color_hex = "#1565c0"
        self.filters = ReviewFilters(
            from_date=None,
            to_date=None,
            sender_contains=None,
            text_contains=None,
            tagged_only=False,
            sender_exact=None,
            message_kind=None,
            media_mode=None,
        )

        layout = QVBoxLayout(self)

        _threads_row_font = _threads_header_row_font(self)

        selector_row = QHBoxLayout()
        self._lbl_conv_selector = QLabel("Conversation Selector:")
        self._lbl_conv_selector.setObjectName("xparser_threads_lbl_conversation_selector")
        self._lbl_conv_selector.setFont(_threads_row_font)
        selector_row.addWidget(self._lbl_conv_selector)
        self.conv_selector = QComboBox()
        self.conv_selector.setObjectName("xparser_threads_conv_selector")
        self.conv_selector.setMinimumWidth(400)
        self.conv_selector.setIconSize(QSize(36, 36))
        self.conv_selector.setStyleSheet(_CONV_SELECTOR_CSS)
        self.conv_selector.currentIndexChanged.connect(self._on_conv_index_changed)
        selector_row.addWidget(self.conv_selector, 1)

        self.btn_reviewed = QPushButton("Mark as Reviewed")
        self.btn_reviewed.setObjectName("xparser_threads_btn_mark_reviewed")
        self.btn_reviewed.setToolTip("Mark or unmark the selected conversation as reviewed.")
        self.btn_reviewed.clicked.connect(self.toggle_reviewed_current)
        self.btn_reviewed.setMinimumHeight(44)
        self.btn_reviewed.setFont(_threads_row_font)
        selector_row.addWidget(self.btn_reviewed)

        layout.addLayout(selector_row)

        filter_row = QHBoxLayout()
        self._lbl_active_filters = QLabel("Active Filters:")
        self._lbl_active_filters.setObjectName("xparser_threads_lbl_active_filters")
        self._lbl_active_filters.setFont(_threads_row_font)
        filter_row.addWidget(self._lbl_active_filters)
        self.active_filters_label = QLabel("None")
        self.active_filters_label.setObjectName("xparser_threads_lbl_filters_summary")
        self.active_filters_label.setFont(_threads_row_font)
        filter_row.addWidget(self.active_filters_label, 1)
        self.clear_filters_btn = QPushButton("Clear All Filters")
        self.clear_filters_btn.setObjectName("xparser_threads_btn_clear_filters")
        self.clear_filters_btn.setFont(_threads_row_font)
        self.clear_filters_btn.clicked.connect(self.clear_filters)
        self.clear_filters_btn.setVisible(False)
        filter_row.addWidget(self.clear_filters_btn)
        layout.addLayout(filter_row)

        self.table = SelectionChromeTableView()
        self.table.setObjectName("xparser_threads_table")
        self.model = SimpleTableModel(
            [],
            list(DM_TIMELINE_COLUMNS),
            header_tooltips=DM_COLUMN_HEADER_TOOLTIPS,
        )
        self.model.setRowBrushProvider(self._row_brush)
        self.table.setModel(self.model)
        self.table.setProperty(TABLE_PREFS_PROPERTY, "review_table")
        layout.addWidget(self.table, 1)

        self.table.setWordWrap(True)
        self.table.setAlternatingRowColors(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setShowGrid(True)
        self.table.setTextElideMode(Qt.ElideRight)
        vh = self.table.verticalHeader()
        vh.setDefaultSectionSize(30)
        vh.setMinimumSectionSize(26)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setHighlightSections(False)
        hh.setMinimumSectionSize(60)
        hh.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hh.setMouseTracking(True)

        # Shift+wheel zoom on the timeline (font + thumbnails + column widths).
        self._base_table_font = QFont(self.table.font())
        self._base_table_font.setPointSizeF(_THREAD_TIMELINE_TABLE_PT)
        self._base_header_font = QFont(hh.font())
        self._base_header_font.setPointSizeF(_THREAD_TIMELINE_TABLE_PT)
        self._base_header_font.setBold(True)
        self.table.setFont(QFont(self._base_table_font))
        hh.setFont(QFont(self._base_header_font))
        self._zoom = 1.0
        self.table.viewport().installEventFilter(self)

        self._html_delegate = HtmlDelegate(self.table)
        self._media_delegate = MediaThumbnailDelegate(
            self.table,
            get_row_object=lambda row: self.model.rowObject(row) or {},
            get_state=lambda: MediaRenderState(
                blur_all=self.blur_all,
                blurred_paths=self.blurred_media_paths,
            ),
            get_media_column=lambda: self.model._columns.index("media")
            if self.model._columns and "media" in self.model._columns
            else -1,
            selection_bg_fn=self._timeline_media_selection_fill,
        )
        self._bordered_delegate = BorderedCellDelegate(self, self._html_delegate)
        self._bordered_media_delegate = BorderedCellDelegate(self, self._media_delegate)

        self.table.viewport().setMouseTracking(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.horizontalHeader().customContextMenuRequested.connect(self._column_menu)
        self.table.setSortingEnabled(True)

        QShortcut(QKeySequence.Copy, self.table, self._copy_selected_tsv, context=Qt.WidgetShortcut)

        QTimer.singleShot(0, self.apply_timeline_selection_style)

    def _timeline_selection_stylesheet(self, object_name: str) -> str:
        mw = self.window()
        tm = getattr(mw, "theme_manager", None)
        text_c = tm.get_color("text_table") if tm is not None else "#000000"
        border_c = tm.get_color("border") if tm is not None else "#d0d0d0"
        return f"""
            QTableView#{object_name} {{
                background-color: transparent;
                color: {text_c};
                gridline-color: {border_c};
            }}
            QTableView#{object_name}::item {{
                border-bottom: 1px solid {border_c};
            }}
            QTableView#{object_name}::item:selected,
            QTableView#{object_name}::item:selected:active,
            QTableView#{object_name}::item:selected:focus {{
                background: transparent;
                color: {text_c};
            }}
            """

    def apply_timeline_table_selection_style(self, table: QTableView, object_name: str) -> None:
        table.setObjectName(object_name)
        table.setStyleSheet(self._timeline_selection_stylesheet(object_name))
        table.viewport().update()

    def apply_timeline_selection_style(self) -> None:
        """Grid + text styling; cell/row selection fills are painted by SoftRowSelectionDelegate."""
        self.apply_timeline_table_selection_style(self.table, "xparser_threads_table")

    def sync_timeline_subtable_chrome(self, table: QTableView, *, selection_object_name: str) -> None:
        """Match Threads timeline font sizes, header metrics, row chrome, and selection styling."""
        table.setFont(QFont(self.table.font()))
        mhh = self.table.horizontalHeader()
        thh = table.horizontalHeader()
        thh.setFont(QFont(mhh.font()))
        thh.setStretchLastSection(mhh.stretchLastSection())
        thh.setHighlightSections(mhh.highlightSections())
        thh.setMinimumSectionSize(mhh.minimumSectionSize())
        thh.setDefaultAlignment(mhh.defaultAlignment())

        mvh = self.table.verticalHeader()
        tvh = table.verticalHeader()
        tvh.setDefaultSectionSize(mvh.defaultSectionSize())
        tvh.setMinimumSectionSize(mvh.minimumSectionSize())

        table.setSelectionBehavior(QAbstractItemView.SelectItems)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.apply_timeline_table_selection_style(table, selection_object_name)

    def message_timestamp_bounds(self) -> tuple[QDate | None, QDate | None]:
        """Earliest and latest message dates in loaded DM data, for filter defaults."""
        from datetime import date as date_cls

        lo: date_cls | None = None
        hi: date_cls | None = None
        for items in self._conversations.values():
            for raw in items:
                try:
                    r = self._normalize_row(raw)
                except Exception:
                    continue
                dt = row_calendar_datetime(r)
                if dt is None:
                    continue
                d = dt.date()
                if lo is None or d < lo:
                    lo = d
                if hi is None or d > hi:
                    hi = d
        if lo is None or hi is None:
            return None, None
        return QDate(lo.year, lo.month, lo.day), QDate(hi.year, hi.month, hi.day)

    def _timeline_media_selection_fill(self, opt: QStyleOptionViewItem):
        """Match QTableView# item:selected vs :selected:focus colors for media cells."""
        if not (opt.state & QStyle.State_Selected):
            return None
        mw = self.window()
        dark = bool(getattr(mw, "dark_mode", False))
        if opt.state & QStyle.State_HasFocus:
            return QColor("#3a3a3a" if dark else "#c5c5c5")
        return QColor("#555555" if dark else "#e0e0e0")

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Wheel and obj is self.table.viewport():
            try:
                if event.modifiers() & Qt.ShiftModifier:
                    delta = event.angleDelta().y()
                    if delta == 0:
                        delta = event.angleDelta().x()
                    if delta:
                        step = 0.1 if delta > 0 else -0.1
                        self._set_zoom(self._zoom + step)
                    return True
            except Exception:
                pass
        return super().eventFilter(obj, event)

    def _set_zoom(self, z: float) -> None:
        z = max(0.5, min(3.0, round(float(z), 2)))
        if abs(z - self._zoom) < 1e-3:
            return
        ratio = z / self._zoom if self._zoom else 1.0
        self._zoom = z

        font = self.table.font()
        base = self._base_table_font.pointSizeF() if self._base_table_font.pointSizeF() > 0 else 9.0
        font.setPointSizeF(max(6.0, base * z))
        self.table.setFont(font)

        hh = self.table.horizontalHeader()
        hfont = hh.font()
        hbase = self._base_header_font.pointSizeF() if self._base_header_font.pointSizeF() > 0 else 9.0
        hfont.setPointSizeF(max(6.0, hbase * z))
        hfont.setBold(True)
        hh.setFont(hfont)

        vh = self.table.verticalHeader()
        vh.setDefaultSectionSize(max(20, int(30 * z)))

        self._media_delegate.set_zoom(z)

        for c in range(self.model.columnCount()):
            w = self.table.columnWidth(c)
            if w > 0:
                self.table.setColumnWidth(c, max(40, int(w * ratio)))

        self.table.resizeRowsToContents()
        self.table.viewport().update()

    def _review_icon(self, reviewed: bool) -> QIcon:
        if not reviewed:
            pm = QPixmap(18, 18)
            pm.fill(Qt.transparent)
            return QIcon(pm)
        return self.style().standardIcon(QStyle.SP_DialogApplyButton)

    def setData(
        self,
        datasets: dict,
        user_directory: dict,
        media_index: MediaIndex | None = None,
        *,
        production_root: str | None = None,
    ):  # noqa: N802
        self._datasets = datasets
        self._user_dir = user_directory
        self._media_index = media_index
        self._production_root = Path(production_root).resolve() if production_root else None
        self._rebuild_conversations()

    def _account_owner(self) -> tuple[str, str]:
        """Return (account_id, username) for the production owner from the account dataset."""
        ds = (self._datasets or {}).get("account")
        data = getattr(ds, "data", None) if ds is not None else None
        if isinstance(data, dict):
            data = [data]
        if isinstance(data, list):
            for obj in data:
                if not isinstance(obj, dict):
                    continue
                acct = obj.get("account") or obj
                aid = str(acct.get("accountId", "") or "").strip()
                uname = str(acct.get("username", "") or "").strip()
                if aid:
                    return (aid, uname)
        return ("", "")

    def _uid_label(self, uid: str) -> str:
        e = self._user_dir.get(uid)
        if e and getattr(e, "preferred_handle", None):
            return f"@{e.preferred_handle} ({uid})"
        return uid

    def unique_sender_labels(self) -> list[str]:
        labels: set[str] = set()
        for items in self._conversations.values():
            for raw in items:
                if not isinstance(raw, dict):
                    continue
                r = self._normalize_row(raw)
                s = r.get("sender")
                if s:
                    labels.add(str(s))
        return sorted(labels)

    def _export_source_line(self, stem: str) -> str:
        """Text/JSON file the row's structured fields were parsed from."""
        ds = self._datasets.get(stem)
        if not ds:
            return f"Data: ({stem!r} - no dataset loaded)"
        rel = str(getattr(ds, "source_relpath", "") or "").strip()
        if rel and rel != "(not present in production)":
            return f"Data: {rel.replace(chr(92), '/')}"
        sp = str(getattr(ds, "source_path", "") or "").strip()
        if sp and sp != "(not present in production)":
            pp = Path(sp)
            return f"Data: {pp.name} / {pp.stem}"
        return f"Data: {stem}"

    def _path_display_for_source(self, path: str) -> str:
        pp = Path(path)
        root = self._production_root
        if root:
            try:
                rel = pp.resolve().relative_to(root.resolve())
                return rel.as_posix()
            except ValueError:
                pass
        return f"{pp.parent.name} / {pp.name}"

    def _collect_media_paths_for_message(self, stem: str, message_id: str) -> list[str]:
        if not message_id or not self._media_index:
            return []
        primary = STEM_TO_MEDIA_KIND.get(stem)
        seen: set[str] = set()
        out: list[str] = []
        if primary:
            for p in self._media_index.get(primary, message_id):
                if p not in seen:
                    seen.add(p)
                    out.append(p)
        if out:
            return out
        for kind in _DM_MEDIA_KINDS:
            for p in self._media_index.get(kind, message_id):
                if p not in seen:
                    seen.add(p)
                    out.append(p)
        return out

    def _compose_row_source(self, stem: str, media_paths: list[str]) -> str:
        lines: list[str] = [self._export_source_line(stem)]
        for p in media_paths:
            if not p:
                continue
            disp = self._path_display_for_source(p)
            lines.append(f"Media: {disp}")
            if Path(p).suffix.lower() in VIDEO_EXT:
                sidecar = p + "_thumb.jpg"
                if os.path.isfile(sidecar):
                    lines.append(f"Media (video thumbnail): {self._path_display_for_source(sidecar)}")
        return "\n".join(lines)

    def _rebuild_conversations(self):
        self._conversations.clear()

        for stem in (
            "direct-messages",
            "direct-messages-group",
            "deleted-direct-messages",
            "deleted-direct-messages-group",
        ):
            ds = self._datasets.get(stem)
            if not ds or getattr(ds, "empty", False):
                continue
            data = getattr(ds, "data", None)
            items = data if isinstance(data, list) else [data]
            for obj in items:
                if not isinstance(obj, dict):
                    continue
                if "dmConversation" in obj and isinstance(obj.get("dmConversation"), dict):
                    conv = obj["dmConversation"]
                    conv_id = str(conv.get("conversationId", "")).strip() or "(unknown)"
                    msgs = conv.get("messages") or []
                    if isinstance(msgs, list):
                        for m in msgs:
                            if not isinstance(m, dict):
                                continue
                            self._conversations[conv_id].append({**m, "_stem": stem})
                else:
                    self._conversations[f"{stem}"].append({**obj, "_stem": stem})

        preserve = self.conv_selector.currentData()
        self._fill_conv_selector(preferred_id=preserve)

    def _fill_conv_selector(self, preferred_id: str | None = None):
        self.conv_selector.blockSignals(True)
        self.conv_selector.clear()
        empty_ic = QPixmap(18, 18)
        empty_ic.fill(Qt.transparent)
        self.conv_selector.addItem(QIcon(empty_ic), "All conversations", ALL_CONVERSATIONS_ID)
        conv_labels = {cid: lbl for cid, _grp, lbl in self.conversation_info()}
        for conv_id in sorted(self._conversations.keys()):
            icon = self._review_icon(conv_id in self.reviewed_conversations)
            label = conv_labels.get(conv_id, conv_id)
            self.conv_selector.addItem(icon, label, userData=conv_id)
        self.conv_selector.blockSignals(False)

        idx = 0
        if preferred_id is not None and preferred_id != "":
            found = self.conv_selector.findData(preferred_id)
            if found >= 0:
                idx = found
        self.conv_selector.setCurrentIndex(idx if self.conv_selector.count() else -1)
        self._sync_combo_reviewed_style()
        if self.conv_selector.currentIndex() >= 0:
            cid = self.conv_selector.itemData(self.conv_selector.currentIndex())
            self._update_review_button_label(cid)
            self._load_timeline_for_conv(cid)
        else:
            self.model.setRows([], list(DM_TIMELINE_COLUMNS))
            self._update_review_button_label("")

    def _on_conv_index_changed(self, idx: int):
        if idx < 0:
            return
        conv_id = self.conv_selector.itemData(idx)
        if not conv_id:
            return
        self._update_review_button_label(conv_id)
        self._sync_combo_reviewed_style()
        self._load_timeline_for_conv(conv_id)

    def refresh_current_conversation(self) -> None:
        idx = self.conv_selector.currentIndex()
        if idx < 0:
            return
        conv_id = self.conv_selector.itemData(idx)
        if conv_id:
            self._load_timeline_for_conv(conv_id)

    def _update_review_button_label(self, conv_id: str) -> None:
        if not conv_id or conv_id == ALL_CONVERSATIONS_ID:
            self.btn_reviewed.setText("Mark as Reviewed")
            self.btn_reviewed.setEnabled(False)
            self.btn_reviewed.setToolTip("Select a single conversation to mark as reviewed.")
            return
        self.btn_reviewed.setEnabled(True)
        self.btn_reviewed.setToolTip("Mark or unmark the selected conversation as reviewed.")
        self.btn_reviewed.setText(
            "Unmark as Reviewed" if conv_id in self.reviewed_conversations else "Mark as Reviewed"
        )

    def _sync_combo_reviewed_style(self) -> None:
        idx = self.conv_selector.currentIndex()
        conv_id = self.conv_selector.itemData(idx) if idx >= 0 else None
        if not conv_id or conv_id == ALL_CONVERSATIONS_ID:
            self.conv_selector.setStyleSheet(_CONV_SELECTOR_CSS)
            return
        if conv_id in self.reviewed_conversations:
            self.conv_selector.setStyleSheet(_CONV_SELECTOR_CSS_GREEN)
        else:
            self.conv_selector.setStyleSheet(_CONV_SELECTOR_CSS)

    def _normalize_row(self, raw: dict) -> dict:
        stem = str(raw.get("_stem", "") or "")
        if "messageCreate" in raw and isinstance(raw["messageCreate"], dict):
            mc = raw["messageCreate"]
            sender = str(mc.get("senderId", ""))
            recip = str(mc.get("recipientId", ""))
            mid = str(mc.get("id", ""))
            media_files: list[str] = self._collect_media_paths_for_message(stem, mid)
            dm_text = str(mc.get("text", ""))
            dm_created_raw = str(mc.get("createdAt", ""))
            dm_dt = parse_created_at(dm_created_raw)
            dm_unix = str(int(dm_dt.timestamp())) if dm_dt else ""
            source_cell = self._compose_row_source(stem or "direct-messages", media_files)
            return {
                "kind": "dm",
                "id": mid,
                "created_at_unix": dm_unix,
                "createdAt": _parse_dt(dm_created_raw),
                "senderId": sender,
                "sender": self._uid_label(sender) if sender else "",
                "recipientId": recip,
                "recipient": self._uid_label(recip) if recip else "",
                "Source": source_cell,
                "text": dm_text,
                "media": " " if media_files else "",
                "media_count": str(len(media_files)) if media_files else "",
                "_media_paths": media_files,
                "_tags": set(),
                "_raw": mc,
            }
        flat = flatten_json(raw)
        tid = str(flat.get("id", flat.get("messageId", "")) or "")
        text = str(flat.get("text", flat.get("body", "")) or "")
        created_raw = str(flat.get("createdAt", flat.get("created_at", "")) or "")
        cr_dt = parse_created_at(created_raw)
        cr_unix = str(int(cr_dt.timestamp())) if cr_dt else ""
        media_files_f = self._collect_media_paths_for_message(stem, tid)
        source_cell_f = self._compose_row_source(stem or "direct-messages", media_files_f)
        return {
            "kind": "dm",
            "id": tid,
            "created_at_unix": cr_unix,
            "createdAt": _parse_dt(created_raw),
            "sender": str(flat.get("sender", flat.get("from", "")) or ""),
            "recipient": str(flat.get("recipient", flat.get("to", "")) or ""),
            "Source": source_cell_f,
            "text": text,
            "media": " " if media_files_f else "",
            "media_count": str(len(media_files_f)) if media_files_f else "",
            "_media_paths": media_files_f,
            "_tags": set(),
            "_raw": raw,
        }

    def _effective_tags(self, r: dict) -> set[str]:
        tags = set(r.get("_tags") or set())
        if isinstance(tags, list):
            tags = set(tags)
        cid = str(r.get("_conv_id", "") or "")
        mid = str(r.get("id", "") or "")
        sk = f"{cid}|{mid}"
        extra = self._tag_map.get(sk)
        if extra:
            tags |= set(extra)
        return tags

    def _passes_filters(self, r: dict) -> bool:
        if self.filters.message_kind == "tweet":
            return False
        if self.filters.sender_exact:
            if str(r.get("sender", "")) != self.filters.sender_exact:
                return False
        if self.filters.from_date or self.filters.to_date:
            dt = row_calendar_datetime(r)
            if dt is None:
                return False
            d = dt.date()
            if self.filters.from_date and d < self.filters.from_date.toPyDate():
                return False
            if self.filters.to_date and d > self.filters.to_date.toPyDate():
                return False
        if self.filters.media_mode == "with":
            paths = r.get("_media_paths") or []
            if not paths and not str(r.get("media", "")).strip():
                return False
        elif self.filters.media_mode == "without":
            paths = r.get("_media_paths") or []
            if paths or str(r.get("media", "")).strip():
                return False
        if self.show_tagged_only or self.filters.tagged_only:
            if not self._effective_tags(r):
                return False
        if self.filters.sender_contains:
            if self.filters.sender_contains.lower() not in str(r.get("sender", "")).lower():
                return False
        if self.filters.text_contains:
            hay = str(r.get("text", "") or r.get("full_text", ""))
            if self.filters.text_contains.lower() not in hay.lower():
                return False
        return True

    def _filter_rows(self, rows: list[dict]) -> list[dict]:
        return [r for r in rows if self._passes_filters(r)]

    def _rows_to_table_rows(self, rows: list[dict], cols: list[str]) -> list[dict]:
        table_rows: list[dict] = []
        for r in rows:
            rr: dict = {}
            for c in cols:
                if c == "Message ID":
                    rr[c] = str(r.get("id", "") or "")
                elif c == "Date / Time":
                    rr[c] = _format_date_time_utc(r)
                elif c == CONVERSATION_COLUMN:
                    rr[c] = str(r.get("_conv_id", "") or "")
                else:
                    rr[c] = str(r.get(c, "") or "")
            cid = str(r.get("_conv_id", "") or "")
            mid = str(r.get("id", "") or "")
            sk = f"{cid}|{mid}"
            tags = set(r.get("_tags") or set())
            if isinstance(tags, list):
                tags = set(tags)
            for t in self._tag_map.get(sk, set()):
                tags.add(t)
            rr["_media_paths"] = r.get("_media_paths", [])
            rr["_raw"] = r.get("_raw")
            rr["_tags"] = tags
            rr["_stable_key"] = sk
            rr["_conv_id"] = cid
            table_rows.append(rr)
        return table_rows

    def _filter_and_build_rows(self, rows: list[dict], cols: list[str]) -> list[dict]:
        return self._rows_to_table_rows(self._filter_rows(rows), cols)

    def _apply_timeline_delegates(self, cols: list[str]) -> None:
        for c in range(self.model.columnCount()):
            self.table.setItemDelegateForColumn(c, None)
        if not cols:
            return
        media_col = cols.index("media") if "media" in cols else -1
        for c in range(self.model.columnCount()):
            if c == media_col:
                self.table.setItemDelegateForColumn(
                    c, SoftRowSelectionDelegate(self._bordered_media_delegate, self.table)
                )
            else:
                self.table.setItemDelegateForColumn(
                    c, SoftRowSelectionDelegate(self._bordered_delegate, self.table)
                )

    def _load_timeline_for_conv(self, conv_id: str | None):
        if not conv_id:
            self.model.setRows([], list(DM_TIMELINE_COLUMNS))
            self._apply_timeline_delegates(list(DM_TIMELINE_COLUMNS))
            self._update_filters_label()
            self._flush_legacy_selection_borders()
            return

        if conv_id == ALL_CONVERSATIONS_ID:
            rows: list[dict] = []
            for cid in sorted(self._conversations.keys()):
                for raw in self._conversations.get(cid, []):
                    r = self._normalize_row(raw)
                    r["_conv_id"] = cid
                    rows.append(r)
            rows.sort(key=row_sort_key)
            cols = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
        else:
            rows = [self._normalize_row(r) for r in self._conversations.get(conv_id, [])]
            for r in rows:
                r["_conv_id"] = conv_id
            rows.sort(key=row_sort_key)
            cols = list(DM_TIMELINE_COLUMNS)

        table_rows = self._filter_and_build_rows(rows, cols)
        self.model.setRows(table_rows, cols)
        self._apply_timeline_delegates(cols)
        self._apply_threads_column_layout(cols)
        self.table.resizeRowsToContents()
        self._update_filters_label()
        self._flush_legacy_selection_borders()

    def _apply_threads_column_layout(self, cols: list[str]) -> None:
        """Apply min widths, then restore last-session order/widths when available."""
        from .table_prefs import has_named_table_prefs, load_table_prefs_by_name

        key = REVIEW_TABLE_SETTINGS_KEY
        st = self._table_settings
        if st is not None and has_named_table_prefs(st, key):
            self._tune_timeline_column_widths(cols)
            load_table_prefs_by_name(st, key, self.table)
            self._tune_timeline_column_widths(cols)
        else:
            self.table.resizeColumnsToContents()
            self._tune_timeline_column_widths(cols)

    def _tune_timeline_column_widths(self, cols: list[str]) -> None:
        self._apply_timeline_min_widths(self.table, cols)

    def _tune_timeline_column_widths_for(self, table: QTableView, cols: list[str]) -> None:
        self._apply_timeline_min_widths(table, cols)

    @staticmethod
    def _apply_timeline_min_widths(table: QTableView, cols: list[str]) -> None:
        """Default column widths (formatchange#2.json) with sensible floors."""
        h = table.horizontalHeader()
        _pair = lambda px: (px, px)
        defaults = {
            CONVERSATION_COLUMN: _pair(539),
            "Message ID": _pair(426),
            "Date / Time": _pair(470),
            "sender": _pair(470),
            "recipient": _pair(470),
            "text": (400, 500),
            "media": _pair(470),
            "Source": (200, 240),
        }
        for name, (mn, default) in defaults.items():
            if name in cols:
                idx = cols.index(name)
                cur = h.sectionSize(idx)
                if cur < mn:
                    h.resizeSection(idx, default)
                else:
                    h.resizeSection(idx, max(cur, mn))

    def _sync_column_widths_from_main_table(self, target: QTableView, cols: list[str]) -> None:
        """Match column widths to the Threads table by column name, then enforce mins."""
        main_cols = list(self.model._columns)
        for i, name in enumerate(cols):
            if name in main_cols:
                j = main_cols.index(name)
                w = self.table.columnWidth(j)
                if w > 0:
                    target.setColumnWidth(i, w)
        self._tune_timeline_column_widths_for(target, cols)

    def _apply_timeline_delegates_to_table(self, table: QTableView, model: SimpleTableModel, cols: list[str]) -> None:
        """Html + media + border delegates using this tab's blur state and tag/border styling."""
        html_del = HtmlDelegate(table)
        media_del = MediaThumbnailDelegate(
            table,
            get_row_object=lambda row, m=model: m.rowObject(row) or {},
            get_state=lambda: MediaRenderState(
                blur_all=self.blur_all,
                blurred_paths=self.blurred_media_paths,
            ),
            get_media_column=lambda m=model: m._columns.index("media")
            if m._columns and "media" in m._columns
            else -1,
            selection_bg_fn=self._timeline_media_selection_fill,
        )
        media_del.set_zoom(self._zoom)
        bd = BorderedCellDelegate(self, html_del)
        bdm = BorderedCellDelegate(self, media_del)
        for c in range(model.columnCount()):
            table.setItemDelegateForColumn(c, None)
        if not cols:
            return
        media_col = cols.index("media") if "media" in cols else -1
        for c in range(model.columnCount()):
            if c == media_col:
                table.setItemDelegateForColumn(c, SoftRowSelectionDelegate(bdm, table))
            else:
                table.setItemDelegateForColumn(c, SoftRowSelectionDelegate(bd, table))

    def _persist_tags_for_obj(self, obj: dict) -> None:
        sk = obj.get("_stable_key")
        if not sk:
            return
        tags = obj.get("_tags") or set()
        if isinstance(tags, list):
            tags = set(tags)
        if tags:
            self._tag_map[str(sk)] = set(tags)
        else:
            self._tag_map.pop(str(sk), None)

    def export_tag_map(self) -> dict[str, list[str]]:
        return {k: sorted(v) for k, v in self._tag_map.items() if v}

    def import_tag_map(self, data: dict | None) -> None:
        self._tag_map = {str(k): set(v or []) for k, v in (data or {}).items()}

    def export_border_state(self) -> tuple[list[list], list[list[list]]]:
        cells = [[sk, c] for sk, c in sorted(self.cell_borders)]
        regions: list[list[list]] = []
        for reg in sorted(
            self.selection_borders,
            key=lambda r: min(r) if len(r) else ("", -1),
        ):
            regions.append([list(p) for p in sorted(reg)])
        return cells, regions

    def _flush_legacy_selection_borders(self) -> None:
        """Convert pre-stable-key progress rows (min_r, max_r, min_c, max_c) using the current main model."""
        if not self._legacy_selection_rects:
            return
        if self.model.rowCount() == 0:
            return
        for min_r, max_r, min_c, max_c in self._legacy_selection_rects:
            acc: list[tuple[str, int]] = []
            for r in range(min_r, max_r + 1):
                if r < 0 or r >= self.model.rowCount():
                    continue
                sk = self.model.data(self.model.index(r, 0), STABLE_KEY_ROLE)
                if not sk:
                    continue
                sks = str(sk)
                for c in range(min_c, max_c + 1):
                    if 0 <= c < self.model.columnCount():
                        acc.append((sks, c))
            if acc:
                self.selection_borders.add(frozenset(acc))
        self._legacy_selection_rects.clear()

    def import_border_state(self, cells, regions) -> None:
        self.cell_borders = set()
        for x in cells or []:
            if len(x) >= 2:
                self.cell_borders.add((str(x[0]), int(x[1])))
        self.selection_borders = set()
        self._legacy_selection_rects = []
        for x in regions or []:
            if not x:
                continue
            if len(x) == 4 and all(isinstance(i, int) for i in x):
                self._legacy_selection_rects.append((int(x[0]), int(x[1]), int(x[2]), int(x[3])))
                continue
            pairs: list[tuple[str, int]] = []
            for pair in x:
                if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                    pairs.append((str(pair[0]), int(pair[1])))
            if pairs:
                self.selection_borders.add(frozenset(pairs))
        self._flush_legacy_selection_borders()

    def collect_flat_dm_rows(self) -> list[dict]:
        rows: list[dict] = []
        for cid in sorted(self._conversations.keys()):
            for raw in self._conversations.get(cid, []):
                r = self._normalize_row(raw)
                r["_conv_id"] = cid
                rows.append(r)
        rows.sort(key=row_sort_key)
        cols = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
        return self._rows_to_table_rows(rows, cols)

    def collect_flat_dm_rows_for_convs(self, conv_ids: list[str]) -> list[dict]:
        """Collect DM rows only for the given conversation IDs."""
        wanted = set(conv_ids)
        rows: list[dict] = []
        for cid in sorted(self._conversations.keys()):
            if cid not in wanted:
                continue
            for raw in self._conversations.get(cid, []):
                r = self._normalize_row(raw)
                r["_conv_id"] = cid
                rows.append(r)
        rows.sort(key=row_sort_key)
        cols = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
        return self._rows_to_table_rows(rows, cols)

    def collect_visible_dm_rows(self) -> list[dict]:
        """Return the currently visible (filtered) rows from the Threads table model."""
        return [dict(self.model.rowObject(i) or {}) for i in range(self.model.rowCount())]

    def conversation_info(self) -> list[tuple[str, bool, str]]:
        """Return (conv_id, is_group, display_label) for every loaded conversation.

        Used by the export dialog and the conversation selector combo box.
        ``is_group`` is True when any message in the conversation came from a
        group-DM stem (``direct-messages-group`` or ``deleted-direct-messages-group``).

        Labels use the format:
          1:1  -> "Direct message: @owner with @other" (or raw ID if handle unknown)
          group -> "Group message: @owner with @p1, @p2, ..."
        The owner is identified from the ``account`` dataset (accountId / username).
        """
        _GROUP_STEMS = {"direct-messages-group", "deleted-direct-messages-group"}
        owner_id, owner_uname = self._account_owner()

        def _handle_label(uid: str) -> str:
            e = self._user_dir.get(uid)
            if e and getattr(e, "preferred_handle", None):
                return f"@{e.preferred_handle}"
            return uid

        owner_label = f"@{owner_uname}" if owner_uname else (
            _handle_label(owner_id) if owner_id else ""
        )

        result: list[tuple[str, bool, str]] = []
        for cid in sorted(self._conversations.keys()):
            msgs = self._conversations.get(cid, [])
            is_group = any(str(m.get("_stem", "")) in _GROUP_STEMS for m in msgs)
            participant_ids: set[str] = set()
            for m in msgs:
                mc = m.get("messageCreate")
                if isinstance(mc, dict):
                    sid = str(mc.get("senderId", "") or "").strip()
                    rid = str(mc.get("recipientId", "") or "").strip()
                    if sid:
                        participant_ids.add(sid)
                    if rid:
                        participant_ids.add(rid)

            others: list[str] = []
            for uid in sorted(participant_ids):
                if uid == owner_id:
                    continue
                others.append(_handle_label(uid))
            if not others and participant_ids:
                others = [_handle_label(uid) for uid in sorted(participant_ids)]

            if is_group:
                others_str = ", ".join(others) if others else cid
                if owner_label:
                    display = f"Group message: {owner_label} with {others_str}"
                else:
                    display = f"Group message: {others_str}"
            else:
                other_str = others[0] if others else cid
                if owner_label:
                    display = f"Direct message: {owner_label} with {other_str}"
                else:
                    display = f"Direct message: {other_str}"

            result.append((cid, is_group, display))
        return result

    def navigate_to_dm_stable_key(self, stable_key: str) -> None:
        """Switch to the conversation for this DM row and select the message in the timeline table."""
        from PyQt5.QtWidgets import QApplication

        sk = str(stable_key or "").strip()
        if "|" not in sk:
            return
        cid, _mid = sk.split("|", 1)
        idx = self.conv_selector.findData(cid)
        if idx >= 0:
            self.conv_selector.setCurrentIndex(idx)
        QApplication.processEvents()
        for r in range(self.model.rowCount()):
            obj = self.model.rowObject(r) or {}
            if str(obj.get("_stable_key", "")) == sk:
                self.table.selectRow(r)
                self.table.scrollTo(self.model.index(r, 0))
                break

    def open_all_tagged_messages_viewer(self, parent=None, on_row_activate=None) -> None:
        flat = self.collect_flat_dm_rows()
        tagged = [r for r in flat if r.get("_tags")]
        if not tagged:
            message_information(parent or self, "Tagged messages", "No tagged messages.")
            return
        from .tagged_messages_dialog import TaggedMessagesViewerDialog

        TaggedMessagesViewerDialog(
            self, tagged, parent=parent or self, on_row_activate=on_row_activate
        ).exec_()

    def _refresh_reviewed_icons(self) -> None:
        for i in range(self.conv_selector.count()):
            cid = self.conv_selector.itemData(i)
            if cid and cid != ALL_CONVERSATIONS_ID:
                self.conv_selector.setItemIcon(i, self._review_icon(cid in self.reviewed_conversations))

    @staticmethod
    def _strip_html(s: str) -> str:
        return re.sub(r"<[^>]+>", "", str(s))

    def _copy_selected_tsv(self) -> None:
        self._copy_selected_tsv_for(self.table, self.model)

    def _copy_selected_tsv_for(self, table: QTableView, model: SimpleTableModel) -> None:
        sm = table.selectionModel()
        if sm is None:
            return
        ix = sm.selectedIndexes()
        if not ix:
            return
        cols = list(model._columns)
        rows = sorted({i.row() for i in ix})
        lines = ["\t".join(cols)]
        for r in rows:
            obj = model.rowObject(r) or {}
            lines.append("\t".join(str(obj.get(c, "") or "") for c in cols))
        QApplication.clipboard().setText("\n".join(lines))

    def _copy_selected_cells_for(
        self, table: QTableView, model: SimpleTableModel, selected: list
    ) -> None:
        if not selected:
            return
        cols = list(model._columns)
        by_row: dict[int, list[tuple[int, str]]] = {}
        for ix in selected:
            r, c = ix.row(), ix.column()
            if r < 0 or c < 0 or c >= len(cols):
                continue
            obj = model.rowObject(r) or {}
            cname = cols[c]
            raw = str(obj.get(cname, "") or "")
            by_row.setdefault(r, []).append((c, self._strip_html(raw)))
        lines: list[str] = []
        for r in sorted(by_row.keys()):
            cells = sorted(by_row[r], key=lambda t: t[0])
            lines.append("\t".join(t[1] for t in cells))
        QApplication.clipboard().setText("\n".join(lines))

    def _open_column_config(self) -> None:
        cols = list(self.model._columns)
        hidden = {cols[i] for i in range(len(cols)) if self.table.isColumnHidden(i)}
        dlg = ColumnConfigDialog(cols, cols, hidden, self)
        if dlg.exec_() != dlg.Accepted:
            return
        order, hidden_new = dlg.get_config()
        rows_list = [dict(self.model.rowObject(r) or {}) for r in range(self.model.rowCount())]
        self.model.setRows(rows_list, order)
        for i, name in enumerate(order):
            self.table.setColumnHidden(i, name in hidden_new)
        self._apply_timeline_delegates(order)
        self._tune_timeline_column_widths(order)
        self.table.resizeRowsToContents()
        save_hidden = getattr(self.table, "_xparser_save_hidden", None)
        if callable(save_hidden):
            save_hidden()

    def toggle_reviewed_current(self):
        idx = self.conv_selector.currentIndex()
        if idx < 0:
            return
        conv_id = self.conv_selector.itemData(idx)
        if not conv_id or conv_id == ALL_CONVERSATIONS_ID:
            return
        was_reviewed = conv_id in self.reviewed_conversations
        n = self.conv_selector.count()

        if was_reviewed:
            self.reviewed_conversations.discard(conv_id)
            self.conv_selector.setItemIcon(idx, self._review_icon(False))
            self._update_review_button_label(conv_id)
            self._sync_combo_reviewed_style()
            return

        self.reviewed_conversations.add(conv_id)
        self.conv_selector.setItemIcon(idx, self._review_icon(True))
        self._update_review_button_label(conv_id)
        self._sync_combo_reviewed_style()

        if n > 1 and idx + 1 < n:
            self.conv_selector.setCurrentIndex(idx + 1)

    def add_note_current(self):
        idx = self.conv_selector.currentIndex()
        if idx < 0:
            return
        conv_id = self.conv_selector.itemData(idx)
        if not conv_id or conv_id == ALL_CONVERSATIONS_ID:
            return
        self._open_note_dialog_for(conv_id)

    def _open_note_dialog_for(self, conv_id: str) -> None:
        if not conv_id or conv_id == ALL_CONVERSATIONS_ID:
            return
        from .notes_dialogs import EditNoteDialog

        note = self.conversation_notes.get(conv_id, "")
        dlg = EditNoteDialog(title=f"Note: {conv_id}", note=note, parent=self)
        code = dlg.exec_()
        if code == EditNoteDialog.RESULT_DELETE:
            self.conversation_notes.pop(conv_id, None)
        elif code == QDialog.Accepted:
            new_note = dlg.get_note()
            if new_note:
                self.conversation_notes[conv_id] = new_note
            else:
                self.conversation_notes.pop(conv_id, None)

    def set_filters(self, f: ReviewFilters):
        self.filters = f
        self.refresh_current_conversation()

    def clear_filters(self):
        self.set_filters(
            ReviewFilters(
                from_date=None,
                to_date=None,
                sender_contains=None,
                text_contains=None,
                tagged_only=False,
                sender_exact=None,
                message_kind=None,
                media_mode=None,
            )
        )

    def _update_filters_label(self):
        parts = []
        if self.filters.from_date:
            parts.append(f"From {self.filters.from_date.toString('MM-dd-yy')}")
        if self.filters.to_date:
            parts.append(f"To {self.filters.to_date.toString('MM-dd-yy')}")
        if self.filters.sender_contains:
            parts.append(f"Sender~{self.filters.sender_contains}")
        if self.filters.text_contains:
            parts.append(f"Text~{self.filters.text_contains}")
        if self.filters.tagged_only:
            parts.append("Tagged only")
        if self.filters.media_mode == "with":
            parts.append("With media")
        elif self.filters.media_mode == "without":
            parts.append("Without media")
        if self.filters.sender_exact:
            parts.append(f"Sender={self.filters.sender_exact}")
        if self.filters.message_kind:
            parts.append(f"Kind={self.filters.message_kind}")
        status = "; ".join(parts) if parts else "None"
        self.active_filters_label.setText(status)
        self.clear_filters_btn.setVisible(bool(parts))

    def toggle_tag_on_selected(self, tag: str) -> None:
        sm = self.table.selectionModel()
        if sm is None:
            return
        indexes = sm.selectedIndexes()
        if not indexes:
            return
        rows = sorted({idx.row() for idx in indexes})
        for r in rows:
            obj = self.model.rowObject(r) or {}
            tags = obj.get("_tags") or set()
            if isinstance(tags, list):
                tags = set(tags)
            if tag in tags:
                tags.discard(tag)
            else:
                tags.add(tag)
            obj["_tags"] = tags
            self._persist_tags_for_obj(obj)
            top_left = self.model.index(r, 0)
            bottom_right = self.model.index(r, self.model.columnCount() - 1)
            self.model.dataChanged.emit(top_left, bottom_right, [Qt.BackgroundRole])

    def _json_payload_for_row(self, obj: dict) -> object:
        raw = obj.get("_raw")
        if raw is not None:
            return raw
        return {k: v for k, v in obj.items() if not str(k).startswith("_")}

    def _show_full_json_dialog(self, payload: object) -> None:
        dlg = QDialog(self)
        strip_window_context_help(dlg)
        dlg.setWindowTitle("Full JSON — message")
        lay = QVBoxLayout(dlg)
        te = QPlainTextEdit()
        te.setReadOnly(True)
        try:
            te.setPlainText(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        except TypeError:
            te.setPlainText(str(payload))
        lay.addWidget(te)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.resize(760, 560)
        dlg.exec_()

    def _row_brush(self, row: int):
        return self._row_brush_for_model(self.model, row)

    def _row_brush_for_model(self, model: SimpleTableModel, row: int):
        obj = model.rowObject(row) or {}
        tags = obj.get("_tags") or set()
        if isinstance(tags, list):
            tags = set(tags)
        for t in ["CSAM", "Evidence", "Child Notable/Age Difficult", "Of Interest"]:
            if t in tags:
                return QBrush(QColor(self.tag_colors.get(t, "#ffffff")).lighter(130))
        for t in sorted(tags):
            if t in self.tag_colors:
                return QBrush(QColor(self.tag_colors[t]).lighter(130))

        text = str(obj.get("full_text") or obj.get("text") or "")
        if self._keyword_hit(text):
            return QBrush(QColor("#ffffe0") if (row % 2 == 0) else QColor("#9fe780"))
        return QBrush(QColor("#f3f6f4" if (row % 2 == 0) else "#9fc5e8"))

    def _keyword_hit(self, text: str) -> bool:
        from .keyword_match import text_matches_any_terms_ci, text_matches_keyword_specs_ci

        if not text:
            return False
        specs = getattr(self, "keyword_specs", None)
        if specs:
            return text_matches_keyword_specs_ci(text, specs)
        if not self.keywords:
            return False
        return text_matches_any_terms_ci(text, self.keywords)

    def _context_menu(self, pos):
        self._context_menu_at(self.table, self.model, pos)

    def _context_menu_at(self, table: QTableView, model: SimpleTableModel, pos):
        from .media_delegate import blur_media_path_for_table_context_menu, viewport_pos_for_table_context_menu

        vp_pos = viewport_pos_for_table_context_menu(table, pos)
        idx = table.indexAt(vp_pos)
        sm = table.selectionModel()
        if sm is not None and not sm.selectedIndexes():
            if idx.isValid():
                sm.select(idx, QItemSelectionModel.Select)
        if sm is None:
            return
        selected = sm.selectedIndexes()
        if not selected:
            return
        rows = sorted({i.row() for i in selected})
        first_row = rows[0]
        obj0 = model.rowObject(first_row) or {}
        tags0 = obj0.get("_tags") or set()
        if isinstance(tags0, list):
            tags0 = set(tags0)

        menu = QMenu(self)
        tag_menu = menu.addMenu("Tags")
        for t in sorted(self.tag_colors.keys()):
            act = tag_menu.addAction(("Remove " if t in tags0 else "Add ") + t)
            act.setData(("tag", t))

        border_menu = menu.addMenu("Borders")
        border_menu.addAction("Add cell border(s) for selection").setData(("border_cell", "add"))
        border_menu.addAction("Remove cell border(s) for selection").setData(("border_cell", "rm"))
        border_menu.addAction("Add rectangle border around selection").setData(("border_rect", "add"))
        border_menu.addAction("Clear all rectangle borders").setData(("border_rect", "clear"))
        menu.addSeparator()

        menu.addAction("Copy Selected Row(s)").setData(("copy", "tsv"))
        menu.addAction("Copy Selected Cell(s)").setData(("copy", "cells"))
        mp = blur_media_path_for_table_context_menu(table, model, pos)
        if mp:
            menu.addSeparator()
            is_b = mp in self.blurred_media_paths
            menu.addAction("Unblur this media" if is_b else "Blur this media").setData(("blur_media", mp))
        menu.addSeparator()
        menu.addAction("View full JSON data…").setData(("json", "view"))
        menu.addAction("View URL data…").setData(("url_data", "view"))
        menu.addSeparator()

        unique_convs: list[str] = []
        seen: set[str] = set()
        for r in rows:
            obj = model.rowObject(r) or {}
            cid = str(obj.get(CONVERSATION_COLUMN) or obj.get("_conv_id") or "")
            if cid and cid != ALL_CONVERSATIONS_ID and cid not in seen:
                seen.add(cid)
                unique_convs.append(cid)
        if len(unique_convs) == 1:
            cid_one = unique_convs[0]
            menu.addAction("Add Note").setData(("note", cid_one))
        menu.addAction("Mark as Reviewed").setData(("review",))

        chosen = menu.exec_(table.viewport().mapToGlobal(vp_pos))
        if not chosen:
            return
        data = chosen.data()
        if not isinstance(data, tuple) or not data:
            return
        kind = data[0]

        if kind == "blur_media":
            p = str(data[1])
            mw = self.window()
            if hasattr(mw, "toggle_blurred_media_path"):
                mw.toggle_blurred_media_path(p)
            table.viewport().update()
            return
        if kind == "tag":
            t = data[1]
            for r in rows:
                obj = model.rowObject(r) or {}
                tags = obj.get("_tags") or set()
                if isinstance(tags, list):
                    tags = set(tags)
                if t in tags:
                    tags.discard(t)
                else:
                    tags.add(t)
                obj["_tags"] = tags
                self._persist_tags_for_obj(obj)
                # Sync tags to media files referenced by this row.
                try:
                    mw = self.window()
                    mp = list(obj.get("_media_paths") or [])
                    if mp and hasattr(mw, "apply_media_tags_from_row"):
                        mw.apply_media_tags_from_row([str(p) for p in mp], set(tags))
                except Exception:
                    pass
                tl = model.index(r, 0)
                br = model.index(r, model.columnCount() - 1)
                model.dataChanged.emit(tl, br, [Qt.BackgroundRole])
            table.viewport().update()
            return
        if kind == "border_cell":
            op = data[1]
            if op == "add":
                for i in selected:
                    sk = model.data(i, STABLE_KEY_ROLE)
                    if sk:
                        self.cell_borders.add((str(sk), i.column()))
            else:
                for i in selected:
                    sk = model.data(i, STABLE_KEY_ROLE)
                    if sk:
                        self.cell_borders.discard((str(sk), i.column()))
            table.viewport().update()
            self.table.viewport().update()
            return
        if kind == "border_rect":
            op = data[1]
            if op == "clear":
                self.selection_borders.clear()
            elif op == "add":
                rs = [i.row() for i in selected]
                cs = [i.column() for i in selected]
                if rs and cs:
                    r0, r1 = min(rs), max(rs)
                    c0, c1 = min(cs), max(cs)
                    cells: list[tuple[str, int]] = []
                    for r in range(r0, r1 + 1):
                        if r < 0 or r >= model.rowCount():
                            continue
                        sk = model.data(model.index(r, 0), STABLE_KEY_ROLE)
                        if not sk:
                            continue
                        sks = str(sk)
                        for c in range(c0, c1 + 1):
                            if 0 <= c < model.columnCount():
                                cells.append((sks, c))
                    if cells:
                        self.selection_borders.add(frozenset(cells))
            table.viewport().update()
            self.table.viewport().update()
            return
        if kind == "copy":
            if data[1] == "tsv":
                self._copy_selected_tsv_for(table, model)
            elif data[1] == "cells":
                self._copy_selected_cells_for(table, model, selected)
            return
        if kind == "json":
            obj = model.rowObject(rows[0]) or {}
            self._show_full_json_dialog(self._json_payload_for_row(obj))
            return
        if kind == "url_data":
            obj = model.rowObject(rows[0]) or {}
            raw = obj.get("_raw")
            from .url_data_dialog import UrlDataDialog

            UrlDataDialog(title="URL Data", raw=raw, parent=self).exec_()
            return
        if kind == "note":
            cid = str(data[1]) if len(data) > 1 else ""
            self._open_note_dialog_for(cid)
            return
        if kind == "review":
            convs: set[str] = set()
            for r in rows:
                obj = model.rowObject(r) or {}
                cid = str(obj.get(CONVERSATION_COLUMN) or obj.get("_conv_id") or "")
                if cid and cid != ALL_CONVERSATIONS_ID:
                    convs.add(cid)
            for cid in convs:
                self.reviewed_conversations.add(cid)
            self._refresh_reviewed_icons()
            self._sync_combo_reviewed_style()
            idx = self.conv_selector.currentIndex()
            if idx >= 0:
                self._update_review_button_label(self.conv_selector.itemData(idx))

    def _column_menu(self, pos):
        self._column_menu_at(self.table, self.model, pos)

    def _column_menu_at(self, table: QTableView, model: SimpleTableModel, pos) -> None:
        header = table.horizontalHeader()
        menu = QMenu(self)
        act_cfg = menu.addAction("Configure columns…")
        menu.addSeparator()
        cols = list(model._columns)
        for i, name in enumerate(cols):
            act = menu.addAction(("☑ " if not table.isColumnHidden(i) else "☐ ") + name)
            act.setData(i)
        chosen = menu.exec_(header.mapToGlobal(pos))
        if not chosen:
            return
        if chosen == act_cfg:
            if table is self.table and model is self.model:
                self._open_column_config()
            else:
                hidden = {cols[i] for i in range(len(cols)) if table.isColumnHidden(i)}
                dlg = ColumnConfigDialog(cols, cols, hidden, self)
                if dlg.exec_() != dlg.Accepted:
                    return
                order, hidden_new = dlg.get_config()
                rows_list = [dict(model.rowObject(r) or {}) for r in range(model.rowCount())]
                model.setRows(rows_list, order)
                for i, name in enumerate(order):
                    table.setColumnHidden(i, name in hidden_new)
                self._apply_timeline_delegates_to_table(table, model, order)
                self._tune_timeline_column_widths_for(table, order)
                table.resizeRowsToContents()
            return
        d = chosen.data()
        if d is None:
            return
        i = int(d)
        table.setColumnHidden(i, not table.isColumnHidden(i))
        save_hidden = getattr(table, "_xparser_save_hidden", None)
        if callable(save_hidden):
            save_hidden()
