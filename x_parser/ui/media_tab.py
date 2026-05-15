from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from PyQt5.QtCore import QPoint, Qt, QModelIndex, QItemSelectionModel
from PyQt5.QtGui import QColor, QBrush, QFont, QGuiApplication
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QMenu,
    QSplitter,
    QTableView,
    QTreeWidget,
    QTreeWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from .bordered_delegate import BorderedCellDelegate
from .media_delegate import MediaRenderState, MediaThumbnailDelegate
from .models import SimpleTableModel

MEDIA_SOURCE_STEMS = [
    "profile_media",
    "direct_messages_media",
    "direct_messages_group_media",
    "deleted_direct_messages_media",
    "deleted_direct_messages_group_media",
    "tweets_media",
    "deleted_tweets_media",
    "community_tweet_media",
    "moments_media",
    "moments_tweets_media",
    "grok_chat_media",
    "periscope_broadcast_media",
    "spaces_media",
]


@dataclass(frozen=True)
class MediaItem:
    abs_path: str
    rel_path: str
    source_stem: str


def _resolve_media_folder(production_root: str, stem: str) -> str | None:
    root = Path(production_root)
    # exact folder name
    p = root / stem
    if p.is_dir():
        return str(p)
    # account-prefixed folder name: <digits>_<stem>
    suf = "_" + stem
    try:
        # Search up to 2 levels deep, because some users may select a parent directory
        # that contains the production folder as a child.
        dirs: list[Path] = []
        for d in root.iterdir():
            if not d.is_dir():
                continue
            dirs.append(d)
            try:
                for d2 in d.iterdir():
                    if d2.is_dir():
                        dirs.append(d2)
            except Exception:
                pass

        # Prefer the shortest path match (closest to root).
        for d in sorted(dirs, key=lambda x: len(str(x))):
            name = d.name
            if name == stem:
                return str(d)
            if name.endswith(suf) and name.split("_", 1)[0].isdigit():
                return str(d)
    except Exception:
        return None
    return None


# Media sources tree (formatchange#6.json — 12 pt; #7 — fixed pane width)
_MEDIA_SOURCE_TREE_PT = 12.0
_MEDIA_SOURCE_TREE_FIXED_WIDTH = 500


def _media_source_tree_font(reference: QWidget) -> QFont:
    f = QFont(reference.font())
    f.setPointSizeF(_MEDIA_SOURCE_TREE_PT)
    return f


class MediaTab(QWidget):
    """
    Media browser: left tree of sources, right thumbnail grid.

    Grid is implemented as a single-column table where each row contains many file paths in `_media_paths`,
    rendered by MediaThumbnailDelegate.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._production_root: str | None = None
        self._archive_path: str | None = None
        self._show_empty: bool = False

        # Shared state references from MainWindow
        self.blur_all_ref = lambda: False
        self.blurred_paths_ref = lambda: set()
        self.tag_colors: dict[str, str] = {}

        # Media tags are keyed by absolute path string
        self._media_tag_map: dict[str, set[str]] = {}

        self._current_source: str | None = None
        self._items: list[MediaItem] = []
        self._thumbs_per_row = 8
        self._selected_media_path: str | None = None
        self.keyword_specs: list[tuple[str, bool]] = []

        layout = QVBoxLayout(self)
        _mtree_f = _media_source_tree_font(self)
        splitter = QSplitter(Qt.Horizontal)
        layout.addWidget(splitter, 1)

        self.tree = QTreeWidget()
        self.tree.setObjectName("xparser_media_source_tree")
        self.tree.setHeaderLabels(["Media sources"])
        try:
            self.tree.setFont(_mtree_f)
            hdr_f = QFont(_mtree_f)
            hdr_f.setBold(True)
            hdr = self.tree.header()
            if hdr is not None:
                hdr.setFont(hdr_f)
        except Exception:
            pass
        self.tree.setFixedWidth(_MEDIA_SOURCE_TREE_FIXED_WIDTH)
        splitter.addWidget(self.tree)

        right = QWidget()
        rlayout = QVBoxLayout(right)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 4)

        # Plain table view (no soft-row selection band).
        self.table = QTableView()
        self.table.setObjectName("xparser_media_grid_table")
        self.table.setSelectionBehavior(QTableView.SelectItems)
        self.table.setSelectionMode(QTableView.ExtendedSelection)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        rlayout.addWidget(self.table, 1)

        self.model = SimpleTableModel([], [], get_row_brush=self._media_row_brush)
        self.table.setModel(self.model)
        try:
            # Pure thumbnail grid — no headers.
            self.table.horizontalHeader().hide()
            self.table.verticalHeader().hide()
            self.table.setShowGrid(False)
            # Prevent Qt selection fill from tinting the whole cell.
            self.table.setStyleSheet(
                """
                QTableView::item:selected,
                QTableView::item:selected:active,
                QTableView::item:selected:focus {
                    background: transparent;
                }
                """
            )
        except Exception:
            pass

        self._media_delegate = MediaThumbnailDelegate(
            self.table,
            get_row_object=lambda row: self.model.rowObject(row) or {},
            get_state=lambda: MediaRenderState(
                blur_all=bool(self.blur_all_ref()),
                blurred_paths=set(self.blurred_paths_ref() or set()),
            ),
            get_media_column=lambda: self.model._columns.index("media")
            if self.model._columns and "media" in self.model._columns
            else -1,
            get_selected_path=lambda: self._selected_media_path,
            get_tags_for_path=lambda p: self.media_tags_for_path(str(p)),
            get_tag_colors=lambda: dict(self.tag_colors or {}),
            enable_hover_preview=False,
        )
        self._bordered_media_delegate = BorderedCellDelegate(self, self._media_delegate)
        self._bordered_delegate = BorderedCellDelegate(self, None)
        # Only the `media` column should draw thumbnails. No SoftRowSelectionDelegate —
        # it paints a tint over the entire cell and hides per-thumb tag/selection chrome.
        self.table.setItemDelegateForColumn(0, self._bordered_media_delegate)
        try:
            self.table.viewport().installEventFilter(self)
        except Exception:
            pass

        self.tree.itemSelectionChanged.connect(self._on_tree_select)

        try:
            splitter.setSizes([_MEDIA_SOURCE_TREE_FIXED_WIDTH, 1200])
        except Exception:
            pass

        self._rebuild_tree()

    def _media_row_brush(self, row: int):
        from .keyword_match import text_matches_keyword_specs_ci

        obj = self.model.rowObject(row) or {}
        parts: list[str] = []
        for k, v in obj.items():
            if str(k).startswith("_"):
                continue
            if v is None:
                continue
            parts.append(str(v))
        for p in obj.get("_media_paths") or []:
            parts.append(str(p))
        hay = " ".join(parts)
        if self.keyword_specs and text_matches_keyword_specs_ci(hay, self.keyword_specs):
            return QBrush(QColor("#ffffe0" if row % 2 == 0 else "#9fe780"))
        return QBrush(QColor("#f3f6f4" if row % 2 == 0 else "#9fc5e8"))

    def eventFilter(self, obj, event):  # noqa: N802
        try:
            from PyQt5.QtCore import QEvent

            if obj is self.table.viewport() and event.type() == QEvent.Resize:
                self._recompute_tile_size()
            if obj is self.table.viewport() and event.type() == QEvent.MouseButtonPress:
                try:
                    pos = event.pos()
                    idx = self.table.indexAt(pos)
                    if idx.isValid():
                        hit = self._media_delegate._path_at_viewport_pos(idx, pos)  # noqa: SLF001
                        self._selected_media_path = str(hit) if hit else None
                        # Whole grid row is one QModelIndex; clear selection/current so Qt
                        # does not treat the entire cell as "selected" (highlights all thumbs).
                        self.table.clearSelection()
                        self.table.setCurrentIndex(QModelIndex())
                        self.table.viewport().update()
                except Exception:
                    pass
        except Exception:
            pass
        return super().eventFilter(obj, event)

    def _recompute_tile_size(self) -> None:
        """
        Size tiles so exactly N thumbs fit across the available viewport width.
        """
        vp = self.table.viewport()
        if vp is None:
            return
        w = int(getattr(vp, "width", lambda: 0)() or 0)
        if w <= 0:
            return
        cols = max(1, int(self._thumbs_per_row))
        gap = int(getattr(self._media_delegate, "CELL_GAP", 6))
        pad = int(getattr(self._media_delegate, "CELL_PAD", 6))
        avail = max(60, w - 2 * pad - (cols - 1) * gap)
        tile_w = max(60, int(avail / cols))
        # Keep the same aspect as the default 144x108 tiles.
        tile_h = max(45, int(tile_w * 108 / 144))
        self._media_delegate.COLS_PER_ROW = cols
        self._media_delegate.TILE_W = tile_w
        self._media_delegate.TILE_H = tile_h
        try:
            self.table.verticalHeader().setDefaultSectionSize(tile_h + 2 * pad)
        except Exception:
            pass
        try:
            # Single column should occupy full width.
            self.table.setColumnWidth(0, w)
        except Exception:
            pass
        self.table.viewport().update()

    def setData(  # noqa: N802
        self,
        *,
        production_root: str | None,
        show_empty: bool,
        tag_colors: dict[str, str] | None,
        blur_all_ref=None,
        blurred_paths_ref=None,
        media_tag_map: dict[str, list[str]] | None = None,
        archive_path: str | None = None,
    ) -> None:
        self._production_root = str(production_root) if production_root else None
        self._archive_path = str(archive_path) if archive_path else None
        self._show_empty = bool(show_empty)
        if isinstance(tag_colors, dict):
            self.tag_colors = {str(k): str(v) for k, v in tag_colors.items() if k}
        if callable(blur_all_ref):
            self.blur_all_ref = blur_all_ref
        if callable(blurred_paths_ref):
            self.blurred_paths_ref = blurred_paths_ref
        if isinstance(media_tag_map, dict):
            merged: dict[str, set[str]] = {}
            for k, v in media_tag_map.items():
                if not k:
                    continue
                ck = MediaTab._media_path_key(str(k))
                if not ck:
                    continue
                tags = {str(x) for x in (v or []) if x} if isinstance(v, list) else set()
                if ck in merged:
                    merged[ck] |= tags
                else:
                    merged[ck] = tags
            self._media_tag_map = merged
        self._rebuild_tree()
        self._load_source(self._current_source or (MEDIA_SOURCE_STEMS[0] if MEDIA_SOURCE_STEMS else None))

    def export_media_tag_map(self) -> dict[str, list[str]]:
        return {k: sorted(list(v)) for k, v in self._media_tag_map.items() if v}

    @staticmethod
    def _media_path_key(path: str) -> str:
        """
        Canonical key for tag map + cross-tab path compare.
        Resolves symlinks and, on Windows, normcases so C:/foo matches c:/foo.
        """
        p = (path or "").strip()
        if not p:
            return ""
        try:
            r = str(Path(p).expanduser().resolve())
        except Exception:
            try:
                r = os.path.normpath(p)
            except Exception:
                r = p
        if os.name == "nt":
            try:
                return os.path.normcase(r)
            except Exception:
                return r
        return r

    def import_media_tag_map(self, m: dict) -> None:
        out: dict[str, set[str]] = {}
        if isinstance(m, dict):
            for k, v in m.items():
                if not k:
                    continue
                ck = self._media_path_key(str(k))
                if not ck:
                    continue
                if isinstance(v, list):
                    tags = {str(x) for x in v if x}
                    if ck in out:
                        out[ck] |= tags
                    else:
                        out[ck] = tags
        self._media_tag_map = out
        self._load_source(self._current_source)

    def set_media_tags(self, path: str, tags: set[str]) -> None:
        canon = self._media_path_key(path)
        if not canon:
            return
        for k in list(self._media_tag_map.keys()):
            if self._media_path_key(str(k)) == canon:
                self._media_tag_map.pop(k, None)
        if tags:
            self._media_tag_map[canon] = set(tags)
        self._rebuild_path_tags_in_table()
        self.table.viewport().update()

    def media_tags_for_path(self, path: str) -> set[str]:
        k = self._media_path_key(path)
        if not k:
            return set()
        return set(self._media_tag_map.get(k, set()) or set())

    def _path_tags_for_paths(self, paths: list[str]) -> dict[str, set[str]]:
        """Per-path tag sets keyed by the exact strings used in _media_paths."""
        out: dict[str, set[str]] = {}
        for p in paths:
            s = str(p)
            out[s] = set(self.media_tags_for_path(s))
        return out

    def _rebuild_path_tags_in_table(self) -> None:
        """Refresh _path_tags on every row after tag map changes (delegate reads row data)."""
        rc = self.model.rowCount()
        if rc <= 0:
            return
        for r in range(rc):
            obj = self.model.rowObject(r)
            if not isinstance(obj, dict):
                continue
            paths = obj.get("_media_paths") or []
            if isinstance(paths, str):
                paths = [paths]
            obj["_path_tags"] = self._path_tags_for_paths([str(x) for x in paths])
        try:
            tl = self.model.index(0, 0)
            br = self.model.index(rc - 1, max(0, self.model.columnCount() - 1))
            self.model.dataChanged.emit(tl, br, [])
        except Exception:
            pass

    def _rebuild_tree(self) -> None:
        self.tree.clear()
        root = self._production_root
        for stem in MEDIA_SOURCE_STEMS:
            ok = False
            folder = None
            if root:
                folder = _resolve_media_folder(root, stem)
            if folder:
                if self._show_empty:
                    ok = True
                else:
                    try:
                        # If the folder exists but iteration fails for any reason, still show it.
                        ok = any(Path(folder).iterdir())
                    except Exception:
                        ok = True

            if (not ok) and (not self._show_empty):
                continue
            it = QTreeWidgetItem([stem])
            it.setData(0, Qt.UserRole, stem)
            self.tree.addTopLevelItem(it)
        self.tree.expandAll()

    def _on_tree_select(self) -> None:
        it = self.tree.currentItem()
        if not it:
            return
        stem = it.data(0, Qt.UserRole)
        self._load_source(str(stem) if stem else None)

    def navigate_to_grid_row(self, stem: str, row_index: int) -> None:
        """Switch to a media source tab and scroll/select a grid row (used from global search)."""
        stem_s = str(stem or "").strip()
        if not stem_s or not self._production_root:
            return
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if str(it.data(0, Qt.UserRole) or "") == stem_s:
                self.tree.blockSignals(True)
                self.tree.setCurrentItem(it)
                self.tree.blockSignals(False)
                break
        self._load_source(stem_s)
        rc = self.model.rowCount()
        if rc <= 0 or row_index < 0 or row_index >= rc:
            return
        ix = self.model.index(row_index, 0)
        self.table.scrollTo(ix, QAbstractItemView.PositionAtCenter)
        sm = self.table.selectionModel()
        if sm:
            sm.clearSelection()
            sm.select(
                ix,
                QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows,
            )

    def _load_source(self, stem: str | None) -> None:
        self._current_source = stem
        root = self._production_root
        if not stem or not root:
            self.model.setRows([], [])
            return
        folder = _resolve_media_folder(root, stem)
        if not folder:
            self.model.setRows([], [])
            return
        files: list[Path] = []
        try:
            base = Path(folder)
            for child in base.iterdir():
                if child.is_file():
                    files.append(child)
                elif child.is_dir():
                    for gc in child.iterdir():
                        if gc.is_file():
                            files.append(gc)
        except Exception:
            files = []

        files = sorted(files, key=lambda p: (p.name.lower(), str(p)))
        items: list[MediaItem] = []
        for fp in files:
            try:
                rel = str(fp.resolve().relative_to(Path(root).resolve())).replace("\\", "/")
            except Exception:
                rel = fp.name
            items.append(MediaItem(abs_path=str(fp), rel_path=rel, source_stem=stem))
        self._items = items

        # One table row corresponds to one grid row of N thumbnails.
        per_row = int(self._thumbs_per_row)
        rows: list[dict] = []
        for i in range(0, len(items), per_row):
            chunk = items[i : i + per_row]
            paths_abs = [c.abs_path for c in chunk]
            rows.append(
                {
                    "media": "",
                    "_media_paths": paths_abs,
                    "_path_tags": self._path_tags_for_paths(paths_abs),
                    "_stable_key": f"media|{stem}|{i//per_row}",
                    "_tags": set(),
                }
            )
        self.model.setRows(rows, ["media"])
        try:
            self.table.setItemDelegateForColumn(0, self._bordered_media_delegate)
        except Exception:
            pass
        self._recompute_tile_size()
        try:
            self.table.resizeRowsToContents()
        except Exception:
            pass

    # Row background tint intentionally disabled; per-thumb borders are drawn by delegate.

    def _primary_media_path_from_selection(self, pos: QPoint) -> str | None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return None
        obj = self.model.rowObject(idx.row()) or {}
        paths = obj.get("_media_paths") or []
        return str(paths[0]) if paths else None

    def _context_menu(self, pos: QPoint):
        from .media_delegate import blur_media_path_for_table_context_menu, viewport_pos_for_table_context_menu

        vp = viewport_pos_for_table_context_menu(self.table, pos)
        mp = blur_media_path_for_table_context_menu(self.table, self.model, pos)
        menu = QMenu(self)

        # Tags
        tag_menu = menu.addMenu("Tags")
        mw = self.window()
        current_tags: set[str] = set()
        if mp:
            current_tags = self.media_tags_for_path(mp)
        for t in sorted(self.tag_colors.keys()):
            act = tag_menu.addAction(("Remove " if t in current_tags else "Add ") + t)
            act.setData(("tag", t))

        if mp:
            menu.addSeparator()
            menu.addAction("View Filename").setData(("view_text", "Filename", os.path.basename(str(mp) or "")))
            menu.addAction("View Filepath").setData(("view_text", "Filepath", self._display_path_for_media(str(mp))))
            is_b = mp in set(self.blurred_paths_ref() or set())
            menu.addAction("Unblur this media" if is_b else "Blur this media").setData(("blur_media", mp))

        chosen = menu.exec_(self.table.viewport().mapToGlobal(vp))
        if not chosen:
            return
        data = chosen.data()
        if not isinstance(data, tuple) or not data:
            return
        kind = data[0]
        if kind == "blur_media":
            if hasattr(mw, "toggle_blurred_media_path"):
                mw.toggle_blurred_media_path(str(data[1]))
            self.table.viewport().update()
            return
        if kind == "view_text":
            try:
                title = str(data[1] or "Value")
                value = str(data[2] or "")
            except Exception:
                title = "Value"
                value = ""
            dlg = QDialog(self)
            dlg.setWindowTitle(title)
            dlg.resize(720, 240)
            layout = QVBoxLayout(dlg)
            edit = QPlainTextEdit()
            edit.setReadOnly(True)
            edit.setPlainText(value)
            layout.addWidget(edit, 1)
            bb = QDialogButtonBox()
            btn_copy = bb.addButton("Copy", QDialogButtonBox.ActionRole)
            btn_close = bb.addButton(QDialogButtonBox.Close)
            btn_copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(value))
            btn_close.clicked.connect(dlg.reject)
            layout.addWidget(bb)
            dlg.exec_()
            return
        if kind == "tag":
            if not mp:
                return
            t = str(data[1])
            cur = set(self.media_tags_for_path(str(mp)))
            if t in cur:
                cur.discard(t)
            else:
                cur.add(t)
            self.set_media_tags(str(mp), cur)
            if hasattr(mw, "apply_media_tag_to_referencing_rows"):
                mw.apply_media_tag_to_referencing_rows(str(mp), t, add=(t in cur))
            self.table.viewport().update()
            return

    def _display_path_for_media(self, abs_path: str) -> str:
        """
        Prefer showing an archive-style path when loaded from a ZIP, e.g.:
          C:\\path\\export.zip:/c0b.../2008..._tweets_media/foo.jpg
        rather than the temporary extraction directory path.
        """
        p = str(abs_path or "")
        root = str(self._production_root or "")
        arc = str(self._archive_path or "")

        rel = ""
        if p and root:
            try:
                rel = str(Path(p).resolve().relative_to(Path(root).resolve())).replace("\\", "/")
            except Exception:
                rel = ""

        if arc.lower().endswith(".zip") and rel:
            try:
                arc_disp = os.path.basename(arc) or arc
            except Exception:
                arc_disp = arc
            return f"{arc_disp}:/{rel}"
        return p
