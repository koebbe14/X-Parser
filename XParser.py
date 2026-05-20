import os
import sys

from x_parser.resource_path import resource_path
from x_parser.ui.main_window import XParserMainWindow


def main() -> int:
    # Deferred import: PyQt5 can be slow to import, keep entry simple.
    from PyQt5.QtGui import QIcon
    from PyQt5.QtWidgets import QApplication

    app = QApplication(sys.argv)
    icon_path = resource_path("XParsericon.ico")
    if os.path.isfile(icon_path):
        ic = QIcon(icon_path)
        app.setWindowIcon(ic)
    win = XParserMainWindow()
    if os.path.isfile(icon_path):
        win.setWindowIcon(QIcon(icon_path))
    win.showMaximized()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())

