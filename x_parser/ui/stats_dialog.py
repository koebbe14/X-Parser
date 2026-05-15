from __future__ import annotations

from PyQt5.QtGui import QFont, QGuiApplication
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .qt_chrome import strip_window_context_help


class StatsDialog(QDialog):
    """Simple production stats: all conversations, current thread, tweets."""

    def __init__(self, *, parent, all_text: str, thread_text: str, tweets_text: str):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("Stats")
        self.setObjectName("xparser_dialog_stats")
        scr = QGuiApplication.primaryScreen()
        if parent is not None:
            try:
                wh = parent.window().windowHandle()
                if wh is not None and wh.screen() is not None:
                    scr = wh.screen()
            except Exception:
                pass
        if scr is not None:
            fg = scr.availableGeometry()
            step = max(40, min(fg.width(), fg.height()) // 18)
            inner = fg.adjusted(step, step, -step, -step)
            self.resize(inner.width(), inner.height())
            self.move(inner.topLeft())
        else:
            self.resize(1320, 900)

        tabs = QTabWidget()
        tabs.setObjectName("xparser_stats_tabs")
        _slug_by_title = {"All conversations": "all_conv", "Current thread": "thread", "Tweets": "tweets"}
        for title, body in (
            ("All conversations", all_text),
            ("Current thread", thread_text),
            ("Tweets", tweets_text),
        ):
            page = QWidget()
            lay = QVBoxLayout(page)
            br = QTextBrowser()
            slug = _slug_by_title.get(title, "stats")
            br.setObjectName(f"xparser_stats_browser_{slug}")
            bf = QFont(br.font())
            if bf.pointSizeF() > 0:
                bf.setPointSizeF(max(15.5, bf.pointSizeF() + 5.75))
            elif bf.pointSize() > 0:
                bf.setPointSize(max(15, bf.pointSize() + 5))
            else:
                bf.setPointSize(16)
            br.setFont(bf)
            br.setPlainText(body)
            lay.addWidget(br)
            tabs.addTab(page, title)

        root = QVBoxLayout(self)
        root.addWidget(tabs)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)
