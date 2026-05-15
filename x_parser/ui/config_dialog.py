from __future__ import annotations

from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication, QDialog, QDialogButtonBox, QPushButton, QVBoxLayout

from .qt_chrome import strip_window_context_help


def _larger_button_font(*, extra_pt: float = 3.0) -> QFont:
    app = QApplication.instance()
    f = QFont(app.font() if app is not None else QFont())
    if f.pointSizeF() > 0:
        f.setPointSizeF(f.pointSizeF() + extra_pt)
    elif f.pointSize() > 0:
        f.setPointSize(f.pointSize() + int(round(extra_pt)))
    else:
        f.setPointSize(14)
    return f


class ConfigurationDialog(QDialog):
    """Hub for color / keyword / tag settings (Snapchat-style single entry)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Configuration")
        self.resize(520, 320)
        self._parent_main = parent
        layout = QVBoxLayout(self)

        bf = _larger_button_font(extra_pt=3.0)
        b1 = QPushButton("Color Settings")
        b1.setFont(bf)
        b1.clicked.connect(self._colors)
        layout.addWidget(b1)

        b2 = QPushButton("Manage Keyword Lists")
        b2.setFont(bf)
        b2.clicked.connect(self._keywords)
        layout.addWidget(b2)

        b3 = QPushButton("Manage Tags and Hot Keys")
        b3.setFont(bf)
        b3.clicked.connect(self._tags)
        layout.addWidget(b3)

        layout.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

        if hasattr(parent, "theme_manager") and hasattr(parent, "dark_mode") and getattr(parent, "dark_mode", False):
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass

        for w in (b1, b2, b3):
            w.setFont(bf)
        for btn in bb.findChildren(QPushButton):
            btn.setFont(bf)

    def _colors(self):
        if self._parent_main and hasattr(self._parent_main, "show_color_settings"):
            self._parent_main.show_color_settings()

    def _keywords(self):
        if self._parent_main and hasattr(self._parent_main, "manage_keywords"):
            self._parent_main.manage_keywords()

    def _tags(self):
        if self._parent_main and hasattr(self._parent_main, "manage_tags_hotkeys"):
            self._parent_main.manage_tags_hotkeys()
