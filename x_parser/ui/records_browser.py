from __future__ import annotations

import json
import os
import re
import ipaddress
from pathlib import Path
from datetime import datetime, timezone

from PyQt5.QtCore import QPoint, Qt, QItemSelectionModel, QModelIndex
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtGui import QColor, QBrush, QFont
from PyQt5.QtWidgets import (
    QPushButton,
    QLabel,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
    QDialogButtonBox,
    QStackedWidget,
    QTableView,
)

from ..ad_engagements import AD_ENGAGEMENT_COLUMNS, explode_ad_engagements, group_ad_engagements_by_impression
from ..ad_impressions import AD_IMPRESSION_COLUMNS, flatten_ad_impressions
from ..personalization import PERSONALIZATION_COLUMNS, flatten_personalization
from ..json_flatten import flatten_json
from ..readme_catalog import categorize_stem
from ..records_display import filter_flattened_for_display, format_epoch_millis
from ..schema_loader import extract_path_value, load_combined_schema, unwrap_singleton_wrapper
from .media_delegate import IMAGE_EXT, VIDEO_EXT, MediaRenderState, MediaThumbnailDelegate
from .bordered_delegate import BorderedCellDelegate
from .models import SimpleTableModel
from .models import STABLE_KEY_ROLE
from .qt_chrome import strip_window_context_help
from .selection_chrome import SelectionChromeTableView, SelectionChromeTreeView, SoftRowSelectionDelegate
from .ad_engagements_tree_model import AD_ENGAGEMENT_TREE_LEADING_COLUMN, AdEngagementTreeModel, _ae_unpack
from .glossary_dialog import open_production_glossary
from .layout_tuning_constants import TABLE_PREFS_PROPERTY

RECORDS_SOURCE_HEADER_TOOLTIP = "Which production record the data came from"

# Records stem tree — header + item viewport (#4 header 11 pt; viewport 11 pt)
_RECORDS_TOP_CHROME_PT = 12.0
_RECORDS_STEM_TREE_PT = 11.0
_RECORDS_STEM_TREE_DEFAULT_WIDTH_PX = int(round(576 * 1.15))  # baseline 576 → +15%


def _records_top_chrome_font(reference: QWidget) -> QFont:
    f = QFont(reference.font())
    f.setPointSizeF(_RECORDS_TOP_CHROME_PT)
    return f


class _JsonViewDialog(QDialog):
    def __init__(self, title: str, text: str, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle(title)
        self.resize(720, 520)
        layout = QVBoxLayout(self)
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setPlainText(text)
        layout.addWidget(edit)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)


class RecordsBrowser(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._datasets = {}
        self._catalog = {}
        self._show_empty = False
        self._current_stem: str | None = None
        self._current_raw_rows: list[dict] = []
        self._current_source_relpath = ""
        self._all_table_rows: list[dict] = []
        self._all_table_cols: list[str] = []
        self._stable_to_raw: dict[str, dict] = {}
        self._schema_map: dict[str, object] = {}
        self._production_root: str | None = None
        self._media_delegate: MediaThumbnailDelegate | None = None
        self._media_delegate_col: int | None = None
        self._all_ae_groups: list[list[dict]] = []
        self._ae_group_source_idx: list[int] = []

        # Tags / borders (persisted via progress save/load)
        self.tag_colors: dict[str, str] = {}
        self._tag_map: dict[str, set[str]] = {}
        self.cell_borders: set[tuple[str, int]] = set()
        self.selection_borders: set[frozenset[tuple[str, int]]] = set()
        self.cell_border_color_hex = "#1565c0"
        self.keyword_specs: list[tuple[str, bool]] = []

        layout = QVBoxLayout(self)

        _top_ff = _records_top_chrome_font(self)

        top = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setObjectName("xparser_records_filter_edit")
        self.filter_edit.setPlaceholderText("Filter rows (matches any column)")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setFont(_top_ff)
        self.filter_edit.setToolTip("Filter the Records table by text across all visible columns.")
        top.addWidget(self.filter_edit, 1)
        self.extract_ips_btn = QPushButton("Extract unique IPs")
        self.extract_ips_btn.setObjectName("xparser_records_btn_extract_ips")
        self.extract_ips_btn.setFont(_top_ff)
        self.extract_ips_btn.setToolTip("Scan all loaded records and extract unique IPv4/IPv6 addresses.")
        top.addWidget(self.extract_ips_btn, 0)
        layout.addLayout(top)

        splitter = QSplitter()
        splitter.setOrientation(Qt.Horizontal)
        layout.addWidget(splitter, 1)

        self.tree = QTreeWidget()
        self.tree.setObjectName("xparser_records_stem_tree")
        self.tree.setHeaderLabels(["Records"])
        _stem_f = QFont(self.tree.font())
        _stem_f.setPointSizeF(_RECORDS_STEM_TREE_PT)
        self.tree.setFont(_stem_f)
        _stem_hdr = self.tree.header()
        _stem_hf = QFont(_stem_hdr.font())
        _stem_hf.setPointSizeF(_RECORDS_STEM_TREE_PT)
        _stem_hdr.setFont(_stem_hf)
        self.tree.setToolTip("All README record types grouped into categories. Empty types may be hidden.")
        # Default / min stem pane width (readable categories list).
        self.tree.setMinimumWidth(_RECORDS_STEM_TREE_DEFAULT_WIDTH_PX)
        splitter.addWidget(self.tree)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.table = SelectionChromeTableView()
        self.table.setObjectName("xparser_records_table")
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        try:
            self.table.setWordWrap(True)
        except Exception:
            pass
        self.table.customContextMenuRequested.connect(lambda p: self._records_context_menu(self.table, p))

        self.ae_tree = SelectionChromeTreeView()
        self.ae_tree.setObjectName("xparser_records_ae_tree")
        self.ae_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        try:
            self.ae_tree.setWordWrap(True)
        except Exception:
            pass
        try:
            self.ae_tree.setUniformRowHeights(False)
        except Exception:
            pass
        self.ae_tree.setItemsExpandable(True)
        self.ae_tree.setRootIsDecorated(True)
        try:
            self.ae_tree.setTreePosition(0)
        except Exception:
            pass
        self.ae_tree.setSortingEnabled(True)
        self.ae_tree.customContextMenuRequested.connect(lambda p: self._records_context_menu(self.ae_tree, p))
        self.ae_tree.setTreeSelectionChromeObjectName("xparser_ae_tree")

        self._records_stack = QStackedWidget()
        self._records_stack.addWidget(self.table)
        self._records_stack.addWidget(self.ae_tree)
        right_layout.addWidget(self._records_stack, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 4)
        try:
            splitter.setSizes([_RECORDS_STEM_TREE_DEFAULT_WIDTH_PX, 1200])
        except Exception:
            pass

        self.model = SimpleTableModel([], [], get_row_brush=self._row_brush)
        self.table.setModel(self.model)
        self.table.setProperty(TABLE_PREFS_PROPERTY, "records_table")
        _rh = self.table.horizontalHeader()
        _rhf = QFont(_rh.font())
        _rhf.setBold(True)
        _rh.setFont(_rhf)
        self.ae_model = AdEngagementTreeModel(get_row_brush_index=self._row_brush_ae_index)
        self.ae_tree.setModel(self.ae_model)
        self._bordered_delegate = BorderedCellDelegate(self, None)
        self.table.setItemDelegate(SoftRowSelectionDelegate(self._bordered_delegate, self.table))
        self.ae_tree.setItemDelegate(SoftRowSelectionDelegate(self._bordered_delegate, self.ae_tree))
        self.table.setSortingEnabled(True)

        self.tree.itemSelectionChanged.connect(self._on_tree_select)
        self.table.selectionModel().selectionChanged.connect(self._on_row_select)
        self.ae_tree.selectionModel().selectionChanged.connect(self._on_row_select)
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.extract_ips_btn.clicked.connect(self._show_unique_ips_dialog)

    def _keyword_haystack_from_row_dict(self, r: dict) -> str:
        parts: list[str] = []
        for k, v in r.items():
            ks = str(k)
            if ks.startswith("_"):
                continue
            if v is None:
                continue
            parts.append(str(v))
        return "\n".join(parts)

    def apply_records_chrome_theme(self) -> None:
        """Re-apply ad-engagements tree grid colors when the app theme changes."""
        self.ae_tree.refresh_grid_selection_stylesheet()

    def _extract_unique_ips_from_archive(self) -> list[str]:
        """
        Scan all loaded datasets and extract unique IPv4/IPv6 addresses.
        IPv6 is canonicalized so expanded/condensed forms de-dupe.
        """
        found: set[str] = set()

        def add_ip(s: str) -> None:
            try:
                ip = ipaddress.ip_address(str(s).strip())
            except Exception:
                return
            # Canonical form (IPv6 compressed; IPv4 unchanged)
            found.add(ip.compressed)

        def walk(obj) -> None:
            if obj is None:
                return
            if isinstance(obj, (str, int, float, bool)):
                if isinstance(obj, str):
                    add_ip(obj)
                return
            if isinstance(obj, dict):
                for v in obj.values():
                    walk(v)
                return
            if isinstance(obj, list):
                for it in obj:
                    walk(it)
                return

        for ds in (self._datasets or {}).values():
            data = getattr(ds, "data", None)
            walk(data)

        return sorted(found, key=lambda x: (":" in x, x))

    def _show_unique_ips_dialog(self) -> None:
        ips = self._extract_unique_ips_from_archive()
        text = "\n".join(ips)

        dlg = QDialog(self)
        strip_window_context_help(dlg)
        dlg.setWindowTitle("Unique IP addresses")
        dlg.resize(720, 540)
        layout = QVBoxLayout(dlg)

        header = QHBoxLayout()
        lbl = QLabel(f"Unique IPs: {len(ips)}")
        header.addWidget(lbl, 1)
        layout.addLayout(header)

        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setPlainText(text)
        layout.addWidget(edit, 1)

        buttons = QDialogButtonBox()
        btn_copy = buttons.addButton("Copy", QDialogButtonBox.ActionRole)
        btn_save = buttons.addButton("Save as .txt…", QDialogButtonBox.ActionRole)
        btn_close = buttons.addButton(QDialogButtonBox.Close)
        layout.addWidget(buttons)

        def do_copy():
            QGuiApplication.clipboard().setText(text)

        def do_save():
            suggested = "unique_ips.txt"
            path, _ = QFileDialog.getSaveFileName(dlg, "Save unique IPs", suggested, "Text files (*.txt);;All files (*.*)")
            if not path:
                return
            try:
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            except Exception:
                return

        btn_copy.clicked.connect(do_copy)
        btn_save.clicked.connect(do_save)
        btn_close.clicked.connect(dlg.reject)
        dlg.exec_()

    def setData(self, *, datasets: dict, catalog: dict, show_empty: bool, production_root: str | None = None, tag_colors: dict | None = None):  # noqa: N802
        self._datasets = datasets
        self._catalog = catalog
        self._show_empty = show_empty
        self._production_root = str(production_root) if production_root else None
        if isinstance(tag_colors, dict):
            self.tag_colors = {str(k): str(v) for k, v in tag_colors.items() if k}
        # Load schema once (project root).
        try:
            schema_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                "X_Twitter_Master_Schema_Extended.md",
            )
            supplemental_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                "X_Twitter_Supplemental_Schema.md",
            )
            supplemental2_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                "x_twitter_supplemental_schema_second.md",
            )
            self._schema_map = load_combined_schema(schema_path, supplemental_path, supplemental2_path)
        except Exception:
            self._schema_map = {}
        self._rebuild_tree()

    @staticmethod
    def _is_media_folder_stem(stem: str) -> bool:
        return str(stem or "") in {
            "profile_media",
            "deleted_direct_messages_group_media",
            "deleted_direct_messages_media",
            "direct_messages_group_media",
            "direct_messages_media",
            "community_tweet_media",
            "deleted_tweets_media",
            "moments_media",
            "moments_tweets_media",
            "tweets_media",
            "grok_chat_media",
            "periscope_broadcast_media",
            "spaces_media",
        }

    def _media_folder_abs(self, stem: str) -> str | None:
        if not self._production_root:
            return None
        root = Path(self._production_root)
        want = str(stem)
        # 1) exact folder name
        p = root / want
        if p.is_dir():
            return str(p)
        # 2) account-prefixed folder name: <digits>_<stem>
        try:
            suf = "_" + want
            for d in root.iterdir():
                if not d.is_dir():
                    continue
                name = d.name
                if name.endswith(suf) and name.split("_", 1)[0].isdigit():
                    return str(d)
        except Exception:
            return None
        return None

    def _media_folder_has_files(self, stem: str) -> bool:
        p = self._media_folder_abs(stem)
        if not p:
            return False
        try:
            for child in Path(p).iterdir():
                if child.is_file():
                    return True
                if child.is_dir():
                    # one-level recurse only
                    for gc in child.iterdir():
                        if gc.is_file():
                            return True
        except Exception:
            return False
        return False

    def _row_brush(self, row: int):
        """
        Records tab row coloring:
        - Tagged rows: use tag color (lighter)
        - Otherwise: alternating row colors (matches Tweets/Threads feel)
        """
        from .keyword_match import text_matches_keyword_specs_ci

        obj = self.model.rowObject(row) or {}
        tags = obj.get("_tags") or set()
        if isinstance(tags, list):
            tags = set(tags)
        # Priority tags first (same ordering as Tweets/Threads).
        for t in ["CSAM", "Evidence", "Child Notable/Age Difficult", "Of Interest"]:
            if t in tags:
                return QBrush(QColor(self.tag_colors.get(t, "#ffffff")).lighter(130))
        for t in sorted(tags):
            if t in self.tag_colors:
                return QBrush(QColor(self.tag_colors[t]).lighter(130))
        hay = self._keyword_haystack_from_row_dict(obj)
        if self.keyword_specs and text_matches_keyword_specs_ci(hay, self.keyword_specs):
            return QBrush(QColor("#ffffe0") if (row % 2 == 0) else QColor("#9fe780"))
        return QBrush(QColor("#f3f6f4" if (row % 2 == 0) else "#9fc5e8"))

    def _row_brush_ae_index(self, index):
        """Background for ad-engagements tree rows (tags + alternating stripes)."""
        from .keyword_match import text_matches_keyword_specs_ci

        if not index.isValid():
            return None
        d = self.ae_model.row_dict(index) or {}
        tags = d.get("_tags") or set()
        if isinstance(tags, list):
            tags = set(tags)
        for t in ["CSAM", "Evidence", "Child Notable/Age Difficult", "Of Interest"]:
            if t in tags:
                return QBrush(QColor(self.tag_colors.get(t, "#ffffff")).lighter(130))
        for t in sorted(tags):
            if t in self.tag_colors:
                return QBrush(QColor(self.tag_colors[t]).lighter(130))
        hay = self._keyword_haystack_from_row_dict(d)
        if self.keyword_specs and text_matches_keyword_specs_ci(hay, self.keyword_specs):
            ptr = index.internalId()
            up = _ae_unpack(ptr)
            stripe = ((up[0] + up[1]) % 2) if up is not None else (index.row() % 2)
            return QBrush(QColor("#ffffe0" if stripe == 0 else "#9fe780"))
        ptr = index.internalId()
        up = _ae_unpack(ptr)
        if up is not None:
            g, e = up
            stripe = (g + e) % 2
        else:
            stripe = index.row() % 2
        return QBrush(QColor("#f3f6f4" if stripe == 0 else "#9fc5e8"))

    def current_record_stem(self) -> str:
        return (self._current_stem or "").strip()

    @staticmethod
    def _infer_target_account_id_from_source(source_relpath: str) -> str:
        """
        Try to infer target account ID from production filename like:
        2008485806240149504-message-event.txt
        """
        base = os.path.basename(str(source_relpath or ""))
        m = re.match(r"^(?P<acct>\d+)-", base)
        return m.group("acct") if m else ""

    @staticmethod
    def _partner_id_from_conversation(conversation_id: str, *, target_id: str, sender_id: str) -> str:
        s = str(conversation_id or "")
        parts = [p for p in s.split(":") if p]
        if len(parts) != 2:
            return ""
        if target_id and target_id in parts:
            return parts[0] if parts[1] == target_id else parts[1]
        if sender_id and sender_id in parts:
            return parts[0] if parts[1] == sender_id else parts[1]
        return parts[1]

    def _resize_ae_tree_columns(self) -> None:
        """QTreeView has resizeColumnToContents per column, not resizeColumnsToContents."""
        n = self.ae_model.columnCount()
        for c in range(n):
            try:
                self.ae_tree.resizeColumnToContents(c)
            except Exception:
                pass

    def _set_table(self, *, table_rows: list[dict], cols: list[str], stable_to_raw: dict[str, dict]):
        self._records_stack.setCurrentIndex(0)
        self._all_ae_groups = []
        self._ae_group_source_idx = []
        self._all_table_rows = table_rows
        self._all_table_cols = cols
        self._stable_to_raw = stable_to_raw
        self._apply_filter()
        self._apply_column_delegates()
        self.table.resizeColumnsToContents()

    def _apply_column_delegates(self):
        cols = list(self.model._columns or [])
        n = self.model.columnCount()
        media_col = cols.index("Media") if cols and "Media" in cols else -1

        if media_col >= 0:
            if self._media_delegate is None:
                self._media_delegate = MediaThumbnailDelegate(
                    self.table,
                    get_row_object=lambda row: self.model.rowObject(row) or {},
                    get_state=lambda: MediaRenderState(blur_all=False, blurred_paths=set()),
                    get_media_column=lambda: self.model._columns.index("Media")
                    if self.model._columns and "Media" in self.model._columns
                    else -1,
                )
            bordered_media = BorderedCellDelegate(self, self._media_delegate)
        else:
            bordered_media = None

        for c in range(n):
            inner = bordered_media if (bordered_media is not None and c == media_col) else self._bordered_delegate
            self.table.setItemDelegateForColumn(c, SoftRowSelectionDelegate(inner, self.table))
        try:
            self.table.resizeRowsToContents()
        except Exception:
            pass

    def _snapshot_records_ui_state(self) -> dict:
        """Capture Records UI buffers so _load_stem can run temporarily (e.g. Tagged Items) then restore."""

        def snap_rows(maybe):
            return [dict(r) for r in (maybe or [])]

        return {
            "filter_text": self.filter_edit.text(),
            "stem": self._current_stem,
            "src_relpath": self._current_source_relpath,
            "raw_rows": snap_rows(self._current_raw_rows),
            "all_tr": snap_rows(self._all_table_rows),
            "all_tc": list(self._all_table_cols or []),
            "str": {k: (dict(v) if isinstance(v, dict) else v) for k, v in (self._stable_to_raw or {}).items()},
            # Mirror ae_model so we do not save empty _all_ae_groups while the tree model still has columns.
            "ae_groups": [[dict(d) for d in g] for g in (getattr(self.ae_model, "_groups", []) or [])],
            "ae_src_idx": list(self._ae_group_source_idx or []),
            "stack": int(self._records_stack.currentIndex()),
            "aecols": list(getattr(self.ae_model, "_cols", []) or []),
            "aetips": dict(getattr(self.ae_model, "_header_tooltips", {}) or {}),
            "mtips": dict(getattr(self.model, "_header_tooltips", {}) or {}),
        }

    def _restore_records_ui_state(self, s: dict) -> None:
        self._current_stem = s.get("stem")
        self._current_source_relpath = s.get("src_relpath", "") or ""
        self._current_raw_rows = [dict(r) for r in s.get("raw_rows", [])]
        self._all_table_rows = [dict(r) for r in s.get("all_tr", [])]
        self._all_table_cols = list(s.get("all_tc", []))
        self._stable_to_raw = {k: (dict(v) if isinstance(v, dict) else v) for k, v in s.get("str", {}).items()}
        ae_g = [[dict(d) for d in g] for g in s.get("ae_groups", [])]
        self._all_ae_groups = ae_g
        self._ae_group_source_idx = list(s.get("ae_src_idx", []))
        self.filter_edit.blockSignals(True)
        try:
            self.filter_edit.setText(s.get("filter_text", ""))
        finally:
            self.filter_edit.blockSignals(False)
        self.ae_model.set_content(groups=ae_g, cols=list(s.get("aecols", [])))
        self.ae_model.setHeaderTooltips(dict(s.get("aetips", {}) or {}))
        self._records_stack.setCurrentIndex(int(s.get("stack", 0)))
        if int(s.get("stack", 0)) == 1:
            self._apply_ae_filter()
            self._apply_ae_column_delegates()
        else:
            self._apply_filter()
            self._apply_column_delegates()
        try:
            self.model.setHeaderTooltips(dict(s.get("mtips", {}) or {}))
        except Exception:
            pass

    @staticmethod
    def stem_from_records_stable_key(stable_key: str) -> str | None:
        parts = str(stable_key).split("|")
        if len(parts) >= 3 and parts[0] == "records":
            return str(parts[1]) or None
        return None

    def collect_tagged_records_by_stem(
        self, tagged_stable_keys: set[str]
    ) -> dict[str, tuple[list[dict], list[str], dict[str, str]]]:
        """
        For each README stem that has tagged rows, return the same (rows, columns, header_tooltips)
        as the main Records table for that stem only (no cross-stem column union).
        """
        if not tagged_stable_keys:
            return {}
        snap = self._snapshot_records_ui_state()
        out: dict[str, tuple[list[dict], list[str], dict[str, str]]] = {}
        try:
            stems = sorted(
                {st for st in (self.stem_from_records_stable_key(k) for k in tagged_stable_keys) if st}
            )
            for stem in stems:
                keys_here = {k for k in tagged_stable_keys if self.stem_from_records_stable_key(k) == stem}
                if not keys_here:
                    continue
                self._load_stem(stem)
                if self._records_stack.currentIndex() == 1:
                    stem_cols = list(self.ae_model._columns)
                    tips = dict(getattr(self.ae_model, "_header_tooltips", {}) or {})
                else:
                    stem_cols = list(self._all_table_cols or [])
                    tips = dict(getattr(self.model, "_header_tooltips", {}) or {})

                stem_rows: list[dict] = []
                if self._records_stack.currentIndex() == 1:
                    for group in self._all_ae_groups or []:
                        for row in group:
                            sk = str(row.get("_stable_key") or "")
                            if sk not in keys_here:
                                continue
                            rr = {c: str(row.get(c, "") or "") for c in stem_cols}
                            for kk, vv in row.items():
                                if str(kk).startswith("_"):
                                    rr[kk] = vv
                            raw = self._stable_to_raw.get(sk)
                            if isinstance(raw, dict):
                                rr["_raw"] = raw
                            stem_rows.append(rr)
                else:
                    for row in self._all_table_rows or []:
                        sk = str(row.get("_stable_key") or "")
                        if sk not in keys_here:
                            continue
                        rr = {c: str(row.get(c, "") or "") for c in stem_cols}
                        for kk, vv in row.items():
                            if str(kk).startswith("_"):
                                rr[kk] = vv
                        raw = self._stable_to_raw.get(sk)
                        if isinstance(raw, dict):
                            rr["_raw"] = raw
                        stem_rows.append(rr)
                if stem_rows:
                    out[stem] = (stem_rows, stem_cols, tips)
            return out
        finally:
            self._restore_records_ui_state(snap)

    def available_stems(self) -> list[tuple[str, str]]:
        """Return [(stem, category), ...] for the export dialog stem tree.

        Uses the same filtering as ``_rebuild_tree`` (hides tweets, DMs, media
        folders that belong in other tabs).
        """
        from ..readme_catalog import categorize_stem
        raw_stems = sorted(self._catalog.keys() or self._datasets.keys())
        _HIDDEN = {
            "tweets", "tweet-headers", "deleted-tweet-headers",
            "direct-messages", "direct-message-headers", "deleted-direct-message-headers",
            "direct-messages-group", "deleted-direct-messages", "deleted-direct-messages-group",
            "message-event-headers",
            "profile_media", "deleted_direct_messages_group_media",
            "deleted_direct_messages_media", "direct_messages_group_media",
            "direct_messages_media", "community_tweet_media", "deleted_tweets_media",
            "moments_media", "moments_tweets_media", "tweets_media",
            "grok_chat_media", "periscope_broadcast_media", "spaces_media",
        }
        result: list[tuple[str, str]] = []
        for s in raw_stems:
            if str(s) in _HIDDEN:
                continue
            ds = self._datasets.get(s)
            empty = True
            if ds is not None:
                empty = getattr(ds, "empty", False)
            if self._is_media_folder_stem(s):
                empty = not self._media_folder_has_files(s)
            if empty and not self._show_empty:
                continue
            result.append((s, categorize_stem(s)))
        return result

    def collect_all_stems_rows(
        self, stems: list[str] | None = None
    ) -> dict[str, tuple[list[dict], list[str], dict[str, str]]]:
        """Iterate stems and return (rows, columns, header_tooltips) per stem.

        Uses snapshot/restore so the user's current Records view is not disturbed.
        If ``stems`` is None, collects all available (non-hidden) stems.
        """
        if stems is None:
            stems = [s for s, _cat in self.available_stems()]
        snap = self._snapshot_records_ui_state()
        out: dict[str, tuple[list[dict], list[str], dict[str, str]]] = {}
        try:
            for stem in stems:
                self._load_stem(stem)
                if self._records_stack.currentIndex() == 1:
                    cols = list(self.ae_model._columns)
                    tips = dict(getattr(self.ae_model, "_header_tooltips", {}) or {})
                    rows: list[dict] = []
                    for group in self._all_ae_groups or []:
                        for row in group:
                            rr = {c: str(row.get(c, "") or "") for c in cols}
                            for kk, vv in row.items():
                                if str(kk).startswith("_"):
                                    rr[kk] = vv
                            raw = self._stable_to_raw.get(str(row.get("_stable_key", "")))
                            if isinstance(raw, dict):
                                rr["_raw"] = raw
                            rows.append(rr)
                else:
                    cols = list(self._all_table_cols or [])
                    tips = dict(getattr(self.model, "_header_tooltips", {}) or {})
                    rows = []
                    for row in self._all_table_rows or []:
                        rr = {c: str(row.get(c, "") or "") for c in cols}
                        for kk, vv in row.items():
                            if str(kk).startswith("_"):
                                rr[kk] = vv
                            raw = self._stable_to_raw.get(str(row.get("_stable_key", "")))
                            if isinstance(raw, dict):
                                rr["_raw"] = raw
                        rows.append(rr)
                if rows:
                    out[stem] = (rows, cols, tips)
        finally:
            self._restore_records_ui_state(snap)
        return out

    def apply_column_delegates_to_table(self, table: QTableView, model: SimpleTableModel) -> None:
        """Apply the same column delegates as the main Records table (e.g. Media thumbnails)."""
        cols = list(model._columns or [])
        n = model.columnCount()
        media_col = cols.index("Media") if cols and "Media" in cols else -1

        if media_col >= 0:
            media_del = MediaThumbnailDelegate(
                table,
                get_row_object=lambda row: model.rowObject(row) or {},
                get_state=lambda: MediaRenderState(blur_all=False, blurred_paths=set()),
                get_media_column=lambda: model._columns.index("Media")
                if model._columns and "Media" in model._columns
                else -1,
            )
            bordered_media = BorderedCellDelegate(self, media_del)
        else:
            bordered_media = None

        for c in range(n):
            inner = bordered_media if (bordered_media is not None and c == media_col) else self._bordered_delegate
            table.setItemDelegateForColumn(c, SoftRowSelectionDelegate(inner, table))
        try:
            table.resizeRowsToContents()
        except Exception:
            pass

    def _apply_ae_filter(self) -> None:
        text = (self.filter_edit.text() if hasattr(self, "filter_edit") else "") or ""
        q = text.strip().casefold()
        cols = list(self._all_table_cols or [])
        if not q:
            filtered = list(self._all_ae_groups or [])
        else:
            filtered = []
            for group in self._all_ae_groups or []:
                matched = False
                for r in group:
                    for c in cols:
                        if str(c).startswith("_"):
                            continue
                        v = r.get(c, "")
                        if v is None:
                            continue
                        if q in str(v).casefold():
                            matched = True
                            break
                    if matched:
                        break
                if matched:
                    filtered.append(group)

        self.ae_model.set_content(groups=filtered, cols=cols)

    def _apply_ae_column_delegates(self) -> None:
        n = self.ae_model.columnCount()
        for c in range(n):
            self.ae_tree.setItemDelegateForColumn(
                c, SoftRowSelectionDelegate(self._bordered_delegate, self.ae_tree)
            )
        try:
            self.ae_tree.resizeRowsToContents()
        except Exception:
            pass

    def _rebuild_tree(self) -> None:
        self.tree.clear()
        stems = sorted(self._catalog.keys() or self._datasets.keys())
        # Tweets are shown in the Tweets tab; hide the timeline file from Records UI.
        stems = [
            s
            for s in stems
            if str(s)
            not in (
                "tweets",
                "tweet-headers",
                "deleted-tweet-headers",
                # DMs are shown in Threads; hide the DM timelines from Records UI.
                "direct-messages",
                "direct-message-headers",
                "deleted-direct-message-headers",
                "direct-messages-group",
                "deleted-direct-messages",
                "deleted-direct-messages-group",
                # Redacted / headers-only variant of message-event is redundant.
                "message-event-headers",
                # Media folders are shown in the dedicated Media tab.
                "profile_media",
                "deleted_direct_messages_group_media",
                "deleted_direct_messages_media",
                "direct_messages_group_media",
                "direct_messages_media",
                "community_tweet_media",
                "deleted_tweets_media",
                "moments_media",
                "moments_tweets_media",
                "tweets_media",
                "grok_chat_media",
                "periscope_broadcast_media",
                "spaces_media",
            )
        ]
        cats: dict[str, QTreeWidgetItem] = {}
        for stem in stems:
            ds = self._datasets.get(stem)
            empty = True
            if ds is not None:
                empty = getattr(ds, "empty", False)
            if self._is_media_folder_stem(stem):
                empty = not self._media_folder_has_files(stem)
            if empty and not self._show_empty:
                continue
            cat = categorize_stem(stem)
            if cat not in cats:
                cats[cat] = QTreeWidgetItem([cat])
                self.tree.addTopLevelItem(cats[cat])
            item = QTreeWidgetItem([stem])
            desc = ""
            if stem in self._catalog:
                desc = self._catalog[stem].description
            item.setToolTip(0, desc or stem)
            item.setData(0, Qt.UserRole, stem)
            cats[cat].addChild(item)
        self.tree.expandAll()

    def _on_tree_select(self):
        item = self.tree.currentItem()
        if not item:
            return
        stem = item.data(0, Qt.UserRole)
        if not stem:
            return
        if str(stem) in (
            "tweets",
            "tweet-headers",
            "deleted-tweet-headers",
            "direct-messages",
            "direct-message-headers",
            "deleted-direct-message-headers",
            "direct-messages-group",
            "deleted-direct-messages",
            "deleted-direct-messages-group",
            "message-event-headers",
        ):
            return
        self._load_stem(str(stem))

    def _load_stem(self, stem: str) -> None:
        ds = self._datasets.get(stem)
        self._current_stem = stem
        self._current_raw_rows = []
        self._current_source_relpath = ""
        self._stable_to_raw = {}

        # Folder-backed media stems can exist without a dataset entry.
        if self._is_media_folder_stem(stem):
            folder = self._media_folder_abs(stem)
            if not folder:
                self._set_table(table_rows=[], cols=[], stable_to_raw={})
                try:
                    self.model.setHeaderTooltips({})
                except Exception:
                    pass
                return
            self._current_source_relpath = str(stem)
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
            table_rows: list[dict] = []
            stable_to_raw: dict[str, dict] = {}
            try:
                src_disp = os.path.basename(folder) or folder
            except Exception:
                src_disp = folder

            tips = {
                "Media": "Thumbnail grid. Click a thumbnail to open the file.",
                "Count": "Number of files shown in this row.",
                "Source": "Media folder name.",
            }
            try:
                self.model.setHeaderTooltips(tips)
            except Exception:
                pass

            per_row = 12
            abs_paths = [str(p) for p in files]
            for idx in range(0, len(abs_paths), per_row):
                chunk = abs_paths[idx : idx + per_row]
                sk = f"records|{stem}|media_grid|{idx//per_row}"
                row_obj = {
                    "Media": "",
                    "Count": str(len(chunk)),
                    "Source": src_disp,
                    "_media_paths": chunk,
                    "_stable_key": sk,
                    "_tags": set(self._tag_map.get(sk) or set()),
                }
                table_rows.append(row_obj)
                stable_to_raw[sk] = {"paths": list(chunk), "source_folder": folder}

            cols = ["Media", "Count", "Source"]
            self._current_raw_rows = [stable_to_raw[str(r.get("_stable_key"))] for r in table_rows if r.get("_stable_key")]  # type: ignore[index]
            self._set_table(table_rows=table_rows, cols=cols, stable_to_raw=stable_to_raw)
            return

        if not ds:
            self._set_table(table_rows=[], cols=[], stable_to_raw={})
            try:
                self.model.setHeaderTooltips({})
            except Exception:
                pass
            return

        self._current_source_relpath = str(getattr(ds, "source_relpath", "") or getattr(ds, "source_path", "") or "")

        data = getattr(ds, "data", None)
        rows: list[dict] = []
        if isinstance(data, list):
            rows = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            # Ad datasets are huge nested lists; show one row per impression/engagement.
            if stem == "ad-engagements":
                items = (
                    data.get("ad", {})
                    .get("adsUserData", {})
                    .get("adEngagements", {})
                    .get("engagements", [])
                )
                if isinstance(items, list):
                    rows = [x for x in items if isinstance(x, dict)]
                else:
                    rows = [data]
            elif stem == "ad-impressions":
                items = (
                    data.get("ad", {})
                    .get("adsUserData", {})
                    .get("adImpressions", {})
                    .get("impressions", [])
                )
                if isinstance(items, list):
                    rows = [x for x in items if isinstance(x, dict)]
                else:
                    rows = [data]
            else:
                rows = [data]

        # Normalize some stems to schema-friendly per-item rows.
        if stem in ("ad-engagements", "ad-impressions"):
            # Exports are usually a JSON array of many wrappers (not just one):
            #   [{"ad": {"adsUserData": {"adEngagements": {"engagements": [...]}}}}, ...]
            # Older samples sometimes use a single wrapper; expand every element.
            expanded: list[dict] = []
            for wrapper in rows:
                if not isinstance(wrapper, dict):
                    continue
                items: list | None = None
                ad = wrapper.get("ad")
                if isinstance(ad, dict):
                    aud = ad.get("adsUserData")
                    if isinstance(aud, dict):
                        if stem == "ad-engagements":
                            ae = aud.get("adEngagements")
                            if isinstance(ae, dict):
                                raw_list = ae.get("engagements", [])
                                items = raw_list if isinstance(raw_list, list) else None
                        else:
                            aim = aud.get("adImpressions")
                            if isinstance(aim, dict):
                                raw_list = aim.get("impressions", [])
                                items = raw_list if isinstance(raw_list, list) else None
                if items is not None:
                    if stem == "ad-impressions":
                        expanded.extend({"impressionAttributes": x} for x in items if isinstance(x, dict))
                    else:
                        expanded.extend(x for x in items if isinstance(x, dict))
                    continue
                # Already-unwrapped row or unexpected shape — keep best-effort.
                if stem == "ad-impressions":
                    if "impressionAttributes" in wrapper:
                        expanded.append(wrapper)
                    elif any(
                        k in wrapper
                        for k in ("impressionTime", "advertiserInfo", "promotedTweetInfo", "deviceInfo", "displayLocation")
                    ):
                        expanded.append({"impressionAttributes": wrapper})
                    else:
                        expanded.append(wrapper)
                else:
                    expanded.append(wrapper)
            if expanded:
                rows = expanded

        # personalization: flat row per p13n record (see `# X Personalization  Profile Data S.md`).
        if stem == "personalization":
            flat_pers = flatten_personalization(rows)
            cols = [c[0] for c in PERSONALIZATION_COLUMNS] + ["Source"]
            tips = {c[0]: c[1] for c in PERSONALIZATION_COLUMNS}
            tips["Source"] = RECORDS_SOURCE_HEADER_TOOLTIP
            try:
                self.model.setHeaderTooltips(tips)
            except Exception:
                pass
            table_rows_p: list[dict] = []
            stable_to_raw_p: dict[str, dict] = {}
            try:
                src_disp = os.path.basename(str(self._current_source_relpath or "")) or str(self._current_source_relpath or "")
            except Exception:
                src_disp = str(self._current_source_relpath or "")
            for i, (flat, raw_parent) in enumerate(flat_pers):
                row_p: dict[str, object] = dict(flat)
                row_p["Source"] = src_disp
                sk_p = f"records|{stem}|{i}"
                row_p["_stable_key"] = sk_p
                row_p["_tags"] = set(self._tag_map.get(sk_p) or set())
                table_rows_p.append(row_p)
                stable_to_raw_p[sk_p] = raw_parent
            self._current_raw_rows = [r for _, r in flat_pers]
            self._set_table(table_rows=table_rows_p, cols=cols, stable_to_raw=stable_to_raw_p)
            return

        # ad-engagements: tree — one row per impression (first event), children = more events.
        if stem == "ad-engagements":
            erupted = explode_ad_engagements(rows)
            grouped = group_ad_engagements_by_impression(erupted)
            cols = [AD_ENGAGEMENT_TREE_LEADING_COLUMN] + [c[0] for c in AD_ENGAGEMENT_COLUMNS] + ["Source"]
            tips: dict[str, str] = {
                AD_ENGAGEMENT_TREE_LEADING_COLUMN: "Expand or collapse additional engagement events for this impression.",
            }
            tips.update({c[0]: c[1] for c in AD_ENGAGEMENT_COLUMNS})
            tips["Source"] = RECORDS_SOURCE_HEADER_TOOLTIP
            try:
                self.ae_model.setHeaderTooltips(tips)
            except Exception:
                pass
            stable_to_raw_ae: dict[str, dict] = {}
            try:
                src_disp = os.path.basename(str(self._current_source_relpath or "")) or str(self._current_source_relpath or "")
            except Exception:
                src_disp = str(self._current_source_relpath or "")

            all_groups: list[list[dict]] = []
            source_idx: list[int] = []
            row_id_to_i: dict[int, int] = {}
            for i, r in enumerate(rows):
                if isinstance(r, dict):
                    row_id_to_i[id(r)] = i
            gid = 0
            for tuples_g in grouped:
                raw_ref = tuples_g[0][1] if tuples_g else None
                if isinstance(raw_ref, dict):
                    source_idx.append(row_id_to_i.get(id(raw_ref), gid))
                else:
                    source_idx.append(gid)
                event_rows: list[dict] = []
                for eidx, (flat, raw_parent) in enumerate(tuples_g):
                    row_obj: dict[str, object] = dict(flat)
                    row_obj["Source"] = src_disp
                    sk = f"records|{stem}|g{gid}|e{eidx}"
                    row_obj["_stable_key"] = sk
                    row_obj["_tags"] = set(self._tag_map.get(sk) or set())
                    event_rows.append(row_obj)
                    stable_to_raw_ae[sk] = raw_parent
                all_groups.append(event_rows)
                gid += 1

            self._current_raw_rows = [r for _, r in erupted]
            self._all_ae_groups = all_groups
            self._ae_group_source_idx = source_idx
            self._all_table_rows = []
            self._all_table_cols = cols
            self._stable_to_raw = stable_to_raw_ae
            self._records_stack.setCurrentIndex(1)
            self._apply_ae_filter()
            self._apply_ae_column_delegates()
            try:
                self.ae_tree.collapseAll()
            except Exception:
                pass
            self._resize_ae_tree_columns()
            return

        # ad-impressions: one row per impression (see `# X Ad Impression Parser Schema.md`).
        if stem == "ad-impressions":
            flat_rows = flatten_ad_impressions(rows)
            cols = [c[0] for c in AD_IMPRESSION_COLUMNS] + ["Source"]
            tips = {c[0]: c[1] for c in AD_IMPRESSION_COLUMNS}
            tips["Source"] = RECORDS_SOURCE_HEADER_TOOLTIP
            try:
                self.model.setHeaderTooltips(tips)
            except Exception:
                pass
            table_rows_ai: list[dict] = []
            stable_to_raw_ai: dict[str, dict] = {}
            try:
                src_disp = os.path.basename(str(self._current_source_relpath or "")) or str(self._current_source_relpath or "")
            except Exception:
                src_disp = str(self._current_source_relpath or "")
            for i, (flat, raw_parent) in enumerate(flat_rows):
                row_obj_ai: dict[str, object] = dict(flat)
                row_obj_ai["Source"] = src_disp
                sk_ai = f"records|{stem}|{i}"
                row_obj_ai["_stable_key"] = sk_ai
                row_obj_ai["_tags"] = set(self._tag_map.get(sk_ai) or set())
                table_rows_ai.append(row_obj_ai)
                stable_to_raw_ai[sk_ai] = raw_parent
            self._current_raw_rows = [r for _, r in flat_rows]
            self._set_table(table_rows=table_rows_ai, cols=cols, stable_to_raw=stable_to_raw_ai)
            return

        # Apply schema-driven view for all stems that exist in the extended schema.
        stem_schema = self._schema_map.get(str(stem)) if isinstance(self._schema_map, dict) else None
        if stem_schema is not None:
            cols = [c.header for c in stem_schema.columns]
            tips = {c.header: c.description for c in stem_schema.columns if c.description}
            tips["Source"] = RECORDS_SOURCE_HEADER_TOOLTIP
            try:
                self.model.setHeaderTooltips(tips)
            except Exception:
                pass

            table_rows: list[dict] = []
            stable_to_raw: dict[str, dict] = {}
            schema_paths = [c.json_path for c in stem_schema.columns]
            try:
                src_disp = os.path.basename(str(self._current_source_relpath or "")) or str(self._current_source_relpath or "")
            except Exception:
                src_disp = str(self._current_source_relpath or "")

            for i, raw in enumerate(rows):
                root = unwrap_singleton_wrapper(raw, schema_paths=schema_paths)
                if stem == "device-token" and isinstance(root, dict):
                    token = str(root.get("token") or "")
                    app_name = str(root.get("clientApplicationName") or "")
                    app_id = str(root.get("clientApplicationId") or "")

                    kind = "UNKNOWN"

                    app_lower = app_name.casefold()
                    if "iphone" in app_lower or "ios" in app_lower or app_id == "129032":
                        kind = "APNS_IOS"
                    elif "android" in app_lower:
                        kind = "FCM_ANDROID"
                    elif "web app" in app_lower or app_id == "3033300":
                        kind = "WEB_PUSH_OR_FCM_WEB"
                    else:
                        # Secondary token-shape hints (fallback only)
                        # - APNS tokens are often ~64 hex chars
                        # - FCM/WebPush tokens are often longer and may contain separators like ':' '-' '_'
                        if re.fullmatch(r"[0-9a-fA-F]{64}", token or ""):
                            kind = "APNS_IOS"
                        elif len(token) >= 100 and any(ch in token for ch in (":", "-", "_")):
                            kind = "WEB_PUSH_OR_FCM_WEB" if "web" in app_lower else "FCM_ANDROID"

                    root = dict(root)
                    root["tokenKind"] = kind
                row_obj: dict[str, object] = {}
                for col in stem_schema.columns:
                    row_obj[col.header] = extract_path_value(root, col.json_path)
                row_obj["Source"] = src_disp
                sk = f"records|{stem}|schema|{i}"
                row_obj["_stable_key"] = sk
                row_obj["_tags"] = set(self._tag_map.get(sk) or set())
                table_rows.append(row_obj)
                stable_to_raw[sk] = raw

            cols2 = cols + (["Source"] if "Source" not in cols else [])
            self._current_raw_rows = rows
            self._set_table(table_rows=table_rows, cols=cols2, stable_to_raw=stable_to_raw)
            return
        self._current_raw_rows = rows

        flat_rows = []
        for r in rows:
            flat = flatten_json(r)
            flat = filter_flattened_for_display(stem, flat, r)
            flat_rows.append(flat)

        def informative(v: str) -> bool:
            if v is None:
                return False
            s = str(v).strip()
            if not s:
                return False
            if s in ("[]", "[ ]", "null", "None"):
                return False
            if s in ("[0 items]", "{0 keys}"):
                return False
            return True

        freq = {}
        for fr in flat_rows:
            for k, v in fr.items():
                if informative(v):
                    freq[k] = freq.get(k, 0) + 1
        cols = sorted(freq.keys(), key=lambda k: (-freq[k], k))[:80]
        # Always include a source indicator column for this record type.
        if "Source" not in cols:
            cols = cols + ["Source"]

        table_rows = []
        for fr in flat_rows:
            row_obj = {c: fr.get(c, "") for c in cols}
            table_rows.append(row_obj)

        # Apply persisted tags and stable keys.
        table_rows2: list[dict] = []
        # Derive a stable, human-friendly source filename for all rows in this stem.
        src_disp = ""
        try:
            src_disp = os.path.basename(str(self._current_source_relpath or "")) or str(self._current_source_relpath or "")
        except Exception:
            src_disp = str(self._current_source_relpath or "")
        for i, fr in enumerate(flat_rows):
            rr = {c: fr.get(c, "") for c in cols}
            rr["Source"] = src_disp
            sk = f"records|{stem}|{i}"
            rr["_stable_key"] = sk
            tags = self._tag_map.get(sk) or set()
            rr["_tags"] = set(tags)
            table_rows2.append(rr)

        stable_to_raw = {str(r.get("_stable_key")): raw for r, raw in zip(table_rows2, rows) if r.get("_stable_key")}
        try:
            self.model.setHeaderTooltips({"Source": RECORDS_SOURCE_HEADER_TOOLTIP})
        except Exception:
            pass
        self._set_table(table_rows=table_rows2, cols=cols, stable_to_raw=stable_to_raw)

    # (message-event specialized UI removed; generic schema view applies everywhere)

    def _apply_filter(self):
        if (self._current_stem or "") == "ad-engagements" and self._records_stack.currentIndex() == 1:
            self._apply_ae_filter()
            return
        text = (self.filter_edit.text() if hasattr(self, "filter_edit") else "") or ""
        q = text.strip().casefold()
        base = list(self._all_table_rows or [])
        if not q:
            rows = list(base)
        else:
            rows = []
            for r in base:
                # Match any visible column (ignore hidden internal fields).
                for c in (self._all_table_cols or []):
                    if c.startswith("_"):
                        continue
                    v = r.get(c, "")
                    if v is None:
                        continue
                    if q in str(v).casefold():
                        rows.append(r)
                        break

        cols = list(self._all_table_cols or [])
        self.model.setRows(rows, cols)
        # Re-apply current sort indicator, if any.
        try:
            hdr = self.table.horizontalHeader()
            sec = hdr.sortIndicatorSection()
            order = hdr.sortIndicatorOrder()
            if 0 <= sec < len(cols):
                self.table.sortByColumn(sec, order)
        except Exception:
            pass

    def _on_row_select(self, *_):
        return

    def _active_records_view(self):
        return self.ae_tree if self._records_stack.currentIndex() == 1 else self.table

    def _active_records_model(self):
        return self.ae_model if self._records_stack.currentIndex() == 1 else self.model

    def _is_ad_engagements_tree(self) -> bool:
        return (self._current_stem or "") == "ad-engagements" and self._records_stack.currentIndex() == 1

    def _primary_model_index(self):
        w = self._active_records_view()
        sm = w.selectionModel() if w else None
        if not sm:
            return None
        ix = sm.currentIndex()
        if ix.isValid():
            return ix
        sel = sm.selectedIndexes()
        return sel[0] if sel else None

    def _primary_row_from_selection(self) -> int | None:
        sm = self.table.selectionModel()
        if not sm:
            return None
        rows = {ix.row() for ix in sm.selectedIndexes()}
        if len(rows) == 1:
            return next(iter(rows))
        idx = self.table.currentIndex()
        if idx.isValid():
            return idx.row()
        return None

    def _copy_selection_as_tsv(self):
        view = self._active_records_view()
        sm = view.selectionModel()
        if not sm or not sm.selectedIndexes():
            return
        model = self._active_records_model()
        by_id: dict[object, dict[int, str]] = {}
        order: list[object] = []
        for ix in sm.selectedIndexes():
            if ix.model() != model:
                continue
            rid = ix.internalId()
            if not rid:
                rid = (-1, ix.row())
            if rid not in by_id:
                by_id[rid] = {}
                order.append(rid)
            by_id[rid][ix.column()] = str(model.data(ix, Qt.DisplayRole) or "")
        ncol = model.columnCount()
        lines = []
        for rid in order:
            colmap = by_id[rid]
            lines.append("\t".join(colmap.get(c, "") for c in range(ncol)))
        QGuiApplication.clipboard().setText("\n".join(lines))

    def _copy_selected_rows_all_columns(self):
        view = self._active_records_view()
        sm = view.selectionModel()
        if not sm:
            return
        model = self._active_records_model()
        cols = list(model._columns)
        if self._is_ad_engagements_tree():
            seen: set[str] = set()
            lines = []
            for ix in sm.selectedIndexes():
                d = self.ae_model.row_dict(ix)
                if not d:
                    continue
                sk = str(d.get("_stable_key") or "")
                if not sk or sk in seen:
                    continue
                seen.add(sk)
                lines.append("\t".join(str(d.get(c, "") or "") for c in cols))
            QGuiApplication.clipboard().setText("\n".join(lines))
            return
        row_set = {ix.row() for ix in sm.selectedIndexes()}
        lines = []
        for r in sorted(row_set):
            obj = self.model.rowObject(r) or {}
            lines.append("\t".join(str(obj.get(c, "") or "") for c in cols))
        QGuiApplication.clipboard().setText("\n".join(lines))

    def _view_full_json(self):
        ix = self._primary_model_index()
        if ix is None or not ix.isValid():
            return
        sk = ix.model().data(ix, STABLE_KEY_ROLE)
        if not sk:
            return
        raw = self._stable_to_raw.get(str(sk))
        if not isinstance(raw, dict):
            return
        txt = json.dumps(raw, indent=2, ensure_ascii=False)
        dlg = _JsonViewDialog("Full JSON record", txt, self)
        dlg.exec_()

    def _copy_source_path(self):
        if self._current_source_relpath:
            QGuiApplication.clipboard().setText(self._current_source_relpath)

    def _records_context_menu(self, view: QWidget, pos: QPoint):
        menu = QMenu(self)
        model = self._active_records_model()
        ix0 = self._primary_model_index()
        tags0: set[str] = set()
        if ix0 is not None and ix0.isValid():
            sk0 = ix0.model().data(ix0, STABLE_KEY_ROLE)
            if sk0:
                tags0 = set(self._tag_map.get(str(sk0)) or set())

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

        act_copy = menu.addAction("Copy selection (plain text, TSV)")
        act_rows = menu.addAction("Copy selected rows (all columns, TSV)")
        act_json = menu.addAction("View full JSON…")
        act_src = menu.addAction("Copy source path")
        menu.addSeparator()
        act_rows_json = menu.addAction("Copy row JSON (primary row)")
        menu.addSeparator()
        act_export_csv = menu.addAction("Export visible table as CSV…")
        act_glossary = menu.addAction("Glossary")
        chosen = menu.exec_(view.viewport().mapToGlobal(pos))
        if not chosen:
            return
        data = chosen.data()
        if isinstance(data, tuple) and data:
            kind = data[0]
            if kind == "tag":
                t = str(data[1])
                sm = view.selectionModel()
                if sm is None:
                    return
                touched_sk: set[str] = set()
                if self._is_ad_engagements_tree():
                    by_sk: dict[str, QModelIndex] = {}
                    for i in sm.selectedIndexes():
                        sk = i.model().data(i, STABLE_KEY_ROLE)
                        if sk:
                            by_sk[str(sk)] = i
                    for sks, i in by_sk.items():
                        cur = set(self._tag_map.get(sks) or set())
                        if t in cur:
                            cur.discard(t)
                        else:
                            cur.add(t)
                        self._tag_map[sks] = cur
                        touched_sk.add(sks)
                        d = self.ae_model.row_dict(i)
                        if d:
                            d["_tags"] = set(cur)
                        try:
                            mw = self.window()
                            mp = list((d or {}).get("_media_paths") or [])
                            if mp and hasattr(mw, "apply_media_tags_from_row"):
                                mw.apply_media_tags_from_row([str(p) for p in mp], set(cur))
                        except Exception:
                            pass
                    if touched_sk:
                        self.ae_model.emit_background_for_stable_keys(touched_sk)
                else:
                    rows = sorted({ix.row() for ix in sm.selectedIndexes()})
                    for r in rows:
                        sk = self.model.data(self.model.index(r, 0), STABLE_KEY_ROLE)
                        if not sk:
                            continue
                        sks = str(sk)
                        touched_sk.add(sks)
                        cur = set(self._tag_map.get(sks) or set())
                        if t in cur:
                            cur.discard(t)
                        else:
                            cur.add(t)
                        self._tag_map[sks] = cur
                        obj = self.model.rowObject(r) or {}
                        obj["_tags"] = set(cur)
                        try:
                            mw = self.window()
                            mp = list(obj.get("_media_paths") or [])
                            if mp and hasattr(mw, "apply_media_tags_from_row"):
                                mw.apply_media_tags_from_row([str(p) for p in mp], set(cur))
                        except Exception:
                            pass
                    if rows:
                        tl = self.model.index(min(rows), 0)
                        br = self.model.index(max(rows), max(0, self.model.columnCount() - 1))
                        self.model.dataChanged.emit(tl, br, [Qt.BackgroundRole])
                view.viewport().update()
                return
            if kind == "border_cell":
                op = str(data[1])
                sm = view.selectionModel()
                if sm is None:
                    return
                selected = sm.selectedIndexes()
                if op == "add":
                    for i in selected:
                        sk = i.model().data(i, STABLE_KEY_ROLE)
                        if sk:
                            self.cell_borders.add((str(sk), i.column()))
                else:
                    for i in selected:
                        sk = i.model().data(i, STABLE_KEY_ROLE)
                        if sk:
                            self.cell_borders.discard((str(sk), i.column()))
                view.viewport().update()
                return
            if kind == "border_rect":
                op = str(data[1])
                if op == "clear":
                    self.selection_borders.clear()
                elif op == "add":
                    sm = view.selectionModel()
                    if sm is None:
                        return
                    selected = sm.selectedIndexes()
                    if not selected:
                        return
                    cells: list[tuple[str, int]] = []
                    if self._is_ad_engagements_tree():
                        for i in selected:
                            sk = i.model().data(i, STABLE_KEY_ROLE)
                            if sk:
                                cells.append((str(sk), i.column()))
                    else:
                        rs = [i.row() for i in selected]
                        cs = [i.column() for i in selected]
                        r0, r1 = min(rs), max(rs)
                        c0, c1 = min(cs), max(cs)
                        for r in range(r0, r1 + 1):
                            if r < 0 or r >= self.model.rowCount():
                                continue
                            sk = self.model.data(self.model.index(r, 0), STABLE_KEY_ROLE)
                            if not sk:
                                continue
                            sks = str(sk)
                            for c in range(c0, c1 + 1):
                                if 0 <= c < self.model.columnCount():
                                    cells.append((sks, c))
                    if cells:
                        self.selection_borders.add(frozenset(cells))
                view.viewport().update()
                return

        if chosen == act_copy:
            self._copy_selection_as_tsv()
        elif chosen == act_rows:
            self._copy_selected_rows_all_columns()
        elif chosen == act_json:
            self._view_full_json()
        elif chosen == act_src:
            self._copy_source_path()
        elif chosen == act_rows_json:
            ix = self._primary_model_index()
            if ix is None or not ix.isValid():
                return
            sk = ix.model().data(ix, STABLE_KEY_ROLE)
            if not sk:
                return
            raw = self._stable_to_raw.get(str(sk))
            if isinstance(raw, dict):
                QGuiApplication.clipboard().setText(json.dumps(raw, indent=2, ensure_ascii=False))
        elif chosen == act_export_csv:
            self._export_visible_csv()
        elif chosen == act_glossary:
            open_production_glossary(self.window())

    def _export_visible_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Records table (CSV)", "", "CSV Files (*.csv)")
        if not path:
            return
        if self._is_ad_engagements_tree():
            cols = [c for c in self.ae_model.columns if not str(c).startswith("_")]
            rows_dfs = self.ae_model.iter_row_dicts_depth_first()
            try:
                import csv

                with open(path, "w", encoding="utf-8", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(cols)
                    for obj in rows_dfs:
                        w.writerow([str(obj.get(c, "") or "") for c in cols])
            except Exception:
                return
            return
        cols = [c for c in (self.model._columns or []) if not str(c).startswith("_")]
        try:
            import csv

            with open(path, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(cols)
                for i in range(self.model.rowCount()):
                    obj = self.model.rowObject(i) or {}
                    w.writerow([str(obj.get(c, "") or "") for c in cols])
        except Exception:
            return

    def navigate_search_doc_idx(self, doc_idx: int) -> None:
        """Best-effort scroll for Records search hits on ad-engagements (grouped tree)."""
        if not self._is_ad_engagements_tree():
            return
        for g, src_i in enumerate(self._ae_group_source_idx or []):
            if int(src_i) == int(doc_idx):
                ix = self.ae_model.index(g, 0, QModelIndex())
                if ix.isValid():
                    try:
                        self.ae_tree.expand(ix)
                    except Exception:
                        pass
                    sm = self.ae_tree.selectionModel()
                    if sm is not None:
                        sm.setCurrentIndex(
                            ix, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows
                        )
                    self.ae_tree.scrollTo(ix)
                return

    def iter_records_row_objects_for_tag_scan(self) -> list[dict]:
        """Flattened row dicts for media-tag sync (includes every engagement event)."""
        if self._is_ad_engagements_tree():
            return list(self.ae_model.iter_row_dicts_depth_first())
        return [self.model.rowObject(i) or {} for i in range(self.model.rowCount())]

    def emit_tag_background_refresh_for_records(self, touched_stable_keys: set[str]) -> None:
        if self._is_ad_engagements_tree():
            self.ae_model.emit_background_for_stable_keys(touched_stable_keys)
            self.ae_tree.viewport().update()
            return
        # table: emit one block (callers often pass one key)
        try:
            for i in range(self.model.rowCount()):
                obj = self.model.rowObject(i)
                if not obj:
                    continue
                sk = str(obj.get("_stable_key") or "")
                if sk in touched_stable_keys:
                    tl = self.model.index(i, 0)
                    br = self.model.index(i, max(0, self.model.columnCount() - 1))
                    self.model.dataChanged.emit(tl, br, [Qt.BackgroundRole])
        except Exception:
            pass
        self.table.viewport().update()

    def export_tag_map(self) -> dict[str, list[str]]:
        return {k: sorted(list(v)) for k, v in self._tag_map.items() if v}

    def import_tag_map(self, m: dict) -> None:
        out: dict[str, set[str]] = {}
        if isinstance(m, dict):
            for k, v in m.items():
                if not k:
                    continue
                if isinstance(v, list):
                    out[str(k)] = {str(x) for x in v if x}
        self._tag_map = out

    def export_border_state(self) -> tuple[list[list], list]:
        cells = [[sk, c] for sk, c in sorted(self.cell_borders)]
        return cells, list(self.selection_borders)

    def import_border_state(self, cell_borders: list, selection_borders: list) -> None:
        self.cell_borders = set()
        if isinstance(cell_borders, list):
            for x in cell_borders:
                try:
                    self.cell_borders.add((str(x[0]), int(x[1])))
                except Exception:
                    pass
        self.selection_borders = set()
        if isinstance(selection_borders, list):
            for region in selection_borders:
                if isinstance(region, list):
                    pairs: list[tuple[str, int]] = []
                    for x in region:
                        try:
                            pairs.append((str(x[0]), int(x[1])))
                        except Exception:
                            pass
                    if pairs:
                        self.selection_borders.add(frozenset(pairs))
