from __future__ import annotations

import json

from PyQt5.QtCore import QDate, Qt, QItemSelectionModel
from PyQt5.QtGui import QColor, QBrush, QFont
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
    QMenu,
)

from ..media_index import MediaIndex
from ..tags import DEFAULT_TAGS
from .bordered_delegate import BorderedCellDelegate
from .models import STABLE_KEY_ROLE
from .models import SimpleTableModel
from .html_delegate import HtmlDelegate
from .layout_tuning_constants import TABLE_PREFS_PROPERTY
from .media_delegate import MediaRenderState, MediaThumbnailDelegate
from .filter_dialog import ReviewFilters
from .qt_chrome import strip_window_context_help
from .review_tab import _font_point_size_plus
from .selection_chrome import SelectionChromeTableView, SoftRowSelectionDelegate
from .tweet_timeline import (
    TWEET_COLUMN_HEADER_TOOLTIPS,
    TWEET_TIMELINE_COLUMNS,
    normalize_tweet_wrapper,
    row_calendar_datetime,
    row_sort_key,
)


# Top-of-tab labels / buttons (formatchange#3.json — match Threads chrome 12 pt)
_TWEETS_CHROME_PT = 12.0


def _tweets_chrome_row_font(reference: QWidget) -> QFont:
    f = QFont(reference.font())
    f.setPointSizeF(_TWEETS_CHROME_PT)
    return f


class TweetsTab(QWidget):
    """Flat timeline of all tweets from the production (enriched columns)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._datasets = {}
        self._media_index: MediaIndex | None = None
        self._tweet_items: list[dict] = []
        self.blur_all = False
        self.blurred_media_paths: set[str] = set()
        self.tag_colors = {t.name: t.color_hex for t in DEFAULT_TAGS}
        self.cell_borders: set[tuple[str, int]] = set()
        self.selection_borders: set[frozenset[tuple[str, int]]] = set()
        self.cell_border_color_hex = "#1565c0"
        self.tweet_notes: dict[str, str] = {}
        self._applying_prefs = False
        self._media_min_width = None
        self.show_tagged_only = False
        self.keywords: list[str] = []
        self.keyword_whole_word: bool = False
        self.keyword_specs: list[tuple[str, bool]] = []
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
        _row_font = _tweets_chrome_row_font(self)
        filter_row = QHBoxLayout()
        _af = QLabel("Active Filters:")
        _af.setObjectName("xparser_tweets_lbl_active_filters")
        _af.setFont(_row_font)
        filter_row.addWidget(_af)
        self.active_filters_label = QLabel("None")
        self.active_filters_label.setObjectName("xparser_tweets_lbl_filters_summary")
        self.active_filters_label.setFont(_row_font)
        filter_row.addWidget(self.active_filters_label, 1)
        self.clear_filters_btn = QPushButton("Clear All Filters")
        self.clear_filters_btn.setObjectName("xparser_tweets_btn_clear_filters")
        self.clear_filters_btn.setFont(_row_font)
        self.clear_filters_btn.clicked.connect(self.clear_filters)
        self.clear_filters_btn.setVisible(False)
        filter_row.addWidget(self.clear_filters_btn)
        layout.addLayout(filter_row)

        _tit = QLabel("Tweets")
        _tit.setObjectName("xparser_tweets_section_title")
        _tit.setFont(_row_font)
        layout.addWidget(_tit)
        self.table = SelectionChromeTableView()
        self.table.setObjectName("xparser_tweets_main_table")
        layout.addWidget(self.table, 1)

        self.model = SimpleTableModel(
            [],
            [],
            get_row_brush=self._row_brush,
            header_tooltips=TWEET_COLUMN_HEADER_TOOLTIPS,
        )
        self.table.setModel(self.model)
        self.table.setProperty(TABLE_PREFS_PROPERTY, "tweets_table")
        vh = self.table.verticalHeader()
        hh = self.table.horizontalHeader()
        hh.setMouseTracking(True)
        base_table_font = _font_point_size_plus(self.table.font(), 2)
        base_header_font = _font_point_size_plus(hh.font(), 2)
        base_header_font.setBold(True)
        self.table.setFont(QFont(base_table_font))
        hh.setFont(QFont(base_header_font))
        self.table.setMouseTracking(True)
        self.table.viewport().setMouseTracking(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(lambda pos: self._context_menu_at(self.table, self.model, pos))
        self.table.horizontalHeader().customContextMenuRequested.connect(
            lambda pos: self._column_menu_at(self.table, self.model, pos)
        )
        self.table.setSortingEnabled(True)

        self._media_delegate = None
        self._html_delegate = None
        self._bordered_delegate = None
        self._bordered_media_delegate = None
        self._apply_selection_delegates()
        try:
            vh.setDefaultSectionSize(max(34, int(self._media_delegate.TILE_H + self._media_delegate.CELL_PAD * 2)))
        except Exception:
            pass

        def _on_section_resized(logical_index: int, _old: int, new: int) -> None:
            # If user manually shrinks the media column, respect it on future loads.
            if self._applying_prefs:
                return
            st = getattr(self.window(), "settings", None)
            if st is None:
                return
            cols = list(self.model._columns)
            if not cols or logical_index < 0 or logical_index >= len(cols):
                return
            if cols[logical_index] != "media":
                return
            want = self._media_min_width
            if want is None:
                return
            try:
                if int(new) < int(want) - 8:
                    st.setValue("tweets_table/media_allow_narrow", True)
                else:
                    st.setValue("tweets_table/media_allow_narrow", False)
            except Exception:
                pass

        hh.sectionResized.connect(_on_section_resized)

    def _apply_selection_delegates(self) -> None:
        self._apply_selection_delegates_to_table(self.table, self.model)

    def _apply_selection_delegates_to_table(self, table: QTableView, model: SimpleTableModel) -> None:
        cols = list(model._columns)
        n = model.columnCount()
        media_col = cols.index("media") if cols and "media" in cols else -1
        html_del = HtmlDelegate(table)
        media_del = MediaThumbnailDelegate(
            table,
            get_row_object=lambda row, m=model: m.rowObject(row) or {},
            get_state=lambda: MediaRenderState(blur_all=self.blur_all, blurred_paths=self.blurred_media_paths),
            get_media_column=lambda m=model: m._columns.index("media")
            if m._columns and "media" in m._columns
            else -1,
        )
        try:
            md0 = self._media_delegate
            if md0 is not None and getattr(md0, "BASE_TILE_W", 0):
                media_del.set_zoom(float(md0.TILE_W) / float(md0.BASE_TILE_W))
        except Exception:
            pass
        bd_text = BorderedCellDelegate(self, html_del)
        bd_media = BorderedCellDelegate(self, media_del)
        if table is self.table:
            self._html_delegate = html_del
            self._media_delegate = media_del
            self._bordered_delegate = bd_text
            self._bordered_media_delegate = bd_media
        for c in range(n):
            inner = bd_media if c == media_col else bd_text
            table.setItemDelegateForColumn(c, SoftRowSelectionDelegate(inner, table))
        table.resizeRowsToContents()

    def sync_tweets_subtable_chrome(self, table: QTableView, *, selection_object_name: str) -> None:
        """Match main Tweets table fonts, headers, scrolling, and grid styling."""
        table.setFont(QFont(self.table.font()))
        mhh = self.table.horizontalHeader()
        thh = table.horizontalHeader()
        thh.setFont(QFont(mhh.font()))
        thh.setStretchLastSection(mhh.stretchLastSection())
        thh.setHighlightSections(mhh.highlightSections())
        thh.setMinimumSectionSize(mhh.minimumSectionSize())
        thh.setDefaultAlignment(mhh.defaultAlignment())
        thh.setMouseTracking(True)

        mvh = self.table.verticalHeader()
        tvh = table.verticalHeader()
        tvh.setDefaultSectionSize(mvh.defaultSectionSize())
        tvh.setMinimumSectionSize(mvh.minimumSectionSize())

        table.setWordWrap(True)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setSelectionBehavior(QAbstractItemView.SelectItems)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setMouseTracking(True)
        table.viewport().setMouseTracking(True)
        table.setShowGrid(True)

        table.setObjectName(selection_object_name)
        mw = self.window()
        tm = getattr(mw, "theme_manager", None)
        text_c = tm.get_color("text_table") if tm is not None else "#000000"
        border_c = tm.get_color("border") if tm is not None else "#d0d0d0"
        table.setStyleSheet(
            f"""
            QTableView#{selection_object_name} {{
                background-color: transparent;
                color: {text_c};
                gridline-color: {border_c};
            }}
            QTableView#{selection_object_name}::item {{
                border-bottom: 1px solid {border_c};
            }}
            QTableView#{selection_object_name}::item:selected,
            QTableView#{selection_object_name}::item:selected:active,
            QTableView#{selection_object_name}::item:selected:focus {{
                background: transparent;
                color: {text_c};
            }}
            """
        )
        table.viewport().update()

    def _sync_column_widths_from_main_tweets(self, target: QTableView, cols: list[str]) -> None:
        main_cols = list(self.model._columns)
        for i, name in enumerate(cols):
            if name in main_cols:
                j = main_cols.index(name)
                w = self.table.columnWidth(j)
                if w > 0:
                    target.setColumnWidth(i, w)

    @staticmethod
    def _tweet_note_key(obj: dict) -> str:
        return str(obj.get("_stable_key") or obj.get("tweet_id") or "").strip()

    def _open_tweet_note_dialog(self, tweet_id: str) -> None:
        if not tweet_id:
            return
        from .notes_dialogs import EditNoteDialog

        note = self.tweet_notes.get(tweet_id, "")
        dlg = EditNoteDialog(
            title=f"Tweet note: {tweet_id}",
            note=note,
            parent=self,
            delete_confirm_message="Remove this tweet note permanently?",
        )
        code = dlg.exec_()
        if code == EditNoteDialog.RESULT_DELETE:
            self.tweet_notes.pop(tweet_id, None)
        elif code == QDialog.Accepted:
            new_note = dlg.get_note()
            if new_note:
                self.tweet_notes[tweet_id] = new_note
            else:
                self.tweet_notes.pop(tweet_id, None)

    def setData(self, datasets: dict, media_index: MediaIndex | None = None):  # noqa: N802
        self._datasets = datasets
        self._media_index = media_index
        self._rebuild_tweets()
        self._refresh_table()

    def _rebuild_tweets(self):
        self._tweet_items.clear()
        ds_t = self._datasets.get("tweets")
        if not ds_t or getattr(ds_t, "empty", False):
            return
        data = getattr(ds_t, "data", None)
        items = data if isinstance(data, list) else [data]
        for obj in items:
            if not isinstance(obj, dict):
                continue
            self._tweet_items.append({"_stem": "tweets", **obj})

    def message_timestamp_bounds(self) -> tuple[QDate | None, QDate | None]:
        from datetime import date as date_cls

        lo: date_cls | None = None
        hi: date_cls | None = None
        for raw in self._tweet_items:
            r = normalize_tweet_wrapper(raw, self._media_index)
            if not r:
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

    def unique_sender_labels(self) -> list[str]:
        labels: set[str] = set()
        for raw in self._tweet_items:
            r = normalize_tweet_wrapper(raw, self._media_index)
            if not r:
                continue
            s = r.get("sender")
            if s:
                labels.add(str(s))
        return sorted(labels)

    def _refresh_table(self):
        rows = []
        for raw in self._tweet_items:
            r = normalize_tweet_wrapper(raw, self._media_index)
            if r:
                rows.append(r)
        rows.sort(key=row_sort_key)
        cols = list(TWEET_TIMELINE_COLUMNS)
        table_rows = []
        for r in rows:
            if self.filters.message_kind == "dm":
                continue
            if self.filters.sender_exact:
                if str(r.get("sender", "")) != self.filters.sender_exact:
                    continue
            if self.filters.from_date or self.filters.to_date:
                dt = row_calendar_datetime(r)
                if dt is None:
                    continue
                d = dt.date()
                if self.filters.from_date and d < self.filters.from_date.toPyDate():
                    continue
                if self.filters.to_date and d > self.filters.to_date.toPyDate():
                    continue
            if self.filters.media_mode == "with":
                paths = r.get("_media_paths") or []
                mc = str(r.get("media_count", "")).strip()
                if not paths and not str(r.get("media", "")).strip() and mc in ("", "0"):
                    continue
            elif self.filters.media_mode == "without":
                paths = r.get("_media_paths") or []
                mc = str(r.get("media_count", "")).strip()
                if paths or str(r.get("media", "")).strip() or (mc and mc != "0"):
                    continue
            if self.show_tagged_only or self.filters.tagged_only:
                tags = r.get("_tags") or set()
                if not tags:
                    continue
            if self.filters.sender_contains:
                if self.filters.sender_contains.lower() not in str(r.get("sender", "")).lower():
                    continue
            if self.filters.text_contains:
                hay = str(r.get("text", "") or r.get("full_text", ""))
                if self.filters.text_contains.lower() not in hay.lower():
                    continue
            rr = {c: str(r.get(c, "") or "") for c in cols}
            rr["_media_paths"] = r.get("_media_paths", [])
            rr["_raw"] = r.get("_raw")
            rr["_tags"] = r.get("_tags", set())
            rr["_stable_key"] = rr.get("tweet_id", "") or str(r.get("id", "") or "")
            table_rows.append(rr)
        self.model.setRows(table_rows, cols)
        self._apply_selection_delegates()
        self.table.resizeColumnsToContents()
        try:
            from .table_prefs import load_table_prefs_by_name

            st = getattr(self.window(), "settings", None)
            if st is not None:
                def _ensure_media_min_width_if_not_explicit() -> None:
                    if "media" not in cols:
                        return
                    # If user explicitly allowed narrowing, respect it.
                    try:
                        if bool(st.value("tweets_table/media_allow_narrow", False)):
                            return
                    except Exception:
                        pass
                    try:
                        mi = cols.index("media")
                        hh = self.table.horizontalHeader()
                        # 4 tiles + gaps + padding (uses current delegate constants)
                        want = (
                            4 * int(getattr(self._media_delegate, "TILE_W", 144))
                            + 3 * int(getattr(self._media_delegate, "CELL_GAP", 6))
                            + 2 * int(getattr(self._media_delegate, "CELL_PAD", 6))
                            + 16
                        )
                        self._media_min_width = int(want)
                        cur = hh.sectionSize(mi)
                        # If prefs explicitly saved media width smaller than desired, override it.
                        widths_by_name = st.value("tweets_table/widths_by_name", {}) or {}
                        saved = None
                        if isinstance(widths_by_name, dict) and "media" in widths_by_name:
                            try:
                                saved = int(widths_by_name.get("media"))  # type: ignore[arg-type]
                            except Exception:
                                saved = None
                        if (saved is not None and saved < want) or cur < want:
                            hh.resizeSection(mi, want)
                            try:
                                if isinstance(widths_by_name, dict):
                                    widths_by_name = dict(widths_by_name)
                                else:
                                    widths_by_name = {}
                                widths_by_name["media"] = int(want)
                                st.setValue("tweets_table/widths_by_name", widths_by_name)
                            except Exception:
                                pass
                    except Exception:
                        pass

                # First apply defaults, then prefs, then re-apply minimum if media wasn't explicitly sized.
                self._applying_prefs = True
                try:
                    _ensure_media_min_width_if_not_explicit()
                    load_table_prefs_by_name(st, "tweets_table", self.table)
                    _ensure_media_min_width_if_not_explicit()
                finally:
                    self._applying_prefs = False
                # Column width can change row size hint; recompute row heights after media sizing.
                try:
                    self.table.resizeRowsToContents()
                except Exception:
                    pass
        except Exception:
            pass
        self._update_filters_label()

    def navigate_to_tweet_id(self, tweet_id: str) -> None:
        tid = str(tweet_id or "").strip()
        if not tid:
            return
        for r in range(self.model.rowCount()):
            obj = self.model.rowObject(r) or {}
            sk = str(obj.get("_stable_key") or obj.get("tweet_id") or "").strip()
            if sk == tid:
                self.table.selectRow(r)
                self.table.scrollTo(self.model.index(r, 0))
                break

    def set_filters(self, f: ReviewFilters):
        self.filters = f
        self._refresh_table()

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
        idxs = sm.selectedIndexes()
        if not idxs:
            return
        for row in sorted({ix.row() for ix in idxs}):
            obj = self.model.rowObject(row) or {}
            tags = obj.get("_tags") or set()
            if isinstance(tags, list):
                tags = set(tags)
            if tag in tags:
                tags.discard(tag)
            else:
                tags.add(tag)
            obj["_tags"] = tags
            top_left = self.model.index(row, 0)
            bottom_right = self.model.index(row, self.model.columnCount() - 1)
            self.model.dataChanged.emit(top_left, bottom_right, [Qt.BackgroundRole])

    def _json_payload_for_row(self, obj: dict) -> object:
        raw = obj.get("_raw")
        if raw is not None:
            return raw
        return {k: v for k, v in obj.items() if not str(k).startswith("_")}

    def _show_full_json_dialog(self, payload: object) -> None:
        dlg = QDialog(self)
        strip_window_context_help(dlg)
        dlg.setWindowTitle("Full JSON — tweet")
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
        obj = self.model.rowObject(row) or {}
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
        obj0 = model.rowObject(rows[0]) or {}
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

        unique_ids: list[str] = []
        seen: set[str] = set()
        for r in rows:
            obj = model.rowObject(r) or {}
            tid = self._tweet_note_key(obj)
            if tid and tid not in seen:
                seen.add(tid)
                unique_ids.append(tid)
        if len(unique_ids) == 1:
            menu.addAction("Add Note").setData(("note", unique_ids[0]))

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
            t = str(data[1])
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
            op = str(data[1])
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
            return
        if kind == "border_rect":
            op = str(data[1])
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
            return
        if kind == "copy":
            if data[1] == "tsv":
                self._copy_selected_tsv_for(model, selected)
            elif data[1] == "cells":
                self._copy_selected_cells_for(model, selected)
            return
        if kind == "json":
            self._show_full_json_dialog(self._json_payload_for_row(obj0))
            return
        if kind == "url_data":
            raw = obj0.get("_raw")
            from .url_data_dialog import UrlDataDialog

            UrlDataDialog(title="URL Data", raw=raw, parent=self).exec_()
            return
        if kind == "note":
            tid = str(data[1]) if len(data) > 1 else ""
            self._open_tweet_note_dialog(tid)
            return

    @staticmethod
    def _strip_html(s: str) -> str:
        import re

        return re.sub(r"<[^>]+>", "", str(s))

    def _copy_selected_tsv_for(self, model: SimpleTableModel, selected: list) -> None:
        if not selected:
            return
        from PyQt5.QtWidgets import QApplication

        cols = list(model._columns)
        rows = sorted({i.row() for i in selected})
        lines = ["\t".join(cols)]
        for r in rows:
            obj = model.rowObject(r) or {}
            lines.append("\t".join(str(obj.get(c, "") or "") for c in cols))
        QApplication.clipboard().setText("\n".join(lines))

    def _copy_selected_cells_for(self, model: SimpleTableModel, selected: list) -> None:
        if not selected:
            return
        from PyQt5.QtWidgets import QApplication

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

    def _open_column_config_for(self, table: QTableView, model: SimpleTableModel) -> None:
        from .column_config_dialog import ColumnConfigDialog

        cols = list(model._columns)
        hidden = {cols[i] for i in range(len(cols)) if table.isColumnHidden(i)}
        dlg = ColumnConfigDialog(cols, cols, hidden, self)
        if dlg.exec_() != dlg.Accepted:
            return
        order, hidden_new = dlg.get_config()
        rows_list = [dict(model.rowObject(r) or {}) for r in range(model.rowCount())]
        model.setRows(rows_list, order)
        for i, name in enumerate(order):
            table.setColumnHidden(i, name in hidden_new)
        self._apply_selection_delegates_to_table(table, model)
        table.resizeColumnsToContents()
        table.resizeRowsToContents()
        save_hidden = getattr(table, "_xparser_save_hidden", None)
        if callable(save_hidden):
            save_hidden()

    def _open_column_config(self) -> None:
        self._open_column_config_for(self.table, self.model)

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
            self._open_column_config_for(table, model)
            return
        i = int(chosen.data())
        table.setColumnHidden(i, not table.isColumnHidden(i))
        save_hidden = getattr(table, "_xparser_save_hidden", None)
        if callable(save_hidden):
            save_hidden()
