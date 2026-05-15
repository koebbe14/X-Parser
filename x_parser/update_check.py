"""GitHub release check for newer X Parser builds."""

from __future__ import annotations

import json
import re

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt5.QtWidgets import QMessageBox

GITHUB_REPO = "koebbe14/X-Parser"
API_LATEST_RELEASE = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
FALLBACK_RELEASES_PAGE = "https://github.com/koebbe14/X-Parser/releases"


def _digits_prefix(chunk: str) -> int:
    m = re.match(r"^(\d+)", chunk.strip())
    return int(m.group(1)) if m else 0


def version_tuple(version: str) -> tuple[int, ...]:
    """Rough semver-ish tuple for comparisons (drops pre-release suffixes after first '-')."""
    v = str(version or "").strip().lstrip("vV")
    if not v:
        return (0,)
    base = v.split("-", 1)[0].split("+", 1)[0].strip(".")
    if not base:
        return (0,)
    parts = [_digits_prefix(p) for p in base.split(".") if p]
    return tuple(parts) if parts else (0,)


def is_remote_newer(local_version: str, remote_tag_name: str) -> bool:
    rt = remote_tag_name or ""
    lt = version_tuple(local_version)
    rt_parts = version_tuple(rt)
    return rt_parts > lt


def _network_manager(parent) -> QNetworkAccessManager:
    nam = getattr(parent, "_xparser_update_nam", None)
    if nam is None:
        nam = QNetworkAccessManager(parent)
        setattr(parent, "_xparser_update_nam", nam)
    return nam


def begin_update_check(parent, *, silent: bool, current_version: str) -> None:
    """Fetch GitHub `/releases/latest` and notify if a newer semver tag exists."""
    nam = _network_manager(parent)
    req = QNetworkRequest(QUrl(API_LATEST_RELEASE))
    req.setRawHeader(b"Accept", b"application/vnd.github+json")
    req.setRawHeader(b"User-Agent", b"X-Parser")

    reply = nam.get(req)

    def on_finished():
        try:
            _finish_update_check(reply, parent, silent=silent, current_version=current_version)
        finally:
            reply.deleteLater()

    reply.finished.connect(on_finished)


def _finish_update_check(reply: QNetworkReply, parent, *, silent: bool, current_version: str) -> None:
    if reply.error() != QNetworkReply.NoError:
        if not silent:
            QMessageBox.warning(
                parent,
                "Check for updates",
                "Could not reach GitHub to check for updates.\n\n"
                "Try again later, or visit the Releases page in your browser:\n"
                + FALLBACK_RELEASES_PAGE,
                QMessageBox.Ok,
            )
        return

    try:
        blob = reply.readAll().data().decode("utf-8", errors="replace")
        data = json.loads(blob)
    except Exception:
        if not silent:
            QMessageBox.warning(
                parent,
                "Check for updates",
                "Unexpected response while checking GitHub Releases.",
                QMessageBox.Ok,
            )
        return

    tag = str(data.get("tag_name") or "").strip()
    url = str(data.get("html_url") or "").strip()
    release_name = str(data.get("name") or tag or "").strip()
    if not url:
        url = FALLBACK_RELEASES_PAGE

    if not tag:
        if not silent:
            wb = QMessageBox(parent)
            wb.setIcon(QMessageBox.Warning)
            wb.setWindowTitle("Check for updates")
            wb.setTextFormat(Qt.RichText)
            wb.setText(
                "GitHub did not include a release version tag in its response.\n\n"
                f"<b>This copy:</b> {current_version}\n\n"
                "Use <b>Open Releases page</b> to verify whether a newer build is listed."
            )
            wb.setInformativeText("")
            open_btn = wb.addButton("Open Releases page", QMessageBox.AcceptRole)
            wb.addButton(QMessageBox.Close)
            wb.exec_()
            if wb.clickedButton() == open_btn:
                QDesktopServices.openUrl(QUrl(FALLBACK_RELEASES_PAGE))
        return

    if not is_remote_newer(current_version, tag):
        if not silent:
            info = QMessageBox(parent)
            info.setIcon(QMessageBox.Information)
            info.setWindowTitle("X Parser — Up to date")
            info.setTextFormat(Qt.RichText)
            info.setText(
                "You have the latest release we could verify from GitHub.\n\n"
                f"<b>This copy:</b> {current_version}\n"
                f"<b>Latest on GitHub:</b> {tag}"
            )
            info.exec_()
        return

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Information)
    box.setWindowTitle("Update available")
    box.setTextFormat(Qt.RichText)
    box.setText(
        f"A newer release of X Parser is listed on GitHub.\n\n"
        f"<b>This version:</b> {current_version}\n"
        f"<b>Latest release:</b> {release_name}"
    )
    box.setInformativeText("Open your browser to download the latest installer from the Releases page.")
    open_btn = box.addButton("Open download page", QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Close)
    box.exec_()

    if box.clickedButton() == open_btn:
        QDesktopServices.openUrl(QUrl(url))
