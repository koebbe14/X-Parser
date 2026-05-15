from __future__ import annotations

import os
import re

from PyQt5.QtCore import QEvent, Qt, QTimer
from PyQt5.QtGui import QKeySequence, QTextCursor, QTextDocument
from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QShortcut,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from ..readme_catalog import GLOSSARY_CATEGORY_ORDER, categorize_stem, parse_readme_contents
from .qt_chrome import strip_window_context_help

GLOSSARY_HTML = "X_Production_Records_Glossary.html"


def project_root_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(__file__)))


def glossary_html_path() -> str:
    return os.path.join(project_root_dir(), GLOSSARY_HTML)


def readme_path() -> str:
    return os.path.join(project_root_dir(), "README.txt")


def _cat_slug(category: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", category.lower()).strip("-")


_DARK_CSS = """
body{color:#eaeaf0!important;background:#1e1e21!important;}
h1{border-bottom-color:#5c6bc0!important;color:#eaeaf5!important;}
h2{color:#b4c7ff!important;border-bottom-color:#383c4a!important;}
h3{color:#c5cae9!important;}
p.intro,p.gist{color:#d8dae8!important;}
p.stem-path{color:#aab1c9!important;}
.stem-path code{background:#2f3545!important;color:#e2e6ff!important;}
p.note{color:#aaafbf!important;}
ul.intro{color:#eaeaf0!important;}
table th,table td{border-color:#3f4457!important;}
table th{background:#2f3346!important;color:#eaeaf5!important;}
.record{border-bottom-color:#333842!important;}
.file-meta{color:#c4cad8!important;}
.preblock{background:#22252f!important;border-color:#3f4659!important;color:#e6e8f3!important;}
code{background:#2f3545!important;color:#e2e6ff!important;}
"""


class ProductionGlossaryDialog(QDialog):
    """README-derived glossary HTML with category tree navigation and search."""

    def __init__(self, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("X Parser — Production glossary")
        self.setMinimumSize(720, 480)

        dark = bool(getattr(parent, "dark_mode", False) if parent is not None else False)
        self._did_maximize_once = False
        self._did_tree_scroll = False

        outer = QVBoxLayout(self)

        search_row = QHBoxLayout()
        lab_s = QLabel("Search:")
        lab_s.setObjectName("xparser_glossary_search_label")
        search_row.addWidget(lab_s)
        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("xparser_glossary_search_edit")
        self._search_edit.setPlaceholderText(
            "Find in glossary (Enter: next, Shift+Enter: previous, Ctrl+F: focus)"
        )
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.returnPressed.connect(self._find_next)
        self._search_edit.installEventFilter(self)
        search_row.addWidget(self._search_edit, 1)
        self._case_cb = QCheckBox("Case sensitive")
        self._case_cb.setObjectName("xparser_glossary_case_cb")
        search_row.addWidget(self._case_cb)
        bp = QPushButton("Previous")
        bp.setObjectName("xparser_glossary_find_prev")
        bp.setToolTip("Previous match (wraps)")
        bp.clicked.connect(self._find_previous)
        search_row.addWidget(bp)
        bn = QPushButton("Next")
        bn.setObjectName("xparser_glossary_find_next")
        bn.setToolTip("Next match (wraps)")
        bn.clicked.connect(self._find_next)
        search_row.addWidget(bn)
        outer.addLayout(search_row)

        row = QHBoxLayout()

        self._tree = QTreeWidget()
        self._tree.setObjectName("xparser_glossary_tree")
        self._tree.setHeaderHidden(True)
        self._fill_tree()
        row.addWidget(self._tree)

        self._browser = QTextBrowser()
        self._browser.setObjectName("xparser_glossary_browser")
        self._browser.setOpenExternalLinks(True)
        self._browser.setOpenLinks(True)

        path = glossary_html_path()
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                html = f.read()
        except Exception:
            html = "<html><body><p>Glossary HTML missing. Run:<br><code>python scripts/gen_production_glossary.py</code></p></body></html>"
        if dark:
            html = re.sub(
                r"(?i)</head>",
                lambda m: f"<style>{_DARK_CSS}</style>{m.group(0)}",
                html,
                count=1,
            )
        self._browser.setHtml(html)

        row.addWidget(self._browser)
        outer.addLayout(row)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)

        self._tree.currentItemChanged.connect(self._on_tree_changed)

        QShortcut(QKeySequence.Find, self, context=Qt.WidgetWithChildrenShortcut, activated=self._focus_search)
        QShortcut(QKeySequence(Qt.CTRL + Qt.Key_G), self, context=Qt.WidgetWithChildrenShortcut, activated=self._find_next)

        if getattr(parent, "theme_manager", None) and dark and parent is not None:
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass

        self._tree.setMinimumWidth(560)
        self._tree.setMaximumWidth(760)
        self._tree.setStyleSheet(
            "#xparser_glossary_tree {\n"
            "  font-size: 36px;\n"
            "  padding: 10px;\n"
            "}\n"
            "#xparser_glossary_tree::item {\n"
            "  min-height: 52px;\n"
            "  padding: 10px 6px;\n"
            "}\n"
        )

        ctr = (
            "#xparser_glossary_search_label{font-size:36px}\n"
            "#xparser_glossary_case_cb{font-size:36px}\n"
            "#xparser_glossary_search_edit{font-size:36px;padding:8px 14px;min-height:52px}\n"
            "#xparser_glossary_find_prev,#xparser_glossary_find_next{font-size:34px;"
            "padding:10px 22px;min-height:54px}\n"
        )
        base = self.styleSheet() or ""
        self.setStyleSheet(base + ctr)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if not self._did_maximize_once:
            self._did_maximize_once = True
            self.showMaximized()
        if self._did_tree_scroll:
            return
        self._did_tree_scroll = True
        self._tree.expandAll()
        QTimer.singleShot(
            50,
            lambda: self._tree.setCurrentItem(self._tree.topLevelItem(0)),
        )

    def _fill_tree(self) -> None:
        self._tree.clear()
        try:
            txt = readme_path()
            with open(txt, encoding="utf-8", errors="replace") as f:
                readme = f.read()
        except Exception:
            readme = ""
        cats = parse_readme_contents(readme) if readme else {}

        grouped: dict[str, list[str]] = {c: [] for c in GLOSSARY_CATEGORY_ORDER}
        extra: dict[str, list[str]] = {}
        for stem in sorted(cats.keys()):
            cat = categorize_stem(stem)
            if cat in grouped:
                grouped[cat].append(stem)
            else:
                extra.setdefault(cat, []).append(stem)
        for cat, lst in extra.items():
            grouped.setdefault(cat, [])
            grouped[cat].extend(sorted(lst))

        def top(txt: str, anchor: str) -> None:
            it = QTreeWidgetItem([txt])
            it.setData(0, Qt.UserRole, anchor)
            self._tree.addTopLevelItem(it)

        top("Archive conventions", "sect-intro")
        top("Category index", "sect-categories")

        order = list(GLOSSARY_CATEGORY_ORDER) + sorted(c for c in grouped if c not in GLOSSARY_CATEGORY_ORDER)
        done_cat: set[str] = set()
        for cat in order:
            stems = sorted(grouped.get(cat, []))
            if not stems or cat in done_cat:
                continue
            done_cat.add(cat)
            p = QTreeWidgetItem([cat])
            p.setData(0, Qt.UserRole, f"cat-{_cat_slug(cat)}")
            self._tree.addTopLevelItem(p)
            for stem in stems:
                ch = QTreeWidgetItem([stem])
                stem_id = stem.replace("/", "-")
                ch.setData(0, Qt.UserRole, f"stem-{stem_id}")
                p.addChild(ch)

    def _on_tree_changed(self, cur: QTreeWidgetItem | None, _prev) -> None:
        if cur is None:
            return
        aid = cur.data(0, Qt.UserRole)
        if not aid:
            return
        self._browser.scrollToAnchor(str(aid))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self._search_edit and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() == Qt.ShiftModifier:
                self._find_previous()
                return True
        return super().eventFilter(obj, event)

    def _focus_search(self) -> None:
        self._search_edit.setFocus(Qt.ShortcutFocusReason)
        self._search_edit.selectAll()

    def _find_flags(self) -> QTextDocument.FindFlags:
        f = QTextDocument.FindFlags()
        if self._case_cb.isChecked():
            f |= QTextDocument.FindCaseSensitively
        return f

    def _find_next(self) -> None:
        q = (self._search_edit.text() or "").strip()
        if not q:
            return
        fl = self._find_flags()
        if not self._browser.find(q, fl):
            c = self._browser.textCursor()
            c.movePosition(QTextCursor.Start)
            self._browser.setTextCursor(c)
            self._browser.find(q, fl)

    def _find_previous(self) -> None:
        q = (self._search_edit.text() or "").strip()
        if not q:
            return
        fl = self._find_flags() | QTextDocument.FindBackward
        if not self._browser.find(q, fl):
            c = self._browser.textCursor()
            c.movePosition(QTextCursor.End)
            self._browser.setTextCursor(c)
            self._browser.find(q, fl)


def open_production_glossary(parent=None) -> None:
    ProductionGlossaryDialog(parent=parent).exec_()
