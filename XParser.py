import sys

from x_parser.ui.main_window import XParserMainWindow


def main() -> int:
    # Deferred import: PyQt5 can be slow to import, keep entry simple.
    from PyQt5.QtWidgets import QApplication

    app = QApplication(sys.argv)
    win = XParserMainWindow()
    win.showMaximized()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())

