"""Shared Qt window chrome (e.g. remove title-bar "?" help on Windows dialogs)."""

from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication, QMessageBox, QWidget


def chrome_header_control_font(reference: QWidget | None = None) -> QFont:
    """Font for tab toolbar rows (labels, filtering buttons) aligned with Threads review controls."""
    base = reference.font() if reference is not None else QApplication.instance().font()
    f = QFont(base)
    if f.pointSizeF() > 0:
        f.setPointSizeF(max(13.0, f.pointSizeF() * 1.95))
    elif f.pointSize() > 0:
        f.setPointSize(max(13, int(round(f.pointSize() * 1.95))))
    else:
        f.setPointSize(14)
    return f


def strip_window_context_help(w: QWidget) -> None:
    w.setWindowFlags(w.windowFlags() & ~Qt.WindowContextHelpButtonHint)


def message_information(parent: QWidget | None, title: str, text: str) -> None:
    m = QMessageBox(QMessageBox.Information, title, text, QMessageBox.Ok, parent)
    strip_window_context_help(m)
    m.exec_()


def message_warning(parent: QWidget | None, title: str, text: str) -> None:
    m = QMessageBox(QMessageBox.Warning, title, text, QMessageBox.Ok, parent)
    strip_window_context_help(m)
    m.exec_()


def message_critical(parent: QWidget | None, title: str, text: str) -> None:
    m = QMessageBox(QMessageBox.Critical, title, text, QMessageBox.Ok, parent)
    strip_window_context_help(m)
    m.exec_()


def message_question(
    parent: QWidget | None,
    title: str,
    text: str,
    buttons: QMessageBox.StandardButton = QMessageBox.Yes | QMessageBox.No,
    default_button: QMessageBox.StandardButton = QMessageBox.No,
) -> int:
    m = QMessageBox(QMessageBox.Question, title, text, buttons, parent)
    m.setDefaultButton(default_button)
    strip_window_context_help(m)
    return m.exec_()
