from __future__ import annotations

import json
from collections.abc import Sequence

from PyQt5.QtCore import Qt, QItemSelectionModel
from PyQt5.QtGui import QFont, QGuiApplication
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSplitter,
    QTableView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from ..readme_catalog import GLOSSARY_CATEGORY_ORDER, categorize_stem
from ..search_index import SearchDocument, SearchHit, search_documents
from .models import STABLE_KEY_ROLE
from .bordered_delegate import BorderedCellDelegate
from .message_viewer_dialog import highlight_terms_plain
from .media_delegate import MediaRenderState, MediaThumbnailDelegate
from .models import SimpleTableModel
from .qt_chrome import message_information, strip_window_context_help
from .review_tab import CONVERSATION_COLUMN, DM_COLUMN_HEADER_TOOLTIPS
from .selection_chrome import SelectionChromeTableView, SoftRowSelectionDelegate
from .tweet_timeline import TWEET_COLUMN_HEADER_TOOLTIPS


_GROUP_ORDER_KEYS = ["threads", "tweets", "records", "media", "users"]
_GROUP_LABEL = {
    "threads": "Threads",
    "tweets": "Tweets",
    "records": "Records",
    "media": "Media",
    "users": "Users",
}

# QTreeWidgetItem itemData roles (global search result tree)
_HIT_TREE_ROLE_HIT_IX = int(Qt.UserRole)
_HIT_TREE_ROLE_SECTION = _HIT_TREE_ROLE_HIT_IX + 1
_HIT_TREE_ROLE_GROUP_HIT_LIST = _HIT_TREE_ROLE_HIT_IX + 2

_GROUP_TREE_FLAT = frozenset({"threads", "tweets"})


def _canonical_group(view_kind: str) -> str:
    vk = (view_kind or "records").lower()
    if vk == "thread_message":
        return "threads"
    if vk in _GROUP_LABEL:
        return vk
    return "records"


class SearchDialog(QDialog):
    def __init__(
        self,
        *,
        docs: list[SearchDocument],
        on_navigate,
        term_specs: list[tuple[str, bool]] | None = None,
        main_window=None,
        parent=None,
    ):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Global search")
        self.setObjectName("xparser_dialog_global_search")
        self._adjust_initial_near_full_screen_geometry(parent)
        self._docs = docs
        self._on_navigate = on_navigate
        self._term_specs = term_specs or []
        self._hits: list[SearchHit] = []
        self._highlight_terms: list[str] = []
        self._main_window = main_window
        self._preview_kind: str | None = None
        self._preview_hit_ix: int | None = None

        layout = QVBoxLayout(self)

        query_group = QGroupBox("Text query")
        qrow = QHBoxLayout()
        qrow.addWidget(QLabel("Keyword(s):"))
        self.query = QLineEdit()
        self.query.setObjectName("xparser_search_query_edit")
        self.query.setPlaceholderText("Whole-word, case-insensitive; leave empty to use keyword lists only")
        qrow.addWidget(self.query, 1)
        self.btn_text = QPushButton("Search text")
        self.btn_text.clicked.connect(self._run_text_only)
        qrow.addWidget(self.btn_text)
        query_group.setLayout(qrow)
        layout.addWidget(query_group)

        lists_row = QHBoxLayout()
        self.btn_lists = QPushButton("Search using active keyword lists")
        self.btn_lists.setToolTip("Uses lists selected in Keywords for global search")
        lists_row.addWidget(self.btn_lists)
        lists_row.addWidget(
            QLabel("You can run text search, list search, or both; both combine as OR across all terms."),
            1,
        )
        layout.addLayout(lists_row)

        layout.addWidget(QLabel("Results by category"))

        splitter = QSplitter(Qt.Horizontal)

        self._hit_splitter = splitter
        self.result_tree = QTreeWidget()
        self.result_tree.setObjectName("xparser_search_result_tree")
        self.result_tree.setHeaderLabels(["#"])
        self.result_tree.setMinimumWidth(360)
        self.result_tree.setAlternatingRowColors(True)
        self.result_tree.setRootIsDecorated(True)
        self.result_tree.setUniformRowHeights(True)
        splitter.addWidget(self.result_tree)

        self.preview = SelectionChromeTableView()
        self.preview.setObjectName("xparser_search_preview_table")
        self.preview.horizontalHeader().setVisible(True)
        self.preview.verticalHeader().setVisible(True)
        self.preview_model = SimpleTableModel([], [])
        self.preview.setModel(self.preview_model)
        self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
        self.preview.setWordWrap(True)
        self.preview.setContextMenuPolicy(Qt.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(self._preview_context_menu)
        self.preview.horizontalHeader().setContextMenuPolicy(Qt.CustomContextMenu)
        self.preview.horizontalHeader().customContextMenuRequested.connect(self._preview_header_context_menu)

        splitter.addWidget(self.preview)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        self._apply_hit_splitter_proportions()
        layout.addWidget(splitter, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        layout.addWidget(buttons)

        self.result_tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        self.result_tree.doubleClicked.connect(self._on_tree_double_click)
        self.result_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.result_tree.customContextMenuRequested.connect(self._tree_ctx_menu)

        self.btn_lists.clicked.connect(self._run_lists_search)
        self.query.returnPressed.connect(self._on_query_return)
        buttons.rejected.connect(self.reject)

        self.setToolTip("Search across parsed datasets. Preview matches tab formatting; matched terms highlighted.")
        self._hit_splitter_sized = False

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._hit_splitter_sized and getattr(self, "_hit_splitter", None) is not None:
            self._apply_hit_splitter_proportions()
            self._hit_splitter_sized = True

    def _adjust_initial_near_full_screen_geometry(self, parent) -> None:
        scr = QGuiApplication.primaryScreen()
        if parent is not None:
            try:
                win = parent.window()
                wh = win.windowHandle() if win is not None else None
                if wh is not None and wh.screen() is not None:
                    scr = wh.screen()
            except Exception:
                pass
        if scr is None:
            self.resize(1920, 1080)
            return
        fg = scr.availableGeometry()
        # Almost maximized: ~1% inset (min 14px) so it stays just inside the work area.
        margin_w = max(14, fg.width() // 120)
        margin_h = max(14, fg.height() // 120)
        self.setGeometry(fg.adjusted(margin_w, margin_h, -margin_w, -margin_h))

    def _apply_hit_splitter_proportions(self) -> None:
        sp = getattr(self, "_hit_splitter", None)
        if sp is None:
            return
        w = max(900, self.width())
        # Skimp slightly on the hit list so the preview (esp. text) has more width.
        left = max(340, min(520, int(w * 0.21)))
        sp.setSizes([left, max(880, w - left - 40)])

    def _apply_readable_preview_column_widths(self, cols: list[str]) -> None:
        if not cols or self.preview.horizontalHeader().isHidden():
            return
        wide: dict[str, int] = {
            CONVERSATION_COLUMN: 520,
            "Message ID": 180,
            "Date / Time": 210,
            "sender": 180,
            "recipient": 180,
            "text": 840,
            "full_text": 900,
            "media_urls": 360,
            "media": 520,
            "Source": 260,
            "tweet_id": 140,
            "created_at": 220,
            "Record type": 200,
            "Context": 300,
            "Snippet": 720,
            "Handle": 220,
            "UserID": 160,
            "Occurrences": 120,
        }
        for ci, name in enumerate(cols):
            want = wide.get(str(name))
            if want is None:
                continue
            cur = self.preview.columnWidth(ci)
            if cur < want:
                self.preview.setColumnWidth(ci, want)

    def _on_query_return(self) -> None:
        q = self.query.text().strip()
        if q and self._term_specs:
            self._run_search(merge_list_terms=True, lists_only=False)
        elif q:
            self._run_text_only()
        elif self._term_specs:
            self._run_lists_search()
        else:
            message_information(self, "Search", "Enter a text query and/or configure keyword lists for global search.")

    def _run_text_only(self) -> None:
        q = self.query.text().strip()
        if not q:
            message_information(self, "Search", "Enter a text query.")
            return
        self._run_search(merge_list_terms=False, lists_only=False)

    def _run_lists_search(self) -> None:
        if not self._term_specs:
            message_information(
                self,
                "Search",
                "No active keyword lists for global search. Configure lists in Manage Keywords and enable them for global search.",
            )
            return
        self._run_search(merge_list_terms=True, lists_only=True)

    def _remember_highlight_terms(self, specs: Sequence[tuple[str, bool]]) -> None:
        self._highlight_terms = sorted({str(t[0]).strip() for t in specs if str(t[0]).strip()}, key=len, reverse=True)

    def _run_search(self, *, merge_list_terms: bool, lists_only: bool = False) -> None:
        q = self.query.text().strip()
        specs: list[tuple[str, bool]] = []
        if merge_list_terms and self._term_specs:
            specs.extend(self._term_specs)
        if not lists_only and q:
            specs.append((q, True))
        if not specs:
            message_information(self, "Search", "Enter a text query and/or run keyword list search.")
            return
        self._remember_highlight_terms(specs)
        self._hits = search_documents(
            self._docs,
            None,
            case_sensitive=False,
            whole_word=True,
            record_types=None,
            term_specs=specs,
        )[:5000]
        self._populate_hit_tree()

    @staticmethod
    def _hit_leaf_tooltip(hit: SearchHit) -> str:
        """Snippet / term for tooltip only; tree shows compact indexes."""
        lines: list[str] = []
        mt = str(hit.matched_term or "").strip()
        if mt:
            lines.append(f"Matched term: {mt}")
        snip = (hit.snippet or "").strip().replace("\n", " ")
        if snip:
            if len(snip) > 480:
                snip = snip[:480].rstrip() + "…"
            lines.append(snip)
        return "\n".join(lines)

    def _populate_hit_tree(self) -> None:
        self.result_tree.clear()
        if not self._hits:
            self.preview_model.setRows([], [])
            return
        buckets: dict[str, list[tuple[int, SearchHit]]] = {k: [] for k in _GROUP_ORDER_KEYS}
        for i, h in enumerate(self._hits):
            buckets[_canonical_group(h.view_kind)].append((i, h))

        for gkey in _GROUP_ORDER_KEYS:
            entries = buckets[gkey]
            label = f"{_GROUP_LABEL[gkey]} ({len(entries)})"
            parent = QTreeWidgetItem([label])
            parent.setData(0, _HIT_TREE_ROLE_SECTION, "section")
            parent.setExpanded(True)

            if gkey in _GROUP_TREE_FLAT:
                flat_ixs = [flat_i for flat_i, _h in entries]
                parent.setData(0, _HIT_TREE_ROLE_GROUP_HIT_LIST, flat_ixs)
                if flat_ixs:
                    parent.setToolTip(
                        0,
                        f"Shows all {len(flat_ixs)} {_GROUP_LABEL[gkey]} matches together in the preview table.",
                    )
            elif gkey == "records":
                self._add_records_hits_to_tree(parent, entries)
            else:
                for j, (flat_i, h) in enumerate(entries):
                    ch = QTreeWidgetItem([str(j + 1)])
                    ch.setData(0, _HIT_TREE_ROLE_HIT_IX, flat_i)
                    ch.setToolTip(0, self._hit_leaf_tooltip(h))
                    parent.addChild(ch)
            self.result_tree.addTopLevelItem(parent)

        try:
            chosen: QTreeWidgetItem | None = None
            callback = None
            for gi, gkey in enumerate(_GROUP_ORDER_KEYS):
                p = self.result_tree.topLevelItem(gi)
                if gkey in _GROUP_TREE_FLAT:
                    flat_ixs = p.data(0, _HIT_TREE_ROLE_GROUP_HIT_LIST)
                    if isinstance(flat_ixs, list) and len(flat_ixs) > 0:
                        chosen = p
                        ixs_copy = list(flat_ixs)

                        def _go(xs: list[int] = ixs_copy) -> None:
                            self._update_preview_for_hit_group(xs)

                        callback = _go
                        break
                elif p.childCount() > 0:
                    chosen = self._first_hit_leaf(p)
                    if chosen is None:
                        continue
                    raw_g = chosen.data(0, _HIT_TREE_ROLE_GROUP_HIT_LIST)
                    if isinstance(raw_g, list) and raw_g:
                        ixs_copy = list(raw_g)

                        def _grp(xs: list[int] = ixs_copy) -> None:
                            self._update_preview_for_hit_group(xs)

                        callback = _grp
                    else:
                        ix0 = self._hit_index_from_item(chosen)
                        if ix0 is None:
                            continue

                        def _one(ix: int = ix0) -> None:
                            self._update_preview_for_hit(ix)

                        callback = _one
                    break
            if chosen is not None and callback is not None:
                self.result_tree.setCurrentItem(chosen)
                callback()
        except Exception:
            pass

    def _add_records_hits_to_tree(
        self, parent: QTreeWidgetItem, entries: list[tuple[int, SearchHit]]
    ) -> None:
        """Group Records hits by readme category and stem (same layout as Records tab tree)."""
        by_cat_stem: dict[str, dict[str, list[tuple[int, SearchHit]]]] = {}
        for flat_i, h in entries:
            stem = str(h.record_type or "").strip() or "unknown"
            cat = categorize_stem(stem)
            by_cat_stem.setdefault(cat, {}).setdefault(stem, []).append((flat_i, h))

        cat_keys = [c for c in GLOSSARY_CATEGORY_ORDER if c in by_cat_stem]
        for c in sorted(by_cat_stem.keys()):
            if c not in cat_keys:
                cat_keys.append(c)

        for cat in cat_keys:
            stems = by_cat_stem.get(cat)
            if not stems:
                continue
            cat_flat = [fi for stem_list in stems.values() for fi, _h in stem_list]
            cat_item = QTreeWidgetItem([f"{cat} ({len(cat_flat)})"])
            cat_item.setData(0, _HIT_TREE_ROLE_SECTION, "category")
            cat_item.setData(0, _HIT_TREE_ROLE_GROUP_HIT_LIST, cat_flat)
            cat_item.setExpanded(True)

            for stem in sorted(stems.keys()):
                stem_entries = stems[stem]
                stem_flat = [fi for fi, _h in stem_entries]
                stem_item = QTreeWidgetItem([f"{stem} ({len(stem_entries)})"])
                stem_item.setData(0, _HIT_TREE_ROLE_SECTION, "stem")
                stem_item.setData(0, _HIT_TREE_ROLE_GROUP_HIT_LIST, stem_flat)
                stem_item.setExpanded(len(stem_entries) <= 25)
                cat_item.addChild(stem_item)

                for j, (flat_i, h) in enumerate(stem_entries):
                    ch = QTreeWidgetItem([str(j + 1)])
                    ch.setData(0, _HIT_TREE_ROLE_HIT_IX, flat_i)
                    ch.setToolTip(0, self._hit_leaf_tooltip(h))
                    stem_item.addChild(ch)

            parent.addChild(cat_item)

    def _set_preview_kind(self, kind: str | None, *, hit_ix: int | None = None) -> None:
        self._preview_kind = kind
        self._preview_hit_ix = hit_ix
        self.preview.setSortingEnabled(kind in _GROUP_TREE_FLAT)

    def _preview_context_menu(self, pos) -> None:
        mw = self._main_window
        if mw is None:
            return
        kind = self._preview_kind
        table = self.preview
        model = self.preview_model
        if kind == "threads":
            mw.review._context_menu_at(table, model, pos)
        elif kind == "tweets":
            mw.tweets._context_menu_at(table, model, pos)
        elif kind == "records":
            self._records_preview_context_menu(table, model, pos)
        elif kind == "media":
            self._media_preview_context_menu(table, model, pos)
        elif kind == "users":
            self._users_preview_context_menu(table, model, pos)

    def _preview_header_context_menu(self, pos) -> None:
        mw = self._main_window
        if mw is None:
            return
        kind = self._preview_kind
        if kind == "threads":
            mw.review._column_menu_at(self.preview, self.preview_model, pos)
        elif kind == "tweets":
            mw.tweets._column_menu_at(self.preview, self.preview_model, pos)

    def _records_preview_context_menu(self, table: QTableView, model, pos) -> None:
        from PyQt5.QtWidgets import QApplication

        from .media_delegate import viewport_pos_for_table_context_menu

        mw = self._main_window
        if mw is None:
            return
        vp_pos = viewport_pos_for_table_context_menu(table, pos)
        sm = table.selectionModel()
        if sm is None:
            return
        if not sm.selectedIndexes():
            idx = table.indexAt(vp_pos)
            if idx.isValid():
                sm.select(idx, QItemSelectionModel.Select)
        selected = sm.selectedIndexes()
        if not selected:
            return
        rows = sorted({ix.row() for ix in selected})
        rec = mw.records
        tags0: set[str] = set()
        obj0 = model.rowObject(rows[0]) or {}
        sk0 = str(obj0.get("_stable_key") or "")
        if sk0:
            tags0 = set(rec._tag_map.get(sk0) or set())

        menu = QMenu(self)
        tag_menu = menu.addMenu("Tags")
        for t in sorted(rec.tag_colors.keys()):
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
        menu.addSeparator()
        menu.addAction("View full JSON data…").setData(("json", "view"))
        menu.addSeparator()
        menu.addAction("Glossary").setData(("glossary", "open"))

        chosen = menu.exec_(table.viewport().mapToGlobal(vp_pos))
        if not chosen:
            return
        data = chosen.data()
        if isinstance(data, tuple) and data:
            kind = data[0]
            if kind == "tag":
                t = str(data[1])
                for r in rows:
                    sk = model.data(model.index(r, 0), STABLE_KEY_ROLE)
                    if not sk:
                        sk = str((model.rowObject(r) or {}).get("_stable_key") or "")
                    if not sk:
                        continue
                    sks = str(sk)
                    cur = set(rec._tag_map.get(sks) or set())
                    if t in cur:
                        cur.discard(t)
                    else:
                        cur.add(t)
                    rec._tag_map[sks] = cur
                    obj = model.rowObject(r) or {}
                    obj["_tags"] = set(cur)
                    tl = model.index(r, 0)
                    br = model.index(r, model.columnCount() - 1)
                    model.dataChanged.emit(tl, br, [Qt.BackgroundRole])
                table.viewport().update()
                return
            if kind == "border_cell":
                op = str(data[1])
                if op == "add":
                    for i in selected:
                        sk = model.data(i, STABLE_KEY_ROLE) or (model.rowObject(i.row()) or {}).get(
                            "_stable_key"
                        )
                        if sk:
                            rec.cell_borders.add((str(sk), i.column()))
                else:
                    for i in selected:
                        sk = model.data(i, STABLE_KEY_ROLE) or (model.rowObject(i.row()) or {}).get(
                            "_stable_key"
                        )
                        if sk:
                            rec.cell_borders.discard((str(sk), i.column()))
                table.viewport().update()
                return
            if kind == "border_rect":
                op = str(data[1])
                if op == "clear":
                    rec.selection_borders.clear()
                elif op == "add":
                    rs = [i.row() for i in selected]
                    cs = [i.column() for i in selected]
                    if rs and cs:
                        r0, r1 = min(rs), max(rs)
                        c0, c1 = min(cs), max(cs)
                        cells: list[tuple[str, int]] = []
                        for r in range(r0, r1 + 1):
                            sk = model.data(model.index(r, 0), STABLE_KEY_ROLE)
                            if not sk:
                                sk = (model.rowObject(r) or {}).get("_stable_key")
                            if not sk:
                                continue
                            sks = str(sk)
                            for c in range(c0, c1 + 1):
                                if 0 <= c < model.columnCount():
                                    cells.append((sks, c))
                        if cells:
                            rec.selection_borders.add(frozenset(cells))
                table.viewport().update()
                return
            if kind == "copy":
                cols = list(model._columns)
                if data[1] == "tsv":
                    lines = ["\t".join(cols)]
                    for r in rows:
                        obj = model.rowObject(r) or {}
                        lines.append("\t".join(str(obj.get(c, "") or "") for c in cols))
                    QApplication.clipboard().setText("\n".join(lines))
                elif data[1] == "cells":
                    by_row: dict[int, list[tuple[int, str]]] = {}
                    for ix in selected:
                        r, c = ix.row(), ix.column()
                        if c < 0 or c >= len(cols):
                            continue
                        obj = model.rowObject(r) or {}
                        by_row.setdefault(r, []).append((c, str(obj.get(cols[c], "") or "")))
                    lines = []
                    for r in sorted(by_row.keys()):
                        cells = sorted(by_row[r], key=lambda t: t[0])
                        lines.append("\t".join(t[1] for t in cells))
                    QApplication.clipboard().setText("\n".join(lines))
                return
            if kind == "json":
                raw = obj0.get("_raw")
                if raw is None and self._preview_hit_ix is not None:
                    hit = self._hits[self._preview_hit_ix]
                    doc_id = str(hit.doc_id or "")
                    if ":" in doc_id:
                        stem, idx_s = doc_id.rsplit(":", 1)
                        try:
                            row_i = int(idx_s)
                            rec._load_stem(stem)
                            sk = rec.model.data(rec.model.index(row_i, 0), STABLE_KEY_ROLE)
                            if sk:
                                raw = rec._stable_to_raw.get(str(sk))
                        except Exception:
                            pass
                if raw is not None:
                    import json

                    from .records_browser import _JsonViewDialog

                    txt = json.dumps(raw, indent=2, ensure_ascii=False)
                    _JsonViewDialog("Full JSON record", txt, self).exec_()
                return
            if kind == "glossary":
                from .glossary_dialog import open_production_glossary

                open_production_glossary(mw)
                return

    def _media_preview_context_menu(self, table: QTableView, model, pos) -> None:
        mw = self._main_window
        if mw is None:
            return
        from .media_delegate import blur_media_path_for_table_context_menu, viewport_pos_for_table_context_menu

        vp = viewport_pos_for_table_context_menu(table, pos)
        mp = blur_media_path_for_table_context_menu(table, model, pos)
        menu = QMenu(self)
        tag_menu = menu.addMenu("Tags")
        current_tags: set[str] = set()
        if mp:
            current_tags = set(mw.media.media_tags_for_path(str(mp)))
        for t in sorted(mw.media.tag_colors.keys()):
            act = tag_menu.addAction(("Remove " if t in current_tags else "Add ") + t)
            act.setData(("tag", t))
        if mp:
            menu.addSeparator()
            is_b = mp in set(getattr(mw.review, "blurred_media_paths", set()) or set())
            menu.addAction("Unblur this media" if is_b else "Blur this media").setData(("blur_media", mp))
        chosen = menu.exec_(table.viewport().mapToGlobal(vp))
        if not chosen:
            return
        data = chosen.data()
        if not isinstance(data, tuple) or not data:
            return
        if data[0] == "blur_media" and hasattr(mw, "toggle_blurred_media_path"):
            mw.toggle_blurred_media_path(str(data[1]))
            table.viewport().update()
        elif data[0] == "tag" and mp:
            t = str(data[1])
            cur = set(mw.media.media_tags_for_path(str(mp)))
            if t in cur:
                cur.discard(t)
            else:
                cur.add(t)
            mw.media.set_media_tags(str(mp), cur)
            if hasattr(mw, "apply_media_tag_to_referencing_rows"):
                mw.apply_media_tag_to_referencing_rows(str(mp), t, add=(t in cur))
            table.viewport().update()

    def _users_preview_context_menu(self, table: QTableView, model, pos) -> None:
        from PyQt5.QtWidgets import QApplication

        idx = table.indexAt(pos)
        if not idx.isValid():
            return
        obj = model.rowObject(idx.row()) or {}
        uid = str(obj.get("UserID") or obj.get("_uid") or "").strip()
        menu = QMenu(self)
        act_copy_id = menu.addAction("Copy User ID")
        act_copy_id.setEnabled(bool(uid))
        chosen = menu.exec_(table.viewport().mapToGlobal(pos))
        if chosen == act_copy_id and uid:
            QApplication.clipboard().setText(uid)

    @staticmethod
    def _first_hit_leaf(root: QTreeWidgetItem) -> QTreeWidgetItem | None:
        """Descend to the first leaf that carries a hit index or a non-empty hit group list."""
        node = root
        while node is not None and node.childCount() > 0:
            node = node.child(0)
        if node is None:
            return None
        if node.data(0, _HIT_TREE_ROLE_HIT_IX) is not None:
            return node
        raw = node.data(0, _HIT_TREE_ROLE_GROUP_HIT_LIST)
        if isinstance(raw, list) and raw:
            return node
        return None

    def _hit_index_from_item(self, it: QTreeWidgetItem | None) -> int | None:
        if it is None:
            return None
        ix = it.data(0, _HIT_TREE_ROLE_HIT_IX)
        if ix is None:
            return None
        try:
            return int(ix)
        except Exception:
            return None

    def _on_tree_selection_changed(self) -> None:
        it = self.result_tree.currentItem()
        if it is None:
            return
        raw = it.data(0, _HIT_TREE_ROLE_GROUP_HIT_LIST)
        if isinstance(raw, list):
            self._update_preview_for_hit_group(list(raw))
            return
        ix = self._hit_index_from_item(it)
        if ix is None:
            return
        self._update_preview_for_hit(ix)

    def _on_tree_double_click(self, _index):
        it = self.result_tree.currentItem()
        if it is None:
            return
        raw = it.data(0, _HIT_TREE_ROLE_GROUP_HIT_LIST)
        if isinstance(raw, list):
            first = raw[0] if raw else None
            ix = int(first) if first is not None else None
        else:
            ix = self._hit_index_from_item(it)
        if ix is None or ix < 0 or ix >= len(self._hits):
            return
        doc_id = self._hits[ix].doc_id
        if doc_id:
            self._on_navigate(doc_id)

    def _tree_ctx_menu(self, pos):
        menu = QMenu(self)
        act = menu.addAction("Copy hit snippet lines (selected)")
        chosen = menu.exec_(self.result_tree.viewport().mapToGlobal(pos))
        if chosen != act:
            return
        lines = []
        for sel in self.result_tree.selectedItems():
            raw_list = sel.data(0, _HIT_TREE_ROLE_GROUP_HIT_LIST)
            if isinstance(raw_list, list):
                for ix in raw_list:
                    try:
                        i = int(ix)
                    except Exception:
                        continue
                    if 0 <= i < len(self._hits):
                        lines.append(str(self._hits[i].snippet or ""))
                continue
            ix = self._hit_index_from_item(sel)
            if ix is not None and 0 <= ix < len(self._hits):
                lines.append(str(self._hits[ix].snippet or ""))
        if lines:
            QGuiApplication.clipboard().setText("\n".join(lines))

    def _merge_plain_row(self, hit: SearchHit) -> dict:
        cols = list(hit.preview_columns) if hit.preview_columns else ["Record type", "Context", "Snippet"]
        vals = list(hit.preview_values) if hit.preview_values else [hit.record_type, hit.context, hit.snippet]
        if len(vals) < len(cols):
            vals = vals + [""] * (len(cols) - len(vals))
        elif len(vals) > len(cols):
            vals = vals[: len(cols)]
        row: dict = {c: vals[i] for i, c in enumerate(cols)}
        try:
            ex = json.loads(hit.extras_json or "{}") if getattr(hit, "extras_json", None) else {}
        except Exception:
            ex = {}
        if isinstance(ex, dict):
            if "_media_paths" in ex:
                mp = ex["_media_paths"]
                row["_media_paths"] = list(mp) if isinstance(mp, list) else mp
            if "_tags" in ex:
                tg = ex["_tags"]
                row["_tags"] = set(tg) if isinstance(tg, list) else set()
            if "_raw" in ex and ex["_raw"]:
                row["_raw"] = ex["_raw"]
        row.setdefault("_media_paths", list(hit.media_paths) if hit.media_paths else [])
        row.setdefault("_tags", set())
        row["_stable_key"] = hit.stable_key
        mw = self._main_window
        if _canonical_group(hit.view_kind) == "records" and mw is not None and ":" in str(hit.doc_id or ""):
            stem, idx_s = str(hit.doc_id).rsplit(":", 1)
            try:
                row_i = int(idx_s)
                rec = mw.records
                if rec.current_record_stem() != stem:
                    rec._load_stem(stem)
                if 0 <= row_i < rec.model.rowCount():
                    sk = rec.model.data(rec.model.index(row_i, 0), STABLE_KEY_ROLE)
                    if sk:
                        sks = str(sk)
                        row["_stable_key"] = sks
                        row["_tags"] = set(rec._tag_map.get(sks) or set())
                        raw = rec._stable_to_raw.get(sks)
                        if raw is not None:
                            row["_raw"] = raw
            except Exception:
                pass
        return row

    def _formatted_row_and_tooltips(self, hit: SearchHit) -> tuple[dict, list[str], dict[str, str]]:
        vk = hit.view_kind
        terms = list(self._highlight_terms)
        mw = self._main_window

        if vk == "media":
            paths = list(hit.media_paths or [])
            if not paths:
                rp = self._merge_plain_row(hit)
                paths = list(rp.get("_media_paths") or [])
            pt: dict[str, set[str]] = {}
            if mw is not None:
                media = mw.media
                for p in paths:
                    pt[str(p)] = set(media.media_tags_for_path(str(p)))
            else:
                for p in paths:
                    pt[str(p)] = set()
            plain_obj = {
                "media": "",
                "_media_paths": paths,
                "_path_tags": pt,
                "_stable_key": hit.stable_key,
                "_tags": set(),
            }
            return plain_obj, ["media"], {}

        row_plain = self._merge_plain_row(hit)
        cols = (
            list(hit.preview_columns)
            if hit.preview_columns
            else [c for c in row_plain.keys() if not str(c).startswith("_")]
        )

        dont_highlight_cols = frozenset({"media", "Media"})
        html_row: dict = {}
        hdr: dict[str, str] = {}

        cg = _canonical_group(vk)
        if cg == "threads":
            hdr = dict(DM_COLUMN_HEADER_TOOLTIPS)
        elif cg == "tweets":
            hdr = dict(TWEET_COLUMN_HEADER_TOOLTIPS)

        if cg == "users":
            for c in cols:
                plain = str(row_plain.get(c, "") or "")
                html_row[c] = highlight_terms_plain(plain, terms) if terms else plain
            uid = str(row_plain.get("UserID", "") or row_plain.get("_uid", "") or "")
            html_row["_uid"] = uid
            for k, v in row_plain.items():
                if isinstance(k, str) and k.startswith("_"):
                    html_row[k] = v
            return html_row, cols, {}

        # threads, tweets, records: highlight rich-text cells (delegate renders HTML except Media thumbnails)
        for c in cols:
            plain = str(row_plain.get(c, "") or "")
            if str(c) in dont_highlight_cols:
                html_row[c] = plain
            else:
                html_row[c] = highlight_terms_plain(plain, terms) if terms else plain
        for k, v in row_plain.items():
            if isinstance(k, str) and k.startswith("_"):
                html_row[k] = v

        if cg == "records" and mw is not None:
            try:
                hm = mw.records.model._header_tooltips
                if isinstance(hm, dict) and hm:
                    hdr = dict(hm)
            except Exception:
                pass

        return html_row, cols, hdr

    def _clear_preview_column_delegates(self) -> None:
        try:
            n = max(16, self.preview_model.columnCount() or 0)
            for c in range(n):
                self.preview.setItemDelegateForColumn(c, None)
        except Exception:
            pass

    def _bold_preview_headers(self) -> None:
        hh = self.preview.horizontalHeader()
        f = QFont(hh.font())
        f.setBold(True)
        hh.setFont(f)

    def _update_preview_for_hit_group(self, indices: list[object]) -> None:
        """Show every hit in a tree group (Threads/Tweets flat bucket, or Records category/stem)."""
        self._set_preview_kind(None)
        self._clear_preview_column_delegates()
        self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))

        ix_list: list[int] = []
        seen: set[int] = set()
        for raw in indices:
            try:
                v = int(raw)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
            if v < 0 or v >= len(self._hits) or v in seen:
                continue
            seen.add(v)
            ix_list.append(v)

        if not ix_list:
            self.preview_model.setRows([], [])
            return

        hits = [self._hits[v] for v in ix_list]
        cg = _canonical_group(hits[0].view_kind)
        if cg not in _GROUP_TREE_FLAT and cg != "records":
            return
        self._set_preview_kind(cg, hit_ix=ix_list[0] if ix_list else None)

        row_tuple: list[tuple[dict, list[str]]] = []
        combined_tips: dict[str, str] = {}
        for h in hits:
            html_row, cols_h, tips = self._formatted_row_and_tooltips(h)
            row_tuple.append((html_row, cols_h))
            if not combined_tips and tips:
                combined_tips = dict(tips)

        master_cols = list(row_tuple[0][1])
        for _, cols_h in row_tuple[1:]:
            for c in cols_h:
                if c not in master_cols:
                    master_cols.append(c)

        aligned_rows: list[dict] = []
        for html_row, _ in row_tuple:
            row = {c: html_row.get(c, "") for c in master_cols}
            for k, v in html_row.items():
                if isinstance(k, str) and str(k).startswith("_"):
                    row[k] = v
            aligned_rows.append(row)

        mw = self._main_window
        model = SimpleTableModel(aligned_rows, master_cols)
        if combined_tips:
            model.setHeaderTooltips(combined_tips)
        if mw is not None:
            if cg == "threads":
                model.setRowBrushProvider(lambda r: mw.review._row_brush_for_model(model, r))
            elif cg == "tweets":
                model.setRowBrushProvider(mw.tweets._row_brush)

        self.preview_model = model
        self.preview.setModel(self.preview_model)
        self.preview.horizontalHeader().setVisible(True)
        self.preview.verticalHeader().setVisible(True)

        if mw is None:
            self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
            self.preview.resizeColumnsToContents()
            self._apply_readable_preview_column_widths(master_cols)
            self._bold_preview_headers()
            return

        try:
            if cg == "threads":
                mw.review.sync_timeline_subtable_chrome(self.preview, selection_object_name="xparser_global_search_preview")
                mw.review._apply_timeline_delegates_to_table(self.preview, self.preview_model, master_cols)
                mw.review._sync_column_widths_from_main_table(self.preview, master_cols)
                self.preview.resizeRowsToContents()
            elif cg == "tweets":
                mw.tweets.sync_tweets_subtable_chrome(self.preview, selection_object_name="xparser_global_search_preview")
                mw.tweets._apply_selection_delegates_to_table(self.preview, self.preview_model)
                mw.tweets._sync_column_widths_from_main_tweets(self.preview, master_cols)
                self.preview.resizeRowsToContents()
            elif cg == "records":
                mw.records.apply_column_delegates_to_table(self.preview, self.preview_model)
            self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
        except Exception:
            self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
        finally:
            self._bold_preview_headers()
            self.preview.resizeColumnsToContents()
            self._apply_readable_preview_column_widths(master_cols)

    def _update_preview_for_hit(self, ix: int) -> None:
        self._clear_preview_column_delegates()
        self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
        if ix < 0 or ix >= len(self._hits):
            self._set_preview_kind(None)
            self.preview_model.setRows([], [])
            return
        hit = self._hits[ix]

        mw = self._main_window
        vk = hit.view_kind
        cg = _canonical_group(vk)
        self._set_preview_kind(cg, hit_ix=ix)

        if cg == "media":
            html_row, cols, _tips = self._formatted_row_and_tooltips(hit)
            tags_by_path = dict(html_row.pop("_path_tags", {}))
            model = SimpleTableModel([html_row], cols)
            self.preview_model = model
            self.preview.setModel(self.preview_model)
            self._bold_preview_headers()
            if mw is not None:
                thumb = MediaThumbnailDelegate(
                    self.preview,
                    get_row_object=lambda r: self.preview_model.rowObject(r) or {},
                    get_state=lambda: MediaRenderState(
                        blur_all=bool(getattr(mw.review, "blur_all", False)),
                        blurred_paths=set(getattr(mw.review, "blurred_media_paths", set()) or set()),
                    ),
                    get_media_column=lambda: 0,
                    get_selected_path=lambda: None,
                    get_tags_for_path=lambda p, tmap=tags_by_path: set(tmap.get(str(p), set())),
                    get_tag_colors=lambda: dict(getattr(mw.review, "tag_colors", {}) or {}),
                    enable_hover_preview=False,
                )
                try:
                    thumb.set_zoom(1.25)
                except Exception:
                    pass
                bd = BorderedCellDelegate(self, thumb)
                self.preview.setItemDelegateForColumn(0, SoftRowSelectionDelegate(bd, self.preview))
            self.preview.horizontalHeader().setVisible(False)
            self.preview.verticalHeader().setVisible(False)
            try:
                vw = self.preview.viewport().width()
                if vw > 40:
                    self.preview.setColumnWidth(0, vw)
            except Exception:
                pass
            self.preview.resizeRowsToContents()
            return

        html_row, cols, tips = self._formatted_row_and_tooltips(hit)

        model = SimpleTableModel([html_row], cols)
        if tips:
            model.setHeaderTooltips(tips)
        if mw is not None:
            if cg == "threads":
                model.setRowBrushProvider(lambda r: mw.review._row_brush_for_model(model, r))
            elif cg == "tweets":
                model.setRowBrushProvider(mw.tweets._row_brush)

        self.preview_model = model
        self.preview.setModel(self.preview_model)
        self.preview.horizontalHeader().setVisible(True)
        self.preview.verticalHeader().setVisible(True)

        if mw is None:
            self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
            self.preview.resizeColumnsToContents()
            self._apply_readable_preview_column_widths(cols)
            self._bold_preview_headers()
            return

        try:
            if cg == "threads":
                mw.review.sync_timeline_subtable_chrome(self.preview, selection_object_name="xparser_global_search_preview")
                mw.review._apply_timeline_delegates_to_table(self.preview, self.preview_model, cols)
                mw.review._sync_column_widths_from_main_table(self.preview, cols)
                self.preview.resizeRowsToContents()
            elif cg == "tweets":
                mw.tweets.sync_tweets_subtable_chrome(self.preview, selection_object_name="xparser_global_search_preview")
                mw.tweets._apply_selection_delegates_to_table(self.preview, self.preview_model)
                mw.tweets._sync_column_widths_from_main_tweets(self.preview, cols)
                self.preview.resizeRowsToContents()
            elif cg == "records":
                mw.records.apply_column_delegates_to_table(self.preview, self.preview_model)
            elif cg == "users":
                inner = BorderedCellDelegate(self, None)
                for ci in range(self.preview_model.columnCount()):
                    self.preview.setItemDelegateForColumn(ci, SoftRowSelectionDelegate(inner, self.preview))
            self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
        except Exception:
            self.preview.setItemDelegate(SoftRowSelectionDelegate(None, self.preview))
        finally:
            self._bold_preview_headers()
            self.preview.resizeColumnsToContents()
            self._apply_readable_preview_column_widths(cols)
