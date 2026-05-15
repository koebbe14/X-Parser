from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QColorDialog,
    QWidget,
)


class ColorSettingsDialog(QDialog):
    COLOR_DESCRIPTIONS = {
        "bg_main": "Main Background",
        "bg_widget": "Widget Background",
        "bg_alternate": "Alternate Background",
        "bg_dialog": "Dialog Background",
        "text_primary": "Primary Text",
        "text_table": "Table Text",
        "text_secondary": "Secondary Text",
        "border": "Border",
        "cell_border": "Cell Border",
        "button_hover": "Button Hover",
        "button_bg": "Button Background",
        "tag_csam": "CSAM Tag",
        "tag_evidence": "Evidence Tag",
        "tag_interest": "Of Interest Tag",
        "tag_child_notable": "Child Notable/Age Difficult Tag",
        "tag_custom": "Custom Tag",
        "keyword_hit": "Keyword Hit",
        "keyword_hit_alt": "Keyword Hit Alt",
        "sender1": "Sender Row A",
        "sender2": "Sender Row B",
        "tab_bar_active_bg": "Active Tab Background",
        "tab_bar_active_frame": "Active Tab Border",
        "tab_bar_inactive_bg": "Tab Bar Strip (inactive tabs)",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.setWindowTitle("Color Settings")
        self.setWindowFlags(
            (Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint) & ~Qt.WindowContextHelpButtonHint
        )

        ui = QFont(QApplication.instance().font() if QApplication.instance() else self.font())
        if ui.pointSizeF() > 0:
            ui.setPointSizeF(ui.pointSizeF() + 1.5)
        elif ui.pointSize() > 0:
            ui.setPointSize(ui.pointSize() + 2)
        else:
            ui.setPointSize(11)
        self.setFont(ui)
        self.resize(980, 760)

        self.pending_light: dict[str, str] = {}
        self.pending_dark: dict[str, str] = {}
        self.preview_widgets: dict[tuple[str, bool], tuple[QLabel, QLabel]] = {}

        if parent and hasattr(parent, "theme_manager"):
            cc = parent.theme_manager.get_custom_colors()
            self.pending_light = dict(cc["light"])
            self.pending_dark = dict(cc["dark"])

        self._build()
        if parent and hasattr(parent, "theme_manager"):
            self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
        self._reapply_fonts_after_theme()

    def _reapply_fonts_after_theme(self) -> None:
        body = QFont(QApplication.instance().font() if QApplication.instance() else self.font())
        if body.pointSizeF() > 0:
            body.setPointSizeF(body.pointSizeF() + 1.5)
        elif body.pointSize() > 0:
            body.setPointSize(body.pointSize() + 2)
        else:
            body.setPointSize(11)
        self.setFont(body)
        for w in self.findChildren(QLabel):
            if w.objectName() == "xparser_color_hex":
                w.setFont(QFont("Courier", 11))
            else:
                w.setFont(body)
        for w in self.findChildren(QPushButton):
            w.setFont(body)
        for w in self.findChildren(QGroupBox):
            w.setFont(body)

    def _build(self):
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._create_tab(False), "Light Mode")
        self.tabs.addTab(self._create_tab(True), "Dark Mode")
        layout.addWidget(self.tabs, 1)

        btn_row = QHBoxLayout()
        reset_all = QPushButton("Reset to default color scheme")
        reset_all.setToolTip("Clear all custom colors for light and dark mode; built-in defaults are restored.")
        reset_all.clicked.connect(self._reset_all_defaults)
        btn_row.addWidget(reset_all)
        btn_row.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Apply).clicked.connect(self._apply)
        buttons.button(QDialogButtonBox.Cancel).clicked.connect(self.reject)
        btn_row.addWidget(buttons)
        layout.addLayout(btn_row)

        self._update_all_previews()

    def _create_tab(self, dark: bool) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        w = QWidget()
        v = QVBoxLayout(w)

        categories = {
            "Background": ["bg_main", "bg_widget", "bg_alternate", "bg_dialog"],
            "Text": ["text_primary", "text_table", "text_secondary"],
            "Borders": ["border", "cell_border"],
            "Buttons": ["button_bg", "button_hover"],
            "Tags": ["tag_csam", "tag_evidence", "tag_interest", "tag_child_notable", "tag_custom"],
            "Keywords": ["keyword_hit", "keyword_hit_alt"],
            "Sender rows": ["sender1", "sender2"],
            "Main tabs": ["tab_bar_active_bg", "tab_bar_active_frame", "tab_bar_inactive_bg"],
        }

        keys = []
        if self.parent and hasattr(self.parent, "theme_manager"):
            keys = self.parent.theme_manager.get_all_color_keys()

        for cat, cat_keys in categories.items():
            gb = QGroupBox(cat)
            gl = QVBoxLayout(gb)
            for key in cat_keys:
                if keys and key not in keys:
                    continue
                row = QHBoxLayout()
                label = QLabel(self.COLOR_DESCRIPTIONS.get(key, key))
                label.setMinimumWidth(240)
                row.addWidget(label)
                preview = QLabel()
                preview.setMinimumSize(50, 24)
                preview.setMaximumSize(50, 24)
                preview.setStyleSheet("border: 1px solid #000000;")
                row.addWidget(preview)
                code = QLabel()
                code.setObjectName("xparser_color_hex")
                code.setMinimumWidth(120)
                code.setFont(QFont("Courier", 11))
                row.addWidget(code)

                pick = QPushButton("Pick…")
                pick.clicked.connect(lambda _=False, k=key, d=dark: self._pick(k, d))
                row.addWidget(pick)
                row.addStretch(1)
                gl.addLayout(row)

                self.preview_widgets[(key, dark)] = (preview, code)

            v.addWidget(gb)

        v.addStretch(1)
        scroll.setWidget(w)
        return scroll

    def _color_for(self, key: str, dark: bool) -> str:
        if dark:
            if key in self.pending_dark:
                return self.pending_dark[key]
            return self.parent.theme_manager.DARK_THEME.get(key, "#000000") if self.parent else "#000000"
        if key in self.pending_light:
            return self.pending_light[key]
        return self.parent.theme_manager.LIGHT_THEME.get(key, "#000000") if self.parent else "#000000"

    def _pick(self, key: str, dark: bool):
        current = self._color_for(key, dark)
        qcolor = QColor(current)
        picked = QColorDialog.getColor(qcolor, self, f"Select Color for {self.COLOR_DESCRIPTIONS.get(key, key)}")
        if not picked.isValid():
            return
        hx = picked.name()
        if dark:
            self.pending_dark[key] = hx
        else:
            self.pending_light[key] = hx
        self._update_preview(key, dark)

    def _update_preview(self, key: str, dark: bool):
        if (key, dark) not in self.preview_widgets:
            return
        preview, code = self.preview_widgets[(key, dark)]
        hx = self._color_for(key, dark)
        preview.setStyleSheet(f"border: 1px solid #000000; background-color: {hx};")
        code.setText(hx)

    def _update_all_previews(self):
        for (key, dark) in list(self.preview_widgets.keys()):
            self._update_preview(key, dark)

    def _reset_all_defaults(self):
        self.pending_light = {}
        self.pending_dark = {}
        self._update_all_previews()

    def _apply(self):
        if not self.parent or not hasattr(self.parent, "theme_manager"):
            self.accept()
            return
        self.parent.theme_manager.load_custom_colors(light=self.pending_light, dark=self.pending_dark)
        if hasattr(self.parent, "refresh_theme"):
            self.parent.refresh_theme()
        self.accept()

