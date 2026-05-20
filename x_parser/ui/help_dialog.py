from __future__ import annotations

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QListWidget,
    QListWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
)

from .qt_chrome import strip_window_context_help

# Topics list (labels, anchor names). Anchors appear in HELP_ARTICLE_BODY with <a name="..."></a>.
_HELP_TOPICS = [
    ("Introduction", "sect-intro"),
    ("Load a production", "sect-load"),
    ("Main window", "sect-window"),
    ("Right-click menus", "sect-right-click"),
    ("Toolbar & File menu", "sect-actions"),
    ("Threads tab", "sect-threads"),
    ("Tweets tab", "sect-tweets"),
    ("Records tab", "sect-records"),
    ("Media tab", "sect-media"),
    ("Users tab", "sect-users"),
    ("Tags & media blur", "sect-tags-blur"),
    ("Tagged Items", "sect-tagged-window"),
    ("Search & filters", "sect-search"),
    ("Export reports", "sect-export"),
    ("Notes & Stats", "sect-notes-stats"),
    ("Save / load progress", "sect-progress"),
    ("Appearance & keywords", "sect-config"),
]

_HELP_ARTICLE_BODY = """\
<p class="deck">Use the topic list at the left or click the links below. Most actions mirror the toolbar and File menu.</p>

<p class="toc"><b>Topics:</b>&nbsp;<a href="#sect-intro">Intro</a> · <a href="#sect-load">Load</a> ·\
 <a href="#sect-window">Window</a> · <a href="#sect-right-click">Right-click</a> · <a href="#sect-actions">Toolbar & menus</a> ·\
 <a href="#sect-threads">Threads</a> · <a href="#sect-tweets">Tweets</a> · <a href="#sect-records">Records</a> ·\
 <a href="#sect-media">Media</a> · <a href="#sect-users">Users</a> · <a href="#sect-tags-blur">Tags & blur</a> ·\
 <a href="#sect-tagged-window">Tagged Items</a> · <a href="#sect-search">Search & filters</a> ·\
 <a href="#sect-export">Export</a> · <a href="#sect-notes-stats">Notes & stats</a> ·\
 <a href="#sect-progress">Progress</a> · <a href="#sect-config">Appearance</a></p>

<a name="sect-intro"></a>
<h2>Introduction</h2>
<p>X Parser loads an X/Twitter <b>production ZIP</b> and organizes DMs, tweets, readme records, aggregated media,\
 and resolved users across dedicated tabs so you can review, tag, search, annotate, and export in one workflow.</p>

<a name="sect-load"></a>
<h2>Load a production</h2>
<ul>
  <li><b>Toolbar</b>: <b>Open ZIP</b> — or <b>File → Load Records</b>.</li>
  <li><b>PGP verification</b> runs when a ZIP loads; resolve any failures before relying on parsed content.</li>
  <li><b>File → Show empty record types</b> — catalog rows remain visible for readme stems without payload.</li>
</ul>

<a name="sect-window"></a>
<h2>Main window</h2>
<ul>
  <li><b>Tab bar:</b> <b>Threads</b>, <b>Tweets</b>, <b>Records</b>, <b>Media</b>, <b>Users</b>.</li>
  <li><b>Status bar:</b> short messages after significant actions.</li>
  <li>Many tables support <b>right-click context menus</b>; see <b>Right-click menus</b> below for a full map.</li>
</ul>

<a name="sect-right-click"></a>
<h2>Right-click menus</h2>
<p>These commands are mostly on context menus and are easy to miss.</p>

<h3>Threads &amp; Tweets — table body</h3>
<ul>
  <li><b>Tags</b> — add/remove each configured tag on the selection (tags also propagate to attached media where applicable).</li>
  <li><b>Borders</b> — <b>Add / remove cell borders</b> for the current cell selection;\
 <b>Add rectangle border</b> around a block of cells; <b>Clear all rectangle borders</b> removes every drawn region box.</li>
  <li><b>Copy Selected Row(s)</b> exports whole rows as tab-separated text; <b>Copy Selected Cell(s)</b> copies only the highlighted cells.</li>
  <li><b>View full JSON…</b> and <b>View URL data…</b> inspect the underlying record fields.</li>
  <li>If the click is over a <b>thumbnail</b>, use <b>Blur / Unblur this media</b> for that file only (in addition to thumbnail-specific actions below).</li>
  <li><b>Add Note</b> appears when exactly one conversation (Threads) or one tweet identity (Tweets) is selected.</li>
  <li><b>Mark as Reviewed</b> (<b>Threads</b> only) flags the selected conversation(s) as reviewed.</li>
</ul>

<h3>Threads &amp; Tweets — thumbnails in the cell</h3>
<ul>
  <li>Right-click a specific image when a row has multiple files: <b>Open This Media</b> (or the first file if you did not click a tile), <b>Open All Media</b>, and <b>Blur / Unblur This Media</b> for the file under the cursor.</li>
</ul>

<h3>Threads &amp; Tweets — column header</h3>
<ul>
  <li><b>Threads</b> header: <b>Configure columns…</b> plus a checklist to show or hide each column.</li>
  <li><b>Tweets</b> header: quick show/hide toggles per column (no separate configure entry in this menu).</li>
</ul>

<h3>Media tab — table body</h3>
<ul>
  <li><b>Tags</b> apply to the resolved file under the pointer.</li>
  <li><b>View Filename</b> / <b>View Filepath</b> open a read-only box (with <b>Copy</b>) showing the short name or archive-style path.</li>
  <li><b>Blur / Unblur this media</b> for that file.</li>
</ul>

<h3>Records tab</h3>
<ul>
  <li>Same <b>Tags</b> and <b>Borders</b> pattern as Threads/Tweets tables where the stem supports it.</li>
  <li><b>Copy selection (plain text, TSV)</b> vs <b>Copy selected rows (all columns, TSV)</b> cover different selection shapes.</li>
  <li><b>View full JSON…</b>, <b>Copy source path</b>, and <b>Copy row JSON (primary row)</b> for drilling into payload and provenance.</li>
  <li><b>Export visible table as CSV…</b> for what is currently shown after filters.</li>
  <li><b>Glossary</b> opens the same glossary as <b>Help → Glossary</b>.</li>
</ul>

<h3>Users tab</h3>
<ul>
  <li><b>Look up on X</b> (numeric user id row), <b>Add handle</b>, <b>Copy User ID</b>, <b>Copy lookup URL</b>.</li>
  <li>Right-clicking a cell that holds a <b>manually entered handle</b> adds <b>Edit manually entered handle…</b> and <b>Remove manually entered handle</b>.</li>
</ul>

<h3>Global Search — results tree</h3>
<ul>
  <li><b>Records</b> hits are grouped by readme <b>category</b> and <b>stem</b> (same as the Records tab tree), not numbered 1–2–3 at the top level.</li>
  <li>The <b>preview table</b> uses the same right-click menus as Threads, Tweets, Records, Media, or Users (tags, copy, JSON, borders, etc.).</li>
  <li>Threads/Tweets previews support column header right-click (show/hide, configure) and click-to-sort.</li>
  <li><b>Copy hit snippet lines (selected)</b> on the results tree still collects snippet text; <b>double-click</b> navigates to the source.</li>
</ul>

<h3>Tagged Items window</h3>
<ul>
  <li>Uses the same row and header menus as Threads, Tweets, or Records tables in the main window.</li>
</ul>

<a name="sect-actions"></a>
<h2>Toolbar & File menu</h2>
<table class="ref">
  <tr><th>Task</th><th>Toolbar</th><th>File menu</th></tr>
  <tr><td>Open ZIP</td><td>Open ZIP</td><td>Load Records</td></tr>
  <tr><td>Global search</td><td>Search</td><td>Search</td></tr>
  <tr><td>Threads / Tweet filters</td><td>Filters</td><td>Filters</td></tr>
  <tr><td>Review every tagged row</td><td>Tags</td><td>View Tagged</td></tr>
  <tr><td>Keyword libraries</td><td>Keywords</td><td>Manage Keywords</td></tr>
  <tr><td>Save / restore session</td><td>Progress ▾</td><td>Save Progress / Load Progress</td></tr>
  <tr><td>HTML or CSV bundles</td><td>Export</td><td>Export</td></tr>
  <tr><td>Combined notes viewers</td><td>Notes</td><td>Notes</td></tr>
  <tr><td>Blur all thumbnails</td><td>Blur Media: On/Off</td><td>(same toggle)</td></tr>
  <tr><td>Counts</td><td>Stats</td><td>Stats</td></tr>
  <tr><td>Central settings hub</td><td>—</td><td>Configuration</td></tr>
</table>

<a name="sect-threads"></a>
<h2>Threads tab</h2>
<ul>
  <li>Review <b>direct messages</b> conversation-by-conversation or in combined views driven by\
 the conversation selector and filters.</li>
  <li><b>Select a row:</b> click any cell selects the row; keyboard focus emphasizes the active cell.</li>
  <li><b>Ctrl+C</b>: copy selected DM rows as TSV.</li>
  <li><b>Right-click the table</b> for tags, borders, copy variants, JSON, URL viewer, thumbnail blur,\
 conversation note, and <b>Mark as Reviewed</b> — detailed in <b>Right-click menus</b>.</li>
  <li><b>Media column:</b> hover preview · single-click large view · double-click open file · right-click thumbnails for blur and multi-file open (see guide).</li>
  <li>Header right-click: <b>Configure columns…</b> and show/hide columns.</li>
</ul>

<a name="sect-tweets"></a>
<h2>Tweets tab</h2>
<ul>
  <li>Tweet timeline mirrors production order with thumbnails, tagging, blur, filtering, keyword emphasis,\
 and configurable columns (<b>Tweets</b> header menu).</li>
  <li><b>Right-click the table</b> for Tags, Borders, JSON, URL viewer, copy rows vs cells, per-thumbnail blur, and tweet <b>Add Note</b> when one tweet is implied — details under <b>Right-click menus</b>.</li>
  <li>Column header right-click: <b>Configure columns…</b> and show/hide columns; click a header to sort.</li>
</ul>

<a name="sect-records"></a>
<h2>Records tab</h2>
<ul>
  <li>Browse readme stems exported with the ZIP; schemas differ per stem (ads, personalization, follower lists, etc.).</li>
  <li>Use the Records filter bar to constrain visible rows inside the selected stem.</li>
  <li><b>Right-click supported rows</b> for glossary, tagging, borders, CSV export, paths, JSON, and clipboard variants\
 — see <b>Right-click menus</b>; exact items depend on the stem/table view.</li>
</ul>

<a name="sect-media"></a>
<h2>Media tab</h2>
<ul>
  <li>Standalone media thumbnails grouped like the production folders; <b>right-click</b> for Tags, Filename/Filepath viewers, and blur — see <b>Right-click menus</b>.</li>
</ul>

<a name="sect-users"></a>
<h2>Users tab</h2>
<ul>
  <li>Aggregates user identifiers and inferred handles surfaced across the datasets — <b>right-click</b> for lookups, handles, clipboard; see <b>Right-click menus</b>.</li>
</ul>

<a name="sect-tags-blur"></a>
<h2>Tags & media blur</h2>
<ul>
  <li>Assignable tags highlight rows and synchronize with Tagged Items exports.</li>
  <li>Configure assignments and accelerator keys via <b>File → Configuration → Manage Tags and Hot Keys</b>.</li>
  <li>Default hotkeys (<b>Ctrl+1–Ctrl+4</b>) toggle tags on Threads when that tab has focus;\
 switch to <b>Tweets</b> to apply tweet tagging with the same bindings.</li>
  <li>Toolbar / File blur toggle sweeps Threads, Tweets, and Media thumbnails; row-level blur remains available via context menus.</li>
</ul>

<a name="sect-tagged-window"></a>
<h2>Tagged Items</h2>
<p>The toolbar / File menu <b>Tags</b> entry opens every tagged Threads, Tweets, and Records surfaces in mirrored layouts\
 with the same delegates, coloring, rectangles, navigation affordances, and <b>right-click</b> commands as in the\
 main tabs. Double-click a row wherever supported to jump back to its source tab.</p>

<a name="sect-search"></a>
<h2>Search & filters</h2>
<ul>
  <li><b>Filters</b> (toolbar/File) constrain Threads and Tweet timelines concurrently (dates, conversations, attachments, keywords, tagged-only).</li>
  <li><b>Global Search</b> scans records, aggregated thread content, tweets, media rows (paths), and the user directory;\
 results group by dataset with highlighting; whole-word keyword matches obey your selected lists. <b>Right-click</b> hits in\
 the tree to copy snippets (see <b>Right-click menus</b>).</li>
</ul>

<a name="sect-export"></a>
<h2>Export reports</h2>
<ul>
  <li>Launch <b>Export</b> from the toolbar, File menu, <b>or</b> while focused on Threads, Tweets, Records, Media,\
 or Users so the defaults match your current investigative context.</li>
  <li>Choose simultaneous categories (<b>Threads</b>, <b>Tweets</b>, <b>Records</b>, standalone <b>Media</b>, <b>Users</b>), granular scopes,\
 field lists, threading trees, hashed media, and Markdown-friendly HTML dashboards.</li>
</ul>

<a name="sect-notes-stats"></a>
<h2>Notes & Stats</h2>
<ul>
  <li><b>Notes</b> consolidates investigator annotations from conversations and tweets.</li>
  <li><b>Stats</b> summarizes current production metrics for snapshots and briefings.</li>
</ul>

<a name="sect-progress"></a>
<h2>Save / load progress</h2>
<ul>
  <li><b>Progress</b> JSON stores tags, blur state, borders/rectangles, conversation review flags, tweet &amp; DM notes,\
 Records tagging, standalone media tagging, keyword lists visibility, palette choices, configured hotkeys,\
 and auxiliary UI prefs so teams can checkpoint long reviews.</li>
</ul>

<a name="sect-config"></a>
<h2>Appearance & keywords</h2>
<ul>
  <li><b>File → Toggle Dark Mode</b> swaps application chrome; palettes persist separately per theme slot.</li>
  <li><b>Configuration</b> links to Color Settings, keyword librarian, and Tags/Hot Keys management.</li>
  <li>Keyword visibility toggles designate which vocabularies feed highlighting vs Global Search,\
 both honoring whole-word, case-insensitive matching.</li>
</ul>

<p class="footnote"><b>Glossary:</b> <b>Help → Glossary</b> for readme terminology. Legal terms:\
 <b>Help → License</b>. Product credits: <b>Help → About</b>.</p>
"""

_HELP_CSS_LIGHT = """\
body { margin:40px 56px; font-family:Segoe UI, Arial, sans-serif; font-size:42px;
  line-height:1.62; color:#1b1b1f; background:#fdfdfd;}
h2 { margin:60px 0 28px; font-size:54px; font-weight:620; letter-spacing:.01em;
  padding-bottom:.35em; border-bottom:2px solid #3949ab;
  scroll-margin-top:44px;}
h2:first-of-type {margin-top:0;}
h3 {margin:48px 0 20px;font-size:47px;font-weight:600;color:#283593;}
h3:first-of-type {margin-top:32px;}
p {margin:28px 0;}
ul {margin:20px 0 32px 1.05em;padding-left:.65em;}
li {margin:12px 0;}
.deck {font-size:42px;color:#39394a;font-weight:500;}
.ref {border-collapse:collapse;width:100%;font-size:36px;margin:28px 0 44px;}
.ref th,.ref td {border:1px solid #cdd3e9;padding:26px;text-align:left;vertical-align:top;}
.ref th {background:#e8eaf6;font-weight:600;}
.toc{margin:36px 0 44px;padding:28px 32px;background:#eef1fb;border-radius:12px;font-size:36px;line-height:1.62;border:1px solid #d9def0;}
.toc a{color:#1a237e;text-decoration:none;font-weight:600;}
.toc a:hover{text-decoration:underline;}
.code {font-family:Consolas,Menlo,monospace;background:#eef1f9;padding:4px 12px;border-radius:6px;font-size:34px;}
p.footnote {margin-top:60px;font-size:32px;color:#4a5064;border-top:1px solid #e0e3ef;padding-top:36px;}
"""

_HELP_CSS_DARK = """\
body{margin:40px 56px;font-family:Segoe UI,Arial,sans-serif;font-size:42px;line-height:1.62;
color:#eaeaf0;background:#1e1e21;}
h2{margin:60px 0 28px;font-size:54px;font-weight:620;letter-spacing:.01em;padding-bottom:.35em;
border-bottom:2px solid #5c6bc0;color:#e8eaf6;scroll-margin-top:44px;}
h2:first-of-type{margin-top:0;}
h3{margin:48px 0 20px;font-size:47px;font-weight:600;color:#b4c7ff;}
h3:first-of-type{margin-top:32px;}
p{margin:28px 0;}
ul{margin:20px 0 32px 1.05em;padding-left:.65em;}
li{margin:12px 0;}
.deck{font-size:42px;color:#c9cbda;font-weight:500;}
.ref{border-collapse:collapse;width:100%;font-size:36px;margin:28px 0 44px;}
.ref th,.ref td{border:1px solid #3f4457;padding:26px;text-align:left;vertical-align:top;}
.ref th{background:#2f3346;font-weight:600;}
.toc{margin:36px 0 44px;padding:28px 32px;background:#292c38;border-radius:12px;font-size:36px;line-height:1.62;border:1px solid #3c425a;}
.toc a{color:#8ab4ff;text-decoration:none;font-weight:600;}
.toc a:hover{text-decoration:underline;}
p.footnote{margin-top:60px;font-size:32px;color:#aaafbf;border-top:1px solid #393d50;padding-top:36px;}
"""


def build_user_guide_html(*, dark: bool) -> str:
    css = _HELP_CSS_DARK if dark else _HELP_CSS_LIGHT
    body = _HELP_ARTICLE_BODY
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>{css}</style></head>
<body>{body}</body></html>"""


_SHORTCUTS_HTML_LIGHT = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
body{margin:14px;font-family:Segoe UI,Arial,sans-serif;font-size:13px;line-height:1.45;color:#1b1b1f;background:#fdfdfd;}
h2{font-size:1.05rem;margin-top:0;border-bottom:2px solid #3949ab;padding-bottom:.3em;}
table{border-collapse:collapse;width:100%;margin-top:12px;font-size:12.9px;}
th,td{border:1px solid #cdd3e9;padding:7px;text-align:left;vertical-align:top;}
th{background:#e8eaf6;font-weight:600;}
.note{font-size:12px;color:#555;margin-top:12px;}
</style></head><body>
<h2>Keyboard shortcuts</h2>
<table>
<tr><th>Context</th><th>Shortcut</th><th>Effect</th></tr>
<tr><td>Threads or Tweets (table focus)</td><td><b>Ctrl+1 … Ctrl+4</b></td>\
<td>Default tag toggles (customizable in Configuration → Manage Tags and Hot Keys)</td></tr>
<tr><td>Threads table</td><td><b>Ctrl+C</b></td><td>Copy selected rows (TSV)</td></tr>
<tr><td>Global Search results</td><td><i>Double-click</i></td>\
<td>Open the hit inside the originating tab/view</td></tr>
</table>
<p class="note">Most other commands rely on toolbar buttons, menus, or context menus;\
 hover toolbar buttons for condensed tooltips.</p>
</body></html>"""

_SHORTCUTS_HTML_DARK = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
body{margin:14px;font-family:Segoe UI,Arial,sans-serif;font-size:13px;line-height:1.45;color:#eaeaf0;background:#1e1e21;}
h2{font-size:1.05rem;margin-top:0;border-bottom:2px solid #5c6bc0;color:#e8eaf6;padding-bottom:.3em;}
table{border-collapse:collapse;width:100%;margin-top:12px;font-size:12.9px;}
th,td{border:1px solid #3f4457;padding:7px;text-align:left;vertical-align:top;}
th{background:#2f3346;font-weight:600;}
.note{font-size:12px;color:#b0b3c7;margin-top:12px;}
</style></head><body>
<h2>Keyboard shortcuts</h2>
<table>
<tr><th>Context</th><th>Shortcut</th><th>Effect</th></tr>
<tr><td>Threads or Tweets (table focus)</td><td><b>Ctrl+1 … Ctrl+4</b></td>\
<td>Default tag toggles (configure under File → Configuration → Manage Tags and Hot Keys)</td></tr>
<tr><td>Threads table</td><td><b>Ctrl+C</b></td><td>Copy selected rows as TSV</td></tr>
<tr><td>Global Search results</td><td><i>Double-click</i></td>\
<td>Open the originating item</td></tr>
</table>
<p class="note">Menus and context menus expose the broader command set;\
 toolbar tooltips summarise each button.</p>
</body></html>"""


class HelpDialog(QDialog):
    """Structured user guide: topic list plus rich HTML content."""

    def __init__(self, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("X Parser — User Guide")
        self.setMinimumSize(720, 480)

        self._dark = bool(
            getattr(parent, "dark_mode", False) if parent is not None else False
        )
        self._did_initial_show_scroll = False
        self._did_maximize_once = False

        outer = QVBoxLayout(self)

        subtitle = QLabel("Choose a topic to jump within the guide, or browse the scrollable sections.")
        subtitle.setWordWrap(True)
        subtitle.setObjectName("xparser_help_subtitle_label")
        outer.addWidget(subtitle)

        body_row = QHBoxLayout()
        self._list = QListWidget()
        self._list.setObjectName("xparser_help_topics_list")
        for title, anchor in _HELP_TOPICS:
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, anchor)
            self._list.addItem(item)

        self._browser = QTextBrowser()
        self._browser.setObjectName("xparser_help_browser")
        self._browser.setOpenLinks(False)
        self._browser.anchorClicked.connect(self._on_anchor_clicked)
        self._browser.setHtml(build_user_guide_html(dark=self._dark))

        body_row.addWidget(self._list, 0)
        body_row.addWidget(self._browser, 1)
        outer.addLayout(body_row, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)

        self._list.currentRowChanged.connect(self._sync_topic_navigation)
        self._list.setCurrentRow(0)

        if getattr(parent, "theme_manager", None) and self._dark:
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass

        subtitle.setStyleSheet("#xparser_help_subtitle_label { font-size: 36px; }")
        self._list.setStyleSheet(
            "#xparser_help_topics_list {\n"
            "  font-size: 36px;\n"
            "  padding: 10px;\n"
            "}\n"
            "#xparser_help_topics_list::item {\n"
            "  min-height: 52px;\n"
            "  padding: 10px 6px;\n"
            "}\n"
        )
        self._list.setMinimumWidth(560)
        self._list.setMaximumWidth(760)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if not self._did_maximize_once:
            self._did_maximize_once = True
            self.showMaximized()
        if self._did_initial_show_scroll:
            return
        self._did_initial_show_scroll = True
        anchor = ""
        row0 = self._list.item(0)
        if row0:
            anchor = row0.data(Qt.UserRole)
        QTimer.singleShot(50, lambda a=anchor: self._scroll_to_anchor(a))

    def _scroll_to_anchor(self, anchor: str) -> None:
        if anchor:
            self._browser.scrollToAnchor(anchor)

    def _sync_topic_navigation(self, row: int) -> None:
        if row < 0:
            return
        it = self._list.item(row)
        if not it:
            return
        anchor = it.data(Qt.UserRole)
        if anchor:
            self._browser.scrollToAnchor(anchor)

    def _on_anchor_clicked(self, url):
        name = url.fragment()
        if not name:
            raw = url.toString().strip()
            name = raw[1:] if raw.startswith("#") else raw
        if name:
            self._highlight_topic_for_anchor(name)
            self._browser.scrollToAnchor(name)

    def _highlight_topic_for_anchor(self, anchor: str) -> None:
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item and item.data(Qt.UserRole) == anchor:
                self._list.blockSignals(True)
                self._list.setCurrentRow(i)
                self._list.blockSignals(False)
                break


class HelpShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("X Parser — Keyboard Shortcuts")
        self.resize(620, 360)
        self.setMinimumWidth(460)

        dark = bool(getattr(parent, "dark_mode", False) if parent is not None else False)
        html = _SHORTCUTS_HTML_DARK if dark else _SHORTCUTS_HTML_LIGHT

        lay = QVBoxLayout(self)
        br = QTextBrowser()
        br.setOpenExternalLinks(False)
        br.setHtml(html)
        lay.addWidget(br)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        if getattr(parent, "theme_manager", None) and dark:
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass
