from __future__ import annotations


class ThemeManager:
    """
    Ported (lightly simplified) from SnapchatParser_v2.4 ThemeManager.
    """

    LIGHT_THEME = {
        # Background colors
        "bg_main": "#f4f4f9",
        "bg_widget": "#ffffff",
        "bg_alternate": "#f5f5f5",
        "bg_dialog": "#f4f4f9",
        # Text colors
        "text_primary": "#000000",
        "text_table": "#000000",
        "text_secondary": "#333333",
        # Border colors
        "border": "#d0d0d0",
        "cell_border": "#ff0000",
        # Button colors
        "button_hover": "#e0e0e0",
        "button_bg": "#ffffff",
        # Tag colors
        "tag_csam": "#ff0000",
        "tag_evidence": "#ff8000",
        "tag_interest": "#ffff00",
        "tag_child_notable": "#ffa500",
        "tag_custom": "#e0ffe0",
        # Keyword colors
        "keyword_hit": "#ffffe0",
        "keyword_hit_alt": "#9fe780",
        # Sender colors
        "sender1": "#f3f6f4",
        "sender2": "#9fc5e8",
        # Main window tabs — active tab pops vs inactive strip
        "tab_bar_active_bg": "#c4daf0",
        "tab_bar_active_frame": "#1565c0",
        "tab_bar_inactive_bg": "#dfe4ea",
    }

    DARK_THEME = {
        "bg_main": "#2b2b2b",
        "bg_widget": "#3c3c3c",
        "bg_alternate": "#404040",
        "bg_dialog": "#2b2b2b",
        "text_primary": "#e0e0e0",
        "text_table": "#e0e0e0",
        "text_secondary": "#d0d0d0",
        "border": "#555555",
        "cell_border": "#ff0000",
        "button_hover": "#505050",
        "button_bg": "#3c3c3c",
        "tag_csam": "#cc0000",
        "tag_evidence": "#cc6600",
        "tag_interest": "#cccc00",
        "tag_child_notable": "#ff8c00",
        "tag_custom": "#4a6a4a",
        "keyword_hit": "#6a6a4a",
        "keyword_hit_alt": "#5a8a4a",
        "sender1": "#4a4c4a",
        "sender2": "#4a5a6a",
        "tab_bar_active_bg": "#455a64",
        "tab_bar_active_frame": "#4fc3f7",
        "tab_bar_inactive_bg": "#333333",
    }

    def __init__(self, dark_mode: bool = False):
        self.dark_mode = dark_mode
        self.colors = self.DARK_THEME if dark_mode else self.LIGHT_THEME
        self.custom_colors_light: dict[str, str] = {}
        self.custom_colors_dark: dict[str, str] = {}

    def get_all_color_keys(self) -> list[str]:
        return list(self.LIGHT_THEME.keys())

    def load_custom_colors(self, *, light: dict[str, str] | None = None, dark: dict[str, str] | None = None) -> None:
        if light is not None:
            self.custom_colors_light = dict(light)
        if dark is not None:
            self.custom_colors_dark = dict(dark)

    def get_custom_colors(self) -> dict[str, dict[str, str]]:
        return {"light": dict(self.custom_colors_light), "dark": dict(self.custom_colors_dark)}

    def set_custom_color(self, key: str, color_hex: str, *, dark_mode: bool | None = None) -> None:
        dm = self.dark_mode if dark_mode is None else dark_mode
        if dm:
            self.custom_colors_dark[key] = color_hex
        else:
            self.custom_colors_light[key] = color_hex

    def reset_custom_colors(self, *, dark_mode: bool | None = None) -> None:
        if dark_mode is None:
            self.custom_colors_light = {}
            self.custom_colors_dark = {}
        elif dark_mode:
            self.custom_colors_dark = {}
        else:
            self.custom_colors_light = {}

    def get_color(self, key: str) -> str:
        if self.dark_mode and key in self.custom_colors_dark:
            return self.custom_colors_dark[key]
        if (not self.dark_mode) and key in self.custom_colors_light:
            return self.custom_colors_light[key]
        return self.colors.get(key, "#000000")

    def get_stylesheet(self) -> str:
        bg_main = self.get_color("bg_main")
        bg_widget = self.get_color("bg_widget")
        text = self.get_color("text_primary")
        text_secondary = self.get_color("text_secondary")
        border = self.get_color("border")
        btn_bg = self.get_color("button_bg")
        btn_hover = self.get_color("button_hover")
        tab_active_bg = self.get_color("tab_bar_active_bg")
        tab_active_frame = self.get_color("tab_bar_active_frame")
        tab_inactive_bg = self.get_color("tab_bar_inactive_bg")

        return f"""
            QMainWindow {{ background-color: {bg_main}; color: {text}; }}
            QWidget {{ background-color: {bg_widget}; color: {text}; }}
            QToolBar {{ background-color: {bg_widget}; border-bottom: 1px solid {border}; }}
            QMenuBar {{ background-color: {bg_widget}; color: {text}; }}
            QMenu {{ background-color: {bg_widget}; color: {text}; border: 1px solid {border}; }}
            QMenu::item:selected {{ background-color: {btn_hover}; }}

            QPushButton {{
                background-color: {btn_bg};
                color: {text};
                border: 1px solid {border};
                padding: 5px;
            }}
            QPushButton:hover {{ background-color: {btn_hover}; }}

            QLineEdit, QTextEdit, QPlainTextEdit {{
                background-color: {bg_widget};
                color: {text};
                border: 1px solid {border};
            }}

            QComboBox {{
                background-color: {bg_widget};
                color: {text};
                border: 1px solid {border};
                padding: 2px;
            }}

            QHeaderView::section {{
                background-color: {bg_widget};
                color: {text};
                border: 1px solid {border};
                padding: 4px;
            }}

            QTabWidget::pane {{ border: 1px solid {border}; }}
            QTabBar::tab {{
                min-height: 52px;
                min-width: 96px;
                padding: 14px 26px;
                font-size: 26px;
                font-weight: bold;
            }}
            QTabBar {{
                font-size: 26px;
                font-weight: bold;
            }}

            QTabWidget#xparser_main_tabs::pane {{
                border-top: none;
                border-left: 1px solid {border};
                border-right: 1px solid {border};
                border-bottom: 1px solid {border};
            }}
            QTabBar#xparser_main_tab_bar {{
                background-color: {tab_inactive_bg};
                border-bottom: 1px solid {border};
            }}
            QTabBar#xparser_main_tab_bar::tab:!selected {{
                background-color: {tab_inactive_bg};
                color: {text_secondary};
                border: 1px solid {border};
                margin-right: 1px;
            }}
            QTabBar#xparser_main_tab_bar::tab:selected {{
                background-color: {tab_active_bg};
                color: {text};
                border: 2px solid {tab_active_frame};
                padding: 12px 24px;
                margin-bottom: -1px;
            }}
        """

    def get_dialog_stylesheet(self) -> str:
        # For now, reuse main stylesheet; Snapchat had a slightly different one.
        return self.get_stylesheet()

