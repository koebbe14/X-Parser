from __future__ import annotations

import os
from dataclasses import dataclass

from PyQt5.QtCore import QDate, QSize, Qt, QTimer
from PyQt5.QtGui import QFont, QIcon
from PyQt5.QtWidgets import (
    QAction,
    QApplication,
    QFileDialog,
    QMenuBar,
    QMainWindow,
    QMessageBox,
    QTabWidget,
    QToolBar,
    QToolButton,
    QWidget,
    QMenu,
    QStyle,
)

from .. import __version__ as PACKAGE_VERSION
from ..app_config import AppConfigStore
from ..ingest import ProductionLoad, cleanup_production_load, load_production
from ..progress_store import ProgressState, load_progress, save_progress
from ..pgp_verify import VerificationSummary, VerifyStatus, verify_production_cleartext_signatures
from ..update_check import begin_update_check
from ..search_index import (
    SearchDocument,
    build_documents_from_datasets,
    build_media_grid_documents,
    build_thread_message_documents,
    build_tweet_timeline_documents,
    build_user_directory_documents,
)
from ..tags import DEFAULT_TAGS
from ..theme import ThemeManager
from ..user_directory import UserEntry, build_user_directory, preferred_handle_evidence_source
from .records_browser import RecordsBrowser
from .review_tab import ALL_CONVERSATIONS_ID, CONVERSATION_COLUMN, DM_TIMELINE_COLUMNS, ReviewTab
from .tweets_tab import TweetsTab
from .search_panel import SearchDialog
from .user_directory_tab import UserDirectoryTab
from .media_tab import MediaTab
from .color_settings_dialog import ColorSettingsDialog
from .keyword_manager import KeywordManagerDialog, decode_keyword_lists, highlight_specs_from_settings, save_keyword_lists, search_keyword_terms_from_settings
from .export_options_dialog import ExportOptionsDialog
from .export_report import perform_export
from .filter_dialog import FilterDialog
from .help_dialog import HelpDialog, HelpShortcutsDialog
from .glossary_dialog import open_production_glossary
from .stats_dialog import StatsDialog
from .tweet_timeline import (
    TWEET_TIMELINE_COLUMNS,
    normalize_tweet_wrapper,
    row_calendar_datetime,
    row_sort_key,
)
from .config_dialog import ConfigurationDialog
from .tag_hotkey_manager import TagHotkeyManagerDialog
from .threads_search_dialog import open_threads_search as run_threads_search_dialog
from .qt_chrome import (
    message_critical,
    message_information,
    strip_window_context_help,
)


def _toolbar_standard_icon(widget: QWidget, *qstyle_enum_names: str) -> QIcon:
    """Use the first QStyle.StandardPixmap name that exists; PyQt5/Qt builds vary."""
    sty = widget.style()
    for name in qstyle_enum_names:
        sp = getattr(QStyle, name, None)
        if sp is not None:
            icon = sty.standardIcon(sp)
            if not icon.isNull():
                return icon
    return QIcon()


def _toolbar_svg_icon(svg_filename: str) -> QIcon:
    """Load an SVG icon from x_parser/icons/."""
    here = os.path.dirname(__file__)
    path = os.path.normpath(os.path.join(here, "..", "icons", svg_filename))
    if os.path.isfile(path):
        return QIcon(path)
    return QIcon()


_TAG_CONFIG_SENTINEL = object()


@dataclass
class AppState:
    production_path: str | None = None
    production: ProductionLoad | None = None
    verification: VerificationSummary | None = None
    user_directory: dict | None = None
    search_docs: list[SearchDocument] | None = None
    show_empty: bool = False


class XParserMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("X Parser")
        self.resize(1500, 900)

        self.settings = AppConfigStore.load()
        self.dark_mode = False
        self.theme_manager = ThemeManager(self.dark_mode)
        self._load_theme_settings()

        self.state = AppState()
        self.keyword_list: list[str] = []
        self.keyword_whole_word: bool = False
        self.tag_hotkeys: dict[str, str] = {
            "CSAM": "Ctrl+1",
            "Evidence": "Ctrl+2",
            "Of Interest": "Ctrl+3",
            "Child Notable/Age Difficult": "Ctrl+4",
        }

        self.tabs = QTabWidget()
        self.tabs.setObjectName("xparser_main_tabs")
        try:
            self.tabs.tabBar().setObjectName("xparser_main_tab_bar")
        except Exception:
            pass
        self.setCentralWidget(self.tabs)

        self.review = ReviewTab(table_settings=self.settings)
        self.tweets = TweetsTab()
        self._apply_saved_tag_config()

        self.records = RecordsBrowser()
        self.media = MediaTab()
        self.users = UserDirectoryTab()
        self.tabs.addTab(self.review, "Threads")
        self.tabs.addTab(self.tweets, "Tweets")
        self.tabs.addTab(self.records, "Records")
        self.tabs.addTab(self.media, "Media")
        self.tabs.addTab(self.users, "Users")

        self._build_toolbar()
        self._build_menu()
        self.apply_theme()
        self._apply_review_keywords()

        # Table preferences (columns/order/widths)
        try:
            from .table_prefs import (
                attach_table_prefs_by_name,
                load_table_prefs_by_name,
            )

            attach_table_prefs_by_name(self.settings, "review_table", self.review.table)
            load_table_prefs_by_name(self.settings, "review_table", self.review.table)
            attach_table_prefs_by_name(self.settings, "records_table", self.records.table)
            load_table_prefs_by_name(self.settings, "records_table", self.records.table)
            attach_table_prefs_by_name(self.settings, "users_directory_table", self.users.table)
            load_table_prefs_by_name(self.settings, "users_directory_table", self.users.table)
            attach_table_prefs_by_name(self.settings, "tweets_table", self.tweets.table)
            load_table_prefs_by_name(self.settings, "tweets_table", self.tweets.table)
        except Exception:
            pass

        self.statusBar().showMessage("Ready. Load a production ZIP.")

        # Background update check against GitHub Releases (silent if current or unreachable).
        QTimer.singleShot(4500, self._silent_update_check_on_startup)

    def _silent_update_check_on_startup(self) -> None:
        begin_update_check(self, silent=True, current_version=PACKAGE_VERSION)

    def check_for_updates_manual(self) -> None:
        begin_update_check(self, silent=False, current_version=PACKAGE_VERSION)

    def _apply_saved_tag_config(self) -> None:
        base_colors = {t.name: t.color_hex for t in DEFAULT_TAGS}
        hk = self.settings.value("tag_hotkeys", _TAG_CONFIG_SENTINEL)
        if hk is not _TAG_CONFIG_SENTINEL and isinstance(hk, dict):
            self.tag_hotkeys = {str(k): str(v) for k, v in hk.items()}
        tc = self.settings.value("tag_colors", _TAG_CONFIG_SENTINEL)
        if tc is not _TAG_CONFIG_SENTINEL and isinstance(tc, dict) and tc:
            merged = dict(base_colors)
            merged.update({str(k): str(v) for k, v in tc.items()})
            self.review.tag_colors = merged
            self.tweets.tag_colors = dict(merged)

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.settings.sync()
        except Exception:
            pass
        super().closeEvent(event)

    def _apply_review_keywords(self):
        specs = highlight_specs_from_settings(self.settings)
        self.review.keyword_specs = specs
        self.tweets.keyword_specs = specs
        self.records.keyword_specs = specs
        self.media.keyword_specs = specs
        self.users.keyword_specs = specs
        self.keyword_list = [k for k, _ in specs]
        self.review.keywords = list(self.keyword_list)
        self.tweets.keywords = list(self.keyword_list)
        self.keyword_whole_word = False
        self.review.keyword_whole_word = False
        self.tweets.keyword_whole_word = False

    def _build_menu(self):
        menubar = self.menuBar()
        file_menu = menubar.addMenu("File")
        help_menu = menubar.addMenu("Help")

        open_zip = QAction("Load Records", self)
        open_zip.triggered.connect(self.open_production_zip)
        file_menu.addAction(open_zip)

        self.act_show_empty = QAction("Show empty record types", self)
        self.act_show_empty.setCheckable(True)
        self.act_show_empty.setChecked(self.state.show_empty)
        self.act_show_empty.toggled.connect(self._toggle_show_empty)
        file_menu.addAction(self.act_show_empty)

        cfg_action = QAction("Configuration", self)
        cfg_action.triggered.connect(self.show_configuration)
        file_menu.addAction(cfg_action)

        file_menu.addSeparator()

        act_tagged = QAction("View Tagged", self)
        act_tagged.triggered.connect(self._open_all_tagged_messages)
        file_menu.addAction(act_tagged)

        act_keywords = QAction("Manage Keywords", self)
        act_keywords.triggered.connect(self.manage_keywords)
        file_menu.addAction(act_keywords)

        act_filters = QAction("Filters", self)
        act_filters.triggered.connect(self.open_filters)
        file_menu.addAction(act_filters)

        act_search = QAction("Search", self)
        act_search.triggered.connect(self.open_search)
        file_menu.addAction(act_search)

        file_menu.addSeparator()

        file_menu.addAction(self.blur_action)

        file_menu.addSeparator()

        act_save_progress = QAction("Save Progress", self)
        act_save_progress.triggered.connect(self.save_progress_dialog)
        file_menu.addAction(act_save_progress)

        act_load_progress = QAction("Load Progress", self)
        act_load_progress.triggered.connect(self.load_progress_dialog)
        file_menu.addAction(act_load_progress)

        act_export = QAction("Export", self)
        act_export.triggered.connect(self.export_dialog)
        file_menu.addAction(act_export)

        act_notes = QAction("Notes", self)
        act_notes.triggered.connect(self.view_all_notes)
        file_menu.addAction(act_notes)

        act_stats = QAction("Stats", self)
        act_stats.triggered.connect(self.show_stats)
        file_menu.addAction(act_stats)

        file_menu.addSeparator()

        toggle_dark = QAction("Toggle Dark Mode", self)
        toggle_dark.triggered.connect(self.toggle_dark_mode)
        file_menu.addAction(toggle_dark)

        colors = QAction("Color Settings", self)
        colors.triggered.connect(self.show_color_settings)
        file_menu.addAction(colors)

        user_guide_action = QAction("User Guide", self)
        user_guide_action.triggered.connect(self.show_help)
        help_menu.addAction(user_guide_action)

        shortcuts_action = QAction("Keyboard Shortcuts", self)
        shortcuts_action.triggered.connect(self.show_help_shortcuts)
        help_menu.addAction(shortcuts_action)

        glossary_action = QAction("Glossary", self)
        glossary_action.triggered.connect(self.show_production_glossary)
        help_menu.addAction(glossary_action)

        check_updates_action = QAction("Check for updates", self)
        check_updates_action.triggered.connect(self.check_for_updates_manual)
        help_menu.addAction(check_updates_action)

        help_menu.addSeparator()

        about_action = QAction("About", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

        license_action = QAction("License", self)
        license_action.triggered.connect(self.show_license)
        help_menu.addAction(license_action)

    def show_configuration(self):
        ConfigurationDialog(parent=self).exec_()

    def show_help(self):
        HelpDialog(parent=self).exec_()

    def show_help_shortcuts(self):
        HelpShortcutsDialog(parent=self).exec_()

    def show_about(self):
        from .about_license_dialogs import AboutDialog
        AboutDialog(parent=self).exec_()

    def show_license(self):
        from .about_license_dialogs import LicenseDialog
        LicenseDialog(parent=self).exec_()

    def show_production_glossary(self):
        open_production_glossary(self)

    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        tb.setIconSize(QSize(28, 28))
        tb.setStyleSheet(
            "QToolBar { spacing: 2px; padding: 2px; }"
            "QToolButton { border: 1px solid #b0b0b0; border-radius: 3px;"
            "  padding: 4px 8px; margin: 1px; background: #f5f5f5; }"
            "QToolButton:hover { background: #e0e7ff; border-color: #7c7cff; }"
            "QToolButton:pressed { background: #c7d2fe; }"
        )
        self.addToolBar(tb)

        open_action = QAction(self)
        open_action.setIcon(_toolbar_svg_icon("load_records.svg"))
        open_action.setText("Open ZIP")
        open_action.setToolTip("Load Records")
        open_action.triggered.connect(self.open_production_zip)
        tb.addAction(open_action)

        search_action = QAction(self)
        search_action.setIcon(_toolbar_svg_icon("search.svg"))
        search_action.setText("Search")
        search_action.setToolTip("Search")
        search_action.triggered.connect(self.open_search)
        tb.addAction(search_action)

        filters_action = QAction(self)
        filters_action.setIcon(_toolbar_svg_icon("filters.svg"))
        filters_action.setText("Filters")
        filters_action.setToolTip("Filters")
        filters_action.triggered.connect(self.open_filters)
        tb.addAction(filters_action)

        tags_action = QAction(self)
        tags_action.setIcon(_toolbar_svg_icon("view_tagged_messages.svg"))
        tags_action.setText("Tags")
        tags_action.setToolTip("View Tagged")
        tags_action.triggered.connect(self._open_all_tagged_messages)
        tb.addAction(tags_action)

        keywords_action = QAction(self)
        keywords_action.setIcon(_toolbar_svg_icon("manage_keywords.svg"))
        keywords_action.setText("Keywords")
        keywords_action.setToolTip("Manage Keywords")
        keywords_action.triggered.connect(self.manage_keywords)
        tb.addAction(keywords_action)

        # Progress menu
        self.progress_btn = QToolButton()
        self.progress_btn.setIcon(_toolbar_svg_icon("save_load_progress.svg"))
        self.progress_btn.setIconSize(QSize(28, 28))
        self.progress_btn.setText("Progress")
        self.progress_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.progress_btn.setToolTip("Save/Load Progress")
        self.progress_btn.setPopupMode(QToolButton.InstantPopup)
        prog_menu = QMenu(self)
        save_act = prog_menu.addAction("Save Progress")
        save_act.triggered.connect(self.save_progress_dialog)
        load_act = prog_menu.addAction("Load Progress")
        load_act.triggered.connect(self.load_progress_dialog)
        self.progress_btn.setMenu(prog_menu)
        tb.addWidget(self.progress_btn)

        export_action = QAction(self)
        export_action.setIcon(_toolbar_svg_icon("export.svg"))
        export_action.setText("Export")
        export_action.setToolTip("Export")
        export_action.triggered.connect(self.export_dialog)
        tb.addAction(export_action)

        notes_action = QAction(self)
        notes_action.setIcon(_toolbar_svg_icon("notes.svg"))
        notes_action.setText("Notes")
        notes_action.setToolTip("Notes")
        notes_action.triggered.connect(self.view_all_notes)
        tb.addAction(notes_action)

        self.blur_action = QAction(self)
        self.blur_action.setText("Blur Media: Off")
        self.blur_action.setIcon(_toolbar_svg_icon("toggle_blurred_media.svg"))
        self.blur_action.setToolTip("Toggle Media Blur")
        self.blur_action.triggered.connect(self._toggle_blur_all)
        tb.addAction(self.blur_action)

        stats_action = QAction(self)
        stats_action.setIcon(_toolbar_svg_icon("stats.svg"))
        stats_action.setText("Stats")
        stats_action.setToolTip("Stats")
        stats_action.triggered.connect(self.show_stats)
        tb.addAction(stats_action)

    def _toggle_blur_all(self):
        self.review.blur_all = not getattr(self.review, "blur_all", False)
        self.tweets.blur_all = self.review.blur_all
        on = self.review.blur_all
        self.blur_action.setText("Blur Media: On" if on else "Blur Media: Off")
        self.blur_action.setToolTip("Toggle Media Blur")
        self.review.table.viewport().update()
        self.tweets.table.viewport().update()
        try:
            self.media.table.viewport().update()
        except Exception:
            pass

    def toggle_blurred_media_path(self, path: str) -> None:
        """Per-file blur toggle; keeps Threads and Tweets thumb caches in sync."""
        p = str(path or "").strip()
        if not p:
            return
        if p in self.review.blurred_media_paths:
            self.review.blurred_media_paths.discard(p)
            self.tweets.blurred_media_paths.discard(p)
        else:
            self.review.blurred_media_paths.add(p)
            self.tweets.blurred_media_paths.add(p)
        self.review._media_delegate.invalidate_thumbnail_cache_for_paths(p)
        self.tweets._media_delegate.invalidate_thumbnail_cache_for_paths(p)
        self.review.table.viewport().update()
        self.tweets.table.viewport().update()
        try:
            self.media.table.viewport().update()
        except Exception:
            pass

    def apply_media_tags_from_row(self, media_paths: list[str], tags: set[str]) -> None:
        """Row -> media sync: union tags onto each media file path."""
        if not media_paths or not hasattr(self, "media"):
            return
        for p in media_paths:
            p2 = str(p or "").strip()
            if not p2:
                continue
            cur = self.media.media_tags_for_path(p2)
            merged = set(cur) | set(tags)
            self.media.set_media_tags(p2, merged)

    def apply_media_tag_to_referencing_rows(self, media_path: str, tag: str, *, add: bool) -> None:
        """Media -> rows sync: apply tag to any visible row referencing this media file."""
        p = str(media_path or "").strip()
        if not p or not tag:
            return
        pk = MediaTab._media_path_key(p)

        def row_refs_media(paths) -> bool:
            if not paths:
                return False
            pl = paths if isinstance(paths, (list, tuple)) else [paths]
            for x in pl:
                if MediaTab._media_path_key(str(x)) == pk:
                    return True
            return False

        def apply_to(tab_obj, table, model):
            try:
                rc = model.rowCount()
            except Exception:
                return
            for r in range(rc):
                obj = model.rowObject(r) or {}
                paths = obj.get("_media_paths") or []
                if not row_refs_media(paths):
                    continue
                tg = obj.get("_tags") or set()
                if isinstance(tg, list):
                    tg = set(tg)
                tg = set(tg)
                if add:
                    tg.add(tag)
                else:
                    tg.discard(tag)
                obj["_tags"] = tg
                if hasattr(tab_obj, "_persist_tags_for_obj"):
                    try:
                        tab_obj._persist_tags_for_obj(obj)
                    except Exception:
                        pass
                try:
                    tl = model.index(r, 0)
                    br = model.index(r, max(0, model.columnCount() - 1))
                    model.dataChanged.emit(tl, br, [Qt.BackgroundRole])
                except Exception:
                    pass
            try:
                table.viewport().update()
            except Exception:
                pass

        apply_to(self.review, self.review.table, self.review.model)
        apply_to(self.tweets, self.tweets.table, self.tweets.model)

        # Records: table or ad-engagements tree (one row object per engagement event).
        def apply_to_records() -> None:
            objs = self.records.iter_records_row_objects_for_tag_scan()
            touched_sk: set[str] = set()
            for obj in objs:
                paths = obj.get("_media_paths") or []
                if not row_refs_media(paths):
                    continue
                tg = obj.get("_tags") or set()
                if isinstance(tg, list):
                    tg = set(tg)
                tg = set(tg)
                if add:
                    tg.add(tag)
                else:
                    tg.discard(tag)
                obj["_tags"] = tg
                sk = str(obj.get("_stable_key") or "")
                if sk:
                    touched_sk.add(sk)
                if hasattr(self.records, "_persist_tags_for_obj"):
                    try:
                        self.records._persist_tags_for_obj(obj)
                    except Exception:
                        pass
            if touched_sk:
                self.records.emit_tag_background_refresh_for_records(touched_sk)
            try:
                self.records.table.viewport().update()
                self.records.ae_tree.viewport().update()
            except Exception:
                pass

        apply_to_records()

    def _toggle_tagged_only(self):
        self.review.show_tagged_only = not getattr(self.review, "show_tagged_only", False)
        self.tweets.show_tagged_only = self.review.show_tagged_only
        self.statusBar().showMessage(f"Tagged-only: {'On' if self.review.show_tagged_only else 'Off'}", 2000)
        # refresh current conversation
        self.review.refresh_current_conversation()
        self.tweets._refresh_table()

    def _open_all_tagged_messages(self):
        from .tagged_items_dialog import TaggedItemsDialog

        TaggedItemsDialog(main_window=self, parent=self).exec_()

    def open_threads_search(self):
        run_threads_search_dialog(
            self, self.review, self.settings, on_navigate=self.navigate_from_dm_row
        )

    def _show_hotkeys_help(self):
        self.show_help_shortcuts()

    def keyPressEvent(self, event):  # noqa: N802
        # Tag hotkeys parity (configurable)
        try:
            seq = event.modifiers() | event.key()
        except Exception:
            seq = None
        from PyQt5.QtGui import QKeySequence

        if seq is not None:
            pressed = QKeySequence(seq).toString()
            for tag, hk in (self.tag_hotkeys or {}).items():
                if hk == pressed:
                    if self.tabs.currentWidget() is self.tweets:
                        self.tweets.toggle_tag_on_selected(tag)
                    else:
                        self.review.toggle_tag_on_selected(tag)
                    event.accept()
                    return
        super().keyPressEvent(event)

    def save_progress_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Progress", "", "JSON Files (*.json)")
        if not path:
            return
        cc = self.theme_manager.get_custom_colors()
        cells, regions = self.review.export_border_state()
        st = ProgressState(
            dark_mode=self.dark_mode,
            custom_colors_light=cc["light"],
            custom_colors_dark=cc["dark"],
            blur_all=bool(getattr(self.review, "blur_all", False)),
            blurred_media_paths=sorted(list(getattr(self.review, "blurred_media_paths", set()))),
            show_empty_record_types=bool(self.state.show_empty),
            keyword_list=list(self.keyword_list),
            keyword_whole_word=bool(self.keyword_whole_word),
            reviewed_conversations=sorted(list(getattr(self.review, "reviewed_conversations", set()))),
            conversation_notes=dict(getattr(self.review, "conversation_notes", {})),
            tweet_notes=dict(getattr(self.tweets, "tweet_notes", {})),
            tagged_messages=self.review.export_tag_map(),
            cell_borders=cells,
            selection_borders=regions,
            tag_hotkeys=dict(self.tag_hotkeys),
            tag_colors=dict(getattr(self.review, "tag_colors", {})),
            records_tagged_rows=self.records.export_tag_map(),
            records_cell_borders=self.records.export_border_state()[0],
            records_selection_borders=self.records.export_border_state()[1],
            media_tagged_paths=self.media.export_media_tag_map(),
        )
        save_progress(path, st)
        self.statusBar().showMessage("Progress saved.", 2000)

    def load_progress_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load Progress", "", "JSON Files (*.json)")
        if not path:
            return
        st = load_progress(path)
        self.dark_mode = st.dark_mode
        self.theme_manager = ThemeManager(self.dark_mode)
        self.theme_manager.load_custom_colors(light=st.custom_colors_light, dark=st.custom_colors_dark)
        self.refresh_theme()
        self.review.blur_all = st.blur_all
        self.tweets.blur_all = st.blur_all
        self.review.blurred_media_paths = set(st.blurred_media_paths)
        self.tweets.blurred_media_paths = set(st.blurred_media_paths)
        on = st.blur_all
        self.blur_action.setText("Blur Media: On" if on else "Blur Media: Off")
        self.blur_action.setToolTip("Toggle Media Blur")
        self.state.show_empty = st.show_empty_record_types
        self.act_show_empty.setChecked(self.state.show_empty)
        self.keyword_list = list(st.keyword_list or [])
        self.keyword_whole_word = bool(st.keyword_whole_word)
        if self.keyword_list:
            lists = decode_keyword_lists(self.settings)
            lists["Default"] = {"whole_word": self.keyword_whole_word, "keywords": list(self.keyword_list)}
            save_keyword_lists(self.settings, lists)
        self._apply_review_keywords()
        self.review.reviewed_conversations = set(st.reviewed_conversations or [])
        self.review.conversation_notes = dict(st.conversation_notes or {})
        self.tweets.tweet_notes = dict(getattr(st, "tweet_notes", None) or {})
        self.review.import_tag_map(st.tagged_messages)
        self.review.import_border_state(st.cell_borders, st.selection_borders)
        self.records.import_tag_map(getattr(st, "records_tagged_rows", {}) or {})
        self.records.import_border_state(
            getattr(st, "records_cell_borders", []) or [],
            getattr(st, "records_selection_borders", []) or [],
        )
        try:
            self.media.import_media_tag_map(getattr(st, "media_tagged_paths", {}) or {})
        except Exception:
            pass
        if st.tag_hotkeys:
            self.tag_hotkeys = dict(st.tag_hotkeys)
            self.settings.setValue("tag_hotkeys", dict(self.tag_hotkeys))
        if st.tag_colors:
            self.review.tag_colors = dict(st.tag_colors)
            self.tweets.tag_colors = dict(st.tag_colors)
            self.settings.setValue("tag_colors", dict(self.review.tag_colors))
            # Keep Records tab tags menu in sync.
            self.records.tag_colors = dict(st.tag_colors)
        self._refresh_views()
        self.statusBar().showMessage("Progress loaded.", 2000)

    def manage_keywords(self):
        dlg = KeywordManagerDialog(settings=self.settings, parent=self)
        if dlg.exec_() == dlg.Accepted:
            self._apply_review_keywords()
            self.review.refresh_current_conversation()
        self.tweets._refresh_table()

    def manage_tags_hotkeys(self):
        dlg = TagHotkeyManagerDialog(
            tag_colors=self.review.tag_colors,
            hotkeys=self.tag_hotkeys,
            parent=self,
            on_tag_renamed=self._migrate_tag_rename,
        )
        if dlg.exec_() == dlg.Accepted:
            colors, hotkeys = dlg.get_data()
            self.review.tag_colors = colors
            self.tweets.tag_colors = colors
            self.tag_hotkeys = hotkeys
            self.settings.setValue("tag_hotkeys", dict(self.tag_hotkeys))
            self.settings.setValue("tag_colors", dict(self.review.tag_colors))
            self.review.table.viewport().update()
            self.tweets.table.viewport().update()

    def _migrate_tag_rename(self, old: str, new: str) -> None:
        for s in self.review._tag_map.values():
            if old in s:
                s.discard(old)
                s.add(new)
        for k in list(self.review._tag_map.keys()):
            if not self.review._tag_map[k]:
                self.review._tag_map.pop(k, None)
        for r in range(self.review.model.rowCount()):
            obj = self.review.model.rowObject(r) or {}
            tg = obj.get("_tags") or set()
            if isinstance(tg, list):
                tg = set(tg)
            if old in tg:
                tg = set(tg)
                tg.discard(old)
                tg.add(new)
                obj["_tags"] = tg
        for r in range(self.tweets.model.rowCount()):
            obj = self.tweets.model.rowObject(r) or {}
            tg = obj.get("_tags") or set()
            if isinstance(tg, list):
                tg = set(tg)
            if old in tg:
                tg = set(tg)
                tg.discard(old)
                tg.add(new)
                obj["_tags"] = tg
        self.review.refresh_current_conversation()
        self.tweets._refresh_table()

    def _merged_message_filter_bounds(self) -> tuple[QDate | None, QDate | None]:
        """Union date range across Threads and Tweets for the shared filter dialog."""
        date_mins: list[QDate] = []
        date_maxs: list[QDate] = []
        for d0, d1 in (self.review.message_timestamp_bounds(), self.tweets.message_timestamp_bounds()):
            if d0 is not None:
                date_mins.append(d0)
            if d1 is not None:
                date_maxs.append(d1)
        if not date_mins or not date_maxs:
            return None, None
        lo = min(date_mins, key=lambda q: q.toPyDate())
        hi = max(date_maxs, key=lambda q: q.toPyDate())
        return lo, hi

    def open_filters(self):
        d0, d1 = self._merged_message_filter_bounds()
        senders = sorted(set(self.review.unique_sender_labels()) | set(self.tweets.unique_sender_labels()))
        dlg = FilterDialog(
            self.review.filters,
            unique_senders=senders,
            parent=self,
            data_date_min=d0,
            data_date_max=d1,
        )
        if dlg.exec_() == dlg.Accepted:
            f = dlg.get_filters()
            self.review.set_filters(f)
            self.tweets.set_filters(f)

    def view_all_notes(self):
        from .notes_dialogs import ViewNotesDialog

        dlg = ViewNotesDialog(
            conversation_notes=getattr(self.review, "conversation_notes", {}),
            tweet_notes=getattr(self.tweets, "tweet_notes", {}),
            parent=self,
        )
        dlg.exec_()

    def navigate_from_dm_row(self, row: dict) -> None:
        self.tabs.setCurrentWidget(self.review)
        cid = str(row.get(CONVERSATION_COLUMN) or row.get("_conv_id") or "").strip()
        if not cid or cid == ALL_CONVERSATIONS_ID:
            return
        idx = self.review.conv_selector.findData(cid)
        if idx >= 0:
            self.review.conv_selector.setCurrentIndex(idx)

    def show_stats(self):
        if not self.state.production:
            message_information(self, "Stats", "Load a production first.")
            return
        prod = self.state.production
        n_conv = sum(1 for k in self.review._conversations.keys() if k)
        n_dm = sum(len(v) for v in self.review._conversations.values())
        n_tweets = len(getattr(self.tweets, "_tweet_items", []) or [])
        tagged_dm = len(getattr(self.review, "_tag_map", {}) or {})
        tag_count_table = 0
        for r in range(self.review.model.rowCount()):
            if (self.review.model.rowObject(r) or {}).get("_tags"):
                tag_count_table += 1
        for r in range(self.tweets.model.rowCount()):
            if (self.tweets.model.rowObject(r) or {}).get("_tags"):
                tag_count_table += 1
        ver = self.state.verification
        if ver is None:
            ver_line = "Not run"
        else:
            bad = sum(1 for x in ver.results if x.status in (VerifyStatus.INVALID, VerifyStatus.ERROR))
            total = len(ver.results)
            ver_line = f"{total - bad} of {total} files OK" if total else "No signed files"
        media_ix = getattr(prod, "media_index", None)
        n_media_keys = len(media_ix.by_kind_and_parent) if media_ix else 0
        n_reviewed = len(getattr(self.review, "reviewed_conversations", set()))
        n_notes = len(getattr(self.review, "conversation_notes", {})) + len(
            getattr(self.tweets, "tweet_notes", {}) or {}
        )

        prod_name = "—"
        if self.state.production_path:
            prod_name = os.path.basename(self.state.production_path) or "—"

        all_text = (
            f"Production filename:\n{prod_name}\n\n"
            f"DM conversations: {n_conv}\n"
            f"Direct messages: {n_dm}\n"
            f"Tweets: {n_tweets}\n"
            f"Media files: {n_media_keys}\n\n"
            f"Tagged messages (thread tag map size): {tagged_dm}\n"
            f"Tagged rows visible now (current Threads + Tweets tables): {tag_count_table}\n"
            f"Conversations marked reviewed: {n_reviewed}\n"
            f"Thread + tweet notes (total keys): {n_notes}\n\n"
            f"PGP verification: {ver_line}"
        )

        idx = self.review.conv_selector.currentIndex()
        conv_id = self.review.conv_selector.itemData(idx) if idx >= 0 else None
        if not conv_id or conv_id == ALL_CONVERSATIONS_ID:
            thread_text = (
                "Select a single conversation in the Threads tab (not “All conversations”) "
                "to see message counts and date span for that thread."
            )
        else:
            items = self.review._conversations.get(conv_id, []) or []
            n_msg = len(items)
            tagged_in_thread = 0
            dates: list = []
            for raw in items:
                try:
                    r = self.review._normalize_row(raw)
                except Exception:
                    continue
                if self.review._effective_tags(r):
                    tagged_in_thread += 1
                dt = row_calendar_datetime(r)
                if dt is not None:
                    dates.append(dt)
            span = "—"
            if dates:
                span = f"{min(dates).date()} … {max(dates).date()}"
            note = str(self.review.conversation_notes.get(str(conv_id), "") or "").strip()
            note_line = "Conversation note: present." if note else "Conversation note: none."
            thread_text = (
                f"Conversation ID:\n{conv_id}\n\n"
                f"Messages in this thread: {n_msg}\n"
                f"Messages with any tag: {tagged_in_thread}\n"
                f"Date span (best effort): {span}\n"
                f"{note_line}"
            )

        tagged_tw = sum(
            1
            for r in range(self.tweets.model.rowCount())
            if (self.tweets.model.rowObject(r) or {}).get("_tags")
        )
        d0, d1 = self.tweets.message_timestamp_bounds()
        span_tw = "—"
        if d0 is not None and d1 is not None:
            span_tw = f"{d0.toString('MM-dd-yy')} … {d1.toString('MM-dd-yy')}"
        tweets_text = (
            f"Tweets loaded: {n_tweets}\n"
            f"Tagged rows in the current Tweets table: {tagged_tw}\n"
            f"Date span (best effort): {span_tw}"
        )

        StatsDialog(parent=self, all_text=all_text, thread_text=thread_text, tweets_text=tweets_text).exec_()

    def export_dialog(self):
        if not self.state.production:
            message_information(self, "Export", "Load a production first.")
            return
        w = self.tabs.currentWidget()
        tab_map = {
            id(self.review): "threads",
            id(self.tweets): "tweets",
            id(self.records): "records",
            id(self.media): "media",
            id(self.users): "users",
        }
        pre_select = tab_map.get(id(w), "threads")
        dlg = ExportOptionsDialog(
            self,
            pre_select=pre_select,
            conversation_info=self.review.conversation_info(),
            available_stems=self.records.available_stems(),
        )
        if dlg.exec_() != dlg.Accepted:
            return
        perform_export(
            parent_window=self,
            options=dlg.get_options(),
            review=self.review,
            tweets_tab=self.tweets,
            records_browser=self.records,
            media_tab=self.media,
            users_tab=self.users,
            tag_colors=self.review.tag_colors,
            theme_manager=self.theme_manager,
        )
        self.statusBar().showMessage("Export finished.", 3000)

    def _load_theme_settings(self):
        self.dark_mode = bool(self.settings.value("dark_mode", False, type=bool))
        self.theme_manager = ThemeManager(self.dark_mode)
        # custom colors
        light = self.settings.value("custom_colors_light", {}, type=dict)
        dark = self.settings.value("custom_colors_dark", {}, type=dict)
        if isinstance(light, dict) and isinstance(dark, dict):
            self.theme_manager.load_custom_colors(light=light, dark=dark)

    def _save_theme_settings(self):
        self.settings.setValue("dark_mode", self.dark_mode)
        cc = self.theme_manager.get_custom_colors()
        self.settings.setValue("custom_colors_light", cc["light"])
        self.settings.setValue("custom_colors_dark", cc["dark"])

    def _apply_main_tab_bar_font(self) -> None:
        """Bold tab titles; point size aligns with ``theme`` QTabBar::tab ``font-size``."""
        bar = self.tabs.tabBar()
        f = QFont(bar.font())
        f.setBold(True)
        if f.pointSizeF() > 0:
            f.setPointSizeF(26.0)
        elif f.pointSize() > 0:
            f.setPointSize(26)
        else:
            f.setPointSize(26)
        bar.setFont(f)

    def apply_theme(self):
        self.setStyleSheet(self.theme_manager.get_stylesheet())
        # ensure tabs inherit styles
        for w in QApplication.topLevelWidgets():
            if w is self:
                continue
        self.repaint()
        if hasattr(self, "review") and hasattr(self.review, "apply_timeline_selection_style"):
            self.review.apply_timeline_selection_style()
        if hasattr(self, "records") and hasattr(self.records, "apply_records_chrome_theme"):
            self.records.apply_records_chrome_theme()
        if hasattr(self, "users") and hasattr(self.users, "apply_users_table_chrome"):
            self.users.apply_users_table_chrome()
        self._apply_main_tab_bar_font()

    def refresh_theme(self):
        self.apply_theme()
        # refresh open dialogs
        for w in QApplication.topLevelWidgets():
            if w is self:
                continue
            if hasattr(w, "setStyleSheet"):
                try:
                    w.setStyleSheet(self.theme_manager.get_dialog_stylesheet())
                    w.update()
                except Exception:
                    pass
        self._save_theme_settings()

    def toggle_dark_mode(self):
        cc = self.theme_manager.get_custom_colors()
        self.dark_mode = not self.dark_mode
        self.theme_manager = ThemeManager(self.dark_mode)
        self.theme_manager.load_custom_colors(light=cc["light"], dark=cc["dark"])
        self.refresh_theme()

    def show_color_settings(self):
        dlg = ColorSettingsDialog(self)
        dlg.exec_()

    def _toggle_show_empty(self, checked: bool):
        self.state.show_empty = checked
        if self.state.production:
            self._refresh_views()

    def open_production_zip(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select production ZIP",
            "",
            "ZIP Files (*.zip);;All Files (*.*)",
        )
        if path:
            self.load_production_path(path)

    def open_production(self):
        """Legacy alias for opening a production ZIP."""
        self.open_production_zip()

    def load_production_path(self, path: str):
        # Cleanup prior load
        if self.state.production:
            cleanup_production_load(self.state.production)
        self.state = AppState(production_path=path, show_empty=self.state.show_empty)

        self.statusBar().showMessage("Loading production…")
        QApplication.processEvents()

        try:
            prod = load_production(path)
        except Exception as e:
            message_critical(self, "Load production", str(e))
            self.statusBar().showMessage("Failed to load production.")
            return

        self.state.production = prod

        # Verification required workflow
        self.statusBar().showMessage("Verifying PGP signatures…")
        QApplication.processEvents()
        ver = verify_production_cleartext_signatures(production_root=prod.root_dir)
        self.state.verification = ver
        self._present_verification_results(ver)

        # Build user directory + search docs
        self.statusBar().showMessage("Building user directory and search index…")
        QApplication.processEvents()
        self.state.user_directory = build_user_directory(prod.datasets)

        self._refresh_views()
        self.statusBar().showMessage(f"Loaded: {os.path.basename(path)}")

    def _refresh_views(self):
        prod = self.state.production
        if not prod:
            return
        self.records.setData(
            datasets=prod.datasets,
            catalog=prod.catalog,
            show_empty=self.state.show_empty,
            production_root=prod.root_dir,
            tag_colors=getattr(self.review, "tag_colors", {}),
        )
        self.review.setData(
            prod.datasets,
            self.state.user_directory or {},
            prod.media_index,
            production_root=prod.root_dir,
        )
        self.tweets.setData(prod.datasets, prod.media_index)
        try:
            self.media.setData(
                production_root=prod.root_dir,
                show_empty=self.state.show_empty,
                tag_colors=getattr(self.review, "tag_colors", {}),
                blur_all_ref=lambda: bool(getattr(self.review, "blur_all", False)),
                blurred_paths_ref=lambda: set(getattr(self.review, "blurred_media_paths", set())),
                media_tag_map=self.media.export_media_tag_map(),
                archive_path=str(getattr(self.state, "production_path", "") or ""),
            )
        except Exception:
            pass
        self.users.setDirectory(self.state.user_directory or {})
        self.state.search_docs = self._build_search_documents()

    def _build_search_documents(self) -> list[SearchDocument]:
        prod = self.state.production
        if not prod:
            return []
        docs: list[SearchDocument] = list(build_documents_from_datasets(prod.datasets))
        cols_dm = [CONVERSATION_COLUMN] + list(DM_TIMELINE_COLUMNS)
        flat_dm = self.review.collect_flat_dm_rows()
        docs.extend(build_thread_message_documents(flat_dm, cols_dm))

        tw_cols = list(TWEET_TIMELINE_COLUMNS)
        tw_norm: list[dict] = []
        for raw in getattr(self.tweets, "_tweet_items", []) or []:
            r = normalize_tweet_wrapper(raw, self.tweets._media_index)
            if r:
                tw_norm.append(r)
        tw_norm.sort(key=row_sort_key)
        tw_rows: list[dict] = []
        for r in tw_norm:
            rr = {c: str(r.get(c, "") or "") for c in tw_cols}
            rr["_media_paths"] = r.get("_media_paths", [])
            rr["_raw"] = r.get("_raw")
            rr["_tags"] = r.get("_tags", set())
            rr["_stable_key"] = rr.get("tweet_id", "") or str(r.get("id", "") or "")
            tw_rows.append(rr)
        docs.extend(build_tweet_timeline_documents(tw_rows, tw_cols))

        urows: list[dict] = []
        ud = self.state.user_directory or {}
        for uid, entry in sorted(ud.items(), key=lambda kv: (-getattr(kv[1], "occurrences", 0), kv[0])):
            if not isinstance(entry, UserEntry):
                continue
            src = preferred_handle_evidence_source(entry)
            src_disp = "Manual" if src == "manual" else ("Production" if src == "production" else "—")
            urows.append(
                {
                    "UserID": uid,
                    "Handle": f"@{entry.preferred_handle}" if getattr(entry, "preferred_handle", None) else "",
                    "Source": src_disp,
                    "Occurrences": str(getattr(entry, "occurrences", 0)),
                    "_uid": uid,
                }
            )
        docs.extend(build_user_directory_documents(urows, ["UserID", "Handle", "Source", "Occurrences"]))
        docs.extend(
            build_media_grid_documents(
                production_root=prod.root_dir,
                show_empty=bool(getattr(self.state, "show_empty", False)),
                thumbs_per_row=int(getattr(self.media, "_thumbs_per_row", 8) or 8),
            )
        )
        return docs

    def _rel_verify_path(self, path: str) -> str:
        root = self.state.production.root_dir if self.state.production else None
        if not root:
            return path
        try:
            return os.path.relpath(path, root)
        except Exception:
            return path

    def _present_verification_results(self, ver: VerificationSummary) -> None:
        """Show success or list paths that failed verification (invalid signature or error)."""
        bad = [r for r in ver.results if r.status in (VerifyStatus.INVALID, VerifyStatus.ERROR)]
        if not bad:
            message_information(self, "Signature verification", "All files verified OK.")
            return
        lines: list[str] = []
        for r in bad:
            label = "Invalid signature" if r.status == VerifyStatus.INVALID else "Error"
            p = self._rel_verify_path(r.path)
            lines.append(f"{p}\n  {label}: {r.message}")
        detail = "\n\n".join(lines)
        mb = QMessageBox(self)
        mb.setWindowTitle("Signature verification")
        mb.setIcon(QMessageBox.Warning)
        mb.setText(
            f"{len(bad)} file(s) did not verify OK. Review the list before relying on parsed content."
        )
        if len(detail) <= 3500:
            mb.setInformativeText(detail)
        else:
            mb.setInformativeText("The list is long — use “Show Details…” to view all paths.")
            mb.setDetailedText(detail)
        mb.setStandardButtons(QMessageBox.Ok)
        strip_window_context_help(mb)
        mb.exec_()

    def _rerun_verification(self):
        # Verification runs at load time; this hook is kept for internal callers.
        if not self.state.production:
            return
        self.statusBar().showMessage("Verifying PGP signatures…")
        QApplication.processEvents()
        ver = verify_production_cleartext_signatures(production_root=self.state.production.root_dir)
        self.state.verification = ver
        self._present_verification_results(ver)
        self.statusBar().showMessage("Verification complete.", 3000)

    def open_search(self):
        docs = self.state.search_docs or []
        if not docs:
            message_information(self, "Search", "Load a production first.")
            return

        def nav(doc_id: str) -> None:
            if doc_id.startswith("thread:"):
                idx_s = doc_id[len("thread:") :]
                try:
                    i = int(idx_s)
                except Exception:
                    return
                flat = self.review.collect_flat_dm_rows()
                if not (0 <= i < len(flat)):
                    return
                sk = str(flat[i].get("_stable_key") or "")
                self.tabs.setCurrentWidget(self.review)
                self.review.navigate_to_dm_stable_key(sk)
                return
            if doc_id.startswith("tweet:"):
                tid = doc_id[len("tweet:") :]
                self.tabs.setCurrentWidget(self.tweets)
                self.tweets.navigate_to_tweet_id(tid)
                return
            if doc_id.startswith("user:"):
                uid = doc_id[len("user:") :]
                self.tabs.setCurrentWidget(self.users)
                self.users.select_user_id(uid)
                return
            if doc_id.startswith("media:"):
                payload = doc_id[len("media:") :]
                if ":" not in payload:
                    return
                stem, row_s = payload.rsplit(":", 1)
                try:
                    row_i = int(row_s)
                except ValueError:
                    return
                self.tabs.setCurrentWidget(self.media)
                self.media.navigate_to_grid_row(stem, row_i)
                return
            if ":" not in doc_id:
                return
            stem, idx_s = doc_id.rsplit(":", 1)
            try:
                idx = int(idx_s)
            except Exception:
                return
            if idx < 0:
                return
            self.tabs.setCurrentWidget(self.records)
            self.records.jump.setCurrentText(stem)
            if stem == "ad-engagements":
                self.records.navigate_search_doc_idx(idx)
                return
            model = self.records.model
            if idx >= model.rowCount():
                return
            self.records.table.selectRow(idx)
            self.records.table.scrollTo(model.index(idx, 0))

        dlg = SearchDialog(
            docs=docs,
            on_navigate=nav,
            term_specs=search_keyword_terms_from_settings(self.settings),
            main_window=self,
            parent=self,
        )
        dlg.exec_()

