from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .bordered_delegate import BorderedCellDelegate
from .media_delegate import MediaRenderState, MediaThumbnailDelegate
from .models import SimpleTableModel
from .qt_chrome import message_information, strip_window_context_help
from .selection_chrome import SelectionChromeTableView, SoftRowSelectionDelegate
from .review_tab import CONVERSATION_COLUMN, DM_COLUMN_HEADER_TOOLTIPS, DM_TIMELINE_COLUMNS
from .tweet_timeline import TWEET_COLUMN_HEADER_TOOLTIPS, TWEET_TIMELINE_COLUMNS


class TaggedItemsDialog(QDialog):
    """
    Unified tagged viewer for Threads, Tweets, Records, and Media files.
    - Threads tab reuses the ReviewTab context menu/delegates where possible.
    - Tweets tab shows tagged tweet rows from TweetsTab model.
    - Records tab shows tagged records reconstructed from RecordsBrowser tag map.
    - Media tab lists media files with tags (Media tab and cross-tab sync).
    """

    def __init__(self, *, main_window, parent=None):
        super().__init__(parent or main_window)
        strip_window_context_help(self)
        self.setWindowTitle("Tagged Items")

        self._mw = main_window
        self._review = getattr(main_window, "review", None)
        self._tweets = getattr(main_window, "tweets", None)
        self._records = getattr(main_window, "records", None)
        self._media = getattr(main_window, "media", None)

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs, 1)

        self._add_threads_tab()
        self._add_tweets_tab()
        self._add_records_tab()
        self._add_media_tab()

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

        pw = parent.width() if parent is not None and hasattr(parent, "width") else 1400
        ph = parent.height() if parent is not None and hasattr(parent, "height") else 900
        self.resize(min(max(pw, 1200), 1800), min(max(int(ph * 0.9), 700), 1100))

    @staticmethod
    def _bold_table_header(table) -> None:
        hh = table.horizontalHeader()
        f = QFont(hh.font())
        f.setBold(True)
        hh.setFont(f)

    def _add_threads_tab(self) -> None:
        review = self._review
        if review is None:
            return
        flat = review.collect_flat_dm_rows()
        tagged = [r for r in flat if r.get("_tags")]
        if not tagged:
            cols = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
            w = SelectionChromeTableView()
            m = SimpleTableModel([], cols, header_tooltips=DM_COLUMN_HEADER_TOOLTIPS)
            m.setRowBrushProvider(lambda r: review._row_brush_for_model(m, r))
            w.setModel(m)
            w.setItemDelegate(SoftRowSelectionDelegate(None, w))
            w.setContextMenuPolicy(Qt.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda pos: review._context_menu_at(w, m, pos))
            try:
                review.sync_timeline_subtable_chrome(w, selection_object_name="xparser_tagged_threads_table")
                review._apply_timeline_delegates_to_table(w, m, cols)
            except Exception:
                pass
            w.setSortingEnabled(True)
            self._bold_table_header(w)
            self.tabs.addTab(w, "Threads (0)")
            return

        cols = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
        table = SelectionChromeTableView()
        model = SimpleTableModel(tagged, cols, header_tooltips=DM_COLUMN_HEADER_TOOLTIPS)
        model.setRowBrushProvider(lambda r: review._row_brush_for_model(model, r))
        table.setModel(model)
        table.setItemDelegate(SoftRowSelectionDelegate(None, table))
        table.setContextMenuPolicy(Qt.CustomContextMenu)
        table.customContextMenuRequested.connect(lambda pos: review._context_menu_at(table, model, pos))
        try:
            review.sync_timeline_subtable_chrome(table, selection_object_name="xparser_tagged_threads_table")
            review._apply_timeline_delegates_to_table(table, model, cols)
            review._sync_column_widths_from_main_table(table, cols)
            table.resizeRowsToContents()
        except Exception:
            pass
        table.setSortingEnabled(True)
        self._bold_table_header(table)
        self.tabs.addTab(table, f"Threads ({len(tagged)})")

    def _add_tweets_tab(self) -> None:
        tweets = self._tweets
        if tweets is None:
            return
        rows = [dict(tweets.model.rowObject(i) or {}) for i in range(tweets.model.rowCount())]
        tagged = [r for r in rows if r.get("_tags")]
        if not tagged:
            cols = list(TWEET_TIMELINE_COLUMNS)
            w = SelectionChromeTableView()
            m = SimpleTableModel([], cols, header_tooltips=TWEET_COLUMN_HEADER_TOOLTIPS)
            w.setModel(m)
            w.setItemDelegate(SoftRowSelectionDelegate(None, w))
            w.setContextMenuPolicy(Qt.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda pos: tweets._context_menu_at(w, m, pos))
            w.horizontalHeader().customContextMenuRequested.connect(
                lambda pos: tweets._column_menu_at(w, m, pos)
            )
            try:
                tweets.sync_tweets_subtable_chrome(w, selection_object_name="xparser_tagged_tweets_table")
                tweets._apply_selection_delegates_to_table(w, m)
            except Exception:
                pass
            w.setSortingEnabled(True)
            self._bold_table_header(w)
            self.tabs.addTab(w, "Tweets (0)")
            return

        cols = list(TWEET_TIMELINE_COLUMNS)
        table_rows = []
        for r in tagged:
            rr = {c: str(r.get(c, "") or "") for c in cols}
            rr["_media_paths"] = list(r.get("_media_paths") or [])
            rr["_raw"] = r.get("_raw")
            rr["_tags"] = r.get("_tags") or set()
            rr["_stable_key"] = str(r.get("_stable_key") or r.get("tweet_id") or "")
            table_rows.append(rr)

        table = SelectionChromeTableView()
        model = SimpleTableModel(
            table_rows,
            cols,
            get_row_brush=tweets._row_brush,
            header_tooltips=TWEET_COLUMN_HEADER_TOOLTIPS,
        )
        table.setModel(model)
        table.setContextMenuPolicy(Qt.CustomContextMenu)
        table.customContextMenuRequested.connect(lambda pos: tweets._context_menu_at(table, model, pos))
        table.horizontalHeader().customContextMenuRequested.connect(
            lambda pos: tweets._column_menu_at(table, model, pos)
        )
        try:
            tweets.sync_tweets_subtable_chrome(table, selection_object_name="xparser_tagged_tweets_table")
            tweets._apply_selection_delegates_to_table(table, model)
            tweets._sync_column_widths_from_main_tweets(table, cols)
            table.resizeRowsToContents()
        except Exception:
            pass
        table.setSortingEnabled(True)
        self._bold_table_header(table)
        self.tabs.addTab(table, f"Tweets ({len(tagged)})")

    def _configure_tagged_records_table(
        self, records, table: SelectionChromeTableView, model: SimpleTableModel
    ) -> None:
        table.setWordWrap(True)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        try:
            records.apply_column_delegates_to_table(table, model)
            table.resizeColumnsToContents()
        except Exception:
            pass
        table.setSortingEnabled(True)
        self._bold_table_header(table)

    def _add_records_tab(self) -> None:
        records = self._records
        if records is None:
            return

        tag_map = getattr(records, "_tag_map", {}) or {}
        if not isinstance(tag_map, dict) or not tag_map:
            w = SelectionChromeTableView()
            w.setItemDelegate(SoftRowSelectionDelegate(None, w))
            m = SimpleTableModel([], [])
            w.setModel(m)
            self.tabs.addTab(w, "Records (0)")
            return

        tagged_keys = {
            str(k) for k, tags in tag_map.items() if tags and str(k).startswith("records|")
        }
        if not tagged_keys:
            w = SelectionChromeTableView()
            w.setItemDelegate(SoftRowSelectionDelegate(None, w))
            m = SimpleTableModel([], [])
            w.setModel(m)
            self.tabs.addTab(w, "Records (0)")
            return

        try:
            by_stem = records.collect_tagged_records_by_stem(tagged_keys)
        except Exception:
            by_stem = {}

        if not by_stem:
            if tagged_keys:
                message_information(
                    self,
                    "Tagged Items",
                    "Could not rebuild tagged record rows for the Records tab.",
                )
            w = SelectionChromeTableView()
            w.setItemDelegate(SoftRowSelectionDelegate(None, w))
            m = SimpleTableModel([], [])
            w.setModel(m)
            self.tabs.addTab(w, "Records (0)")
            return

        total_rows = sum(len(bundle[0]) for bundle in by_stem.values())

        if len(by_stem) == 1:
            stem = next(iter(by_stem))
            out_rows, cols, tips = by_stem[stem]
            model = SimpleTableModel(
                out_rows,
                cols,
                get_row_brush=getattr(records, "_row_brush", None),
                header_tooltips=tips if tips else None,
            )
            table = SelectionChromeTableView()
            table.setModel(model)
            self._configure_tagged_records_table(records, table, model)
            self.tabs.addTab(table, f"Records ({len(out_rows)})")
            return

        # Left tree + right stacked tables (only inside Records tab — visible when that tab is selected).
        stems_sorted = sorted(by_stem.keys())
        stem_tree = QTreeWidget()
        stem_tree.setHeaderHidden(True)
        stem_tree.setRootIsDecorated(False)
        stem_tree.setAlternatingRowColors(True)
        stem_tree.setMinimumWidth(160)
        stem_tree.setMaximumWidth(360)
        stem_tree.setToolTip("Tagged record types — select a stem to show its table.")

        stack = QStackedWidget()
        for stem in stems_sorted:
            out_rows, cols, tips = by_stem[stem]
            model = SimpleTableModel(
                out_rows,
                cols,
                get_row_brush=getattr(records, "_row_brush", None),
                header_tooltips=tips if tips else None,
            )
            table = SelectionChromeTableView()
            table.setModel(model)
            self._configure_tagged_records_table(records, table, model)
            wrap = QWidget()
            vlay = QVBoxLayout(wrap)
            vlay.setContentsMargins(0, 0, 0, 0)
            vlay.addWidget(table, 1)
            stack.addWidget(wrap)

        for stem in stems_sorted:
            out_rows, _, _ = by_stem[stem]
            QTreeWidgetItem(stem_tree, [f"{stem} ({len(out_rows)})"])

        def _on_stem_tree_changed(current: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None) -> None:
            if current is None:
                return
            idx = stem_tree.indexOfTopLevelItem(current)
            if idx >= 0:
                stack.setCurrentIndex(idx)

        stem_tree.currentItemChanged.connect(_on_stem_tree_changed)
        first = stem_tree.topLevelItem(0)
        if first is not None:
            stem_tree.setCurrentItem(first)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(stem_tree)
        splitter.addWidget(stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 880])

        holder = QWidget()
        hlay = QVBoxLayout(holder)
        hlay.setContentsMargins(0, 0, 0, 0)
        hlay.addWidget(splitter, 1)
        self.tabs.addTab(holder, f"Records ({total_rows})")

    def _add_media_tab(self) -> None:
        import os

        media = self._media
        if media is None:
            return
        try:
            tag_map = media.export_media_tag_map() or {}
        except Exception:
            tag_map = {}
        if not isinstance(tag_map, dict) or not tag_map:
            w = SelectionChromeTableView()
            w.setItemDelegate(SoftRowSelectionDelegate(None, w))
            m = SimpleTableModel([], [])
            w.setModel(m)
            self.tabs.addTab(w, "Media (0)")
            return

        review = getattr(self._mw, "review", None)
        rows: list[dict] = []
        for path in sorted(tag_map.keys(), key=lambda p: (os.path.basename(str(p)).lower(), str(p).lower())):
            path_str = str(path)
            tags = tag_map.get(path) or []
            tag_list = list(tags) if isinstance(tags, (list, tuple, set)) else ([tags] if tags else [])
            tag_str = ", ".join(sorted(str(t) for t in tag_list))
            tag_set = {str(t) for t in tag_list if t}
            disp = path_str
            try:
                if hasattr(media, "_display_path_for_media"):
                    disp = media._display_path_for_media(path_str)
            except Exception:
                pass
            try:
                src_folder = Path(path_str).parent.name
            except Exception:
                src_folder = ""
            rows.append(
                {
                    "thumbnail": "",
                    "_media_paths": [path_str],
                    "_path_tags": {path_str: tag_set},
                    "Folder": src_folder,
                    "Filename": os.path.basename(path_str),
                    "Tags": tag_str,
                    "Location": disp,
                    "_media_path": path_str,
                }
            )

        cols = ["thumbnail", "Folder", "Filename", "Tags", "Location"]
        table = SelectionChromeTableView()
        model = SimpleTableModel(rows, cols)
        table.setModel(model)
        table.setWordWrap(True)

        thumb = MediaThumbnailDelegate(
            table,
            get_row_object=lambda r: model.rowObject(r) or {},
            get_state=lambda: MediaRenderState(
                blur_all=bool(getattr(review, "blur_all", False) if review is not None else False),
                blurred_paths=set(getattr(review, "blurred_media_paths", set()) or set())
                if review is not None
                else set(),
            ),
            get_media_column=lambda: 0,
            get_selected_path=lambda: None,
            get_tags_for_path=None,
            get_tag_colors=lambda: dict(getattr(review, "tag_colors", {}) or {}) if review is not None else {},
            enable_hover_preview=False,
        )
        thumb.set_zoom(1.35)
        bordered = BorderedCellDelegate(self, thumb)
        table.setItemDelegate(SoftRowSelectionDelegate(None, table))
        table.setItemDelegateForColumn(0, bordered)
        try:
            pad = int(getattr(thumb, "CELL_PAD", 6))
            table.setColumnWidth(0, int(thumb.TILE_W) + 2 * pad + 16)
        except Exception:
            pass
        try:
            table.resizeColumnToContents(1)
            table.resizeColumnToContents(2)
        except Exception:
            pass
        try:
            table.resizeRowsToContents()
        except Exception:
            pass
        table.setSortingEnabled(True)
        self._bold_table_header(table)

        self.tabs.addTab(table, f"Media ({len(rows)})")

