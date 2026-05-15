"""About and License dialogs for X Parser."""

from __future__ import annotations

from pathlib import Path

from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout

from .qt_chrome import strip_window_context_help

from .. import __version__ as _PKG_VERSION


def _license_agreement_candidate_paths() -> list[Path]:
    """Resolve possible locations of Parser_Program_License_Agreement.md."""
    here = Path(__file__).resolve()
    pkg_root = here.parent.parent  # x_parser/
    proj_root = pkg_root.parent  # repository root
    return [
        proj_root / "Parser_Program_License_Agreement.md",
        proj_root / "parser_program_license_agreement.md",
        pkg_root / "Parser_Program_License_Agreement.md",
    ]


def load_parser_program_license_agreement() -> str:
    for p in _license_agreement_candidate_paths():
        if p.is_file():
            return p.read_text(encoding="utf-8")
    tried = ", ".join(str(p) for p in _license_agreement_candidate_paths())
    return (
        "# Parser Program License Agreement\n\n"
        "The license file could not be found. Expected one of:\n\n"
        f"{tried}\n"
    )


_ABOUT_HTML = f"""\
<h2>X Parser</h2>
<p><b>Version</b> {_PKG_VERSION}</p>
<p>Forensic review tool for X/Twitter responsive productions.</p>

<hr>

<h3>About the Developer</h3>
<p>Patrick Koebbe is an Internet Crimes Against Children (ICAC) Investigator
with expertise in digital forensics tools. This software was developed to
streamline X/Twitter data analysis in real-world investigations, enabling
investigators to efficiently review large productions, tag evidence, and
generate professional reports.</p>

<h3>Contact</h3>
<p>For support, feature requests, or collaborations:<br>
<a href="mailto:koebbe14@gmail.com">koebbe14@gmail.com</a></p>
"""


class LicenseDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("X Parser \u2014 Parser Program License Agreement")
        self.resize(1240, 1040)
        lay = QVBoxLayout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setMarkdown(load_parser_program_license_agreement())
        lay.addWidget(browser)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if (
            hasattr(parent, "theme_manager")
            and hasattr(parent, "dark_mode")
            and getattr(parent, "dark_mode", False)
        ):
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        strip_window_context_help(self)
        self.setWindowTitle("X Parser \u2014 About")
        self.resize(1040, 800)
        lay = QVBoxLayout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(_ABOUT_HTML)
        lay.addWidget(browser)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if (
            hasattr(parent, "theme_manager")
            and hasattr(parent, "dark_mode")
            and getattr(parent, "dark_mode", False)
        ):
            try:
                self.setStyleSheet(parent.theme_manager.get_dialog_stylesheet())
            except Exception:
                pass
