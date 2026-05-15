from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from PyQt5.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, QUrl
from PyQt5.QtGui import (
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QHelpEvent,
    QImage,
    QMouseEvent,
    QPainter,
    QPixmap,
    QFont,
)
from PyQt5.QtWidgets import QApplication, QLabel, QMenu, QStyledItemDelegate, QStyle, QStyleOptionViewItem

from .media_blur import apply_snapchat_blur

try:
    from PIL import Image, ImageOps
except Exception:  # pragma: no cover
    Image = None  # type: ignore
    ImageOps = None  # type: ignore

try:
    import pillow_heif  # noqa: F401

    pillow_heif.register_heif_opener()
except Exception:
    pass

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None  # type: ignore

IMAGE_EXT = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"})
VIDEO_EXT = frozenset({".mp4", ".webm", ".ogg", ".mov", ".avi", ".mkv"})
AUDIO_EXT = frozenset({".mp3", ".m4a", ".wav", ".aac", ".flac", ".opus", ".wma", ".aiff", ".caf"})


def _media_paths_equal(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    try:
        return Path(a).resolve() == Path(b).resolve()
    except Exception:
        pass
    try:
        return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))
    except Exception:
        return False


@dataclass
class MediaRenderState:
    blur_all: bool
    blurred_paths: set[str]


def _media_type_label(path: str) -> str:
    """Short UI label for file type (thumbnail corner or placeholder cell)."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".gif":
        return "GIF"
    if ext in VIDEO_EXT:
        return "VID"
    if ext in AUDIO_EXT:
        return "AUD"
    if ext in IMAGE_EXT:
        return "IMG"
    if ext:
        return (ext[1:] or "?").upper()[:4]
    return "FILE"


def _wants_pixmap_thumbnail(path: str) -> bool:
    ext = os.path.splitext(path)[1].lower()
    return ext in IMAGE_EXT or ext in VIDEO_EXT


class MediaThumbnailDelegate(QStyledItemDelegate):
    """
    Media thumbnails from `_media_paths`:
    - Images (correct RGB stride), GIF first frame, optional EXIF transpose
    - Video: sidecar *_thumb.jpg or cv2 first frame
    - Blur: OpenCV GaussianBlur matching Snapchat (401x401, sigma 93) on scaled thumb
    """

    COLS_PER_ROW = 3
    BASE_TILE_W = 144
    BASE_TILE_H = 108
    TILE_W = 144
    TILE_H = 108
    CELL_GAP = 6
    CELL_PAD = 6
    PREVIEW_MAX = 480
    CACHE_MAX = 360

    def __init__(
        self,
        parent=None,
        *,
        get_row_object,
        get_state,
        get_media_column,
        selection_bg_fn=None,
        get_selected_path=None,
        get_tags_for_path=None,
        get_tag_colors=None,
        enable_hover_preview: bool = True,
    ):
        super().__init__(parent)
        self._get_row_object = get_row_object
        self._get_state = get_state
        self._get_media_column = get_media_column
        self._selection_bg_fn = selection_bg_fn
        self._get_selected_path = get_selected_path
        self._get_tags_for_path = get_tags_for_path
        self._get_tag_colors = get_tag_colors
        self._thumb_cache: dict[tuple[str, bool], QPixmap] = {}
        self._view = parent
        self._enable_hover_preview = bool(enable_hover_preview)
        self._preview: QLabel | None = None
        if self._enable_hover_preview:
            self._preview = QLabel(None, Qt.ToolTip | Qt.FramelessWindowHint)
            self._preview.setObjectName("xparser_media_hover_preview")
            self._preview.setAttribute(Qt.WA_TranslucentBackground, False)
            self._preview.hide()
        self._last_hover_path: str | None = None
        self._fullsize_timer = QTimer(self)
        self._fullsize_timer.setSingleShot(True)
        self._fullsize_timer.timeout.connect(self._open_pending_fullsize)
        self._fullsize_pending: str | None = None
        if self._view is not None and self._enable_hover_preview:
            self._table_viewport(install_filter=True)

    def set_zoom(self, z: float) -> None:
        """Scale media tile size; call after a zoom change so layout matches font scaling."""
        z = max(0.5, min(3.0, float(z)))
        self.TILE_W = max(60, int(self.BASE_TILE_W * z))
        self.TILE_H = max(45, int(self.BASE_TILE_H * z))

    def invalidate_thumbnail_cache_for_paths(self, *paths: str) -> None:
        if not paths:
            return
        want = set(paths)
        for k in list(self._thumb_cache.keys()):
            if k[0] in want:
                del self._thumb_cache[k]

    def _table_viewport(self, *, install_filter: bool = False):
        """Return the table viewport, or None if the table was destroyed."""
        v = self._view
        if v is None:
            return None
        try:
            from PyQt5 import sip

            if sip.isdeleted(v):
                self._view = None
                return None
        except Exception:
            pass
        try:
            vp = v.viewport()
        except RuntimeError:
            self._view = None
            return None
        if install_filter:
            vp.installEventFilter(self)
        return vp

    def _media_col(self) -> int:
        try:
            return int(self._get_media_column())
        except Exception:
            return -1

    def eventFilter(self, obj, event):  # noqa: N802
        if not getattr(self, "_enable_hover_preview", False):
            return False
        vp = self._table_viewport()
        if vp is None or obj is not vp:
            return False
        et = event.type()
        if et in (QEvent.Leave, QEvent.HoverLeave):
            self._hide_preview()
            return False
        if et == QEvent.MouseMove:
            v = self._view
            if v is None:
                return False
            try:
                idx = v.indexAt(event.pos())
            except RuntimeError:
                self._view = None
                return False
            mc = self._media_col()
            if mc < 0 or not idx.isValid() or idx.column() != mc:
                self._hide_preview()
                return False
            path = self._path_at_viewport_pos(idx, event.pos())
            if path and path != self._last_hover_path:
                self._show_preview(path, event.globalPos())
            elif not path:
                self._hide_preview()
            return False
        return False

    def _hide_preview(self) -> None:
        if self._preview is not None:
            self._preview.hide()
        self._last_hover_path = None

    def _show_preview(self, path: str, global_pos: QPoint) -> None:
        if self._preview is None:
            return
        st = self._get_state()
        blurred = bool(st.blur_all or (path in st.blurred_paths))
        pm = self._pixmap_for(path, blurred, max_side=self.PREVIEW_MAX)
        if pm is None or pm.isNull():
            self._hide_preview()
            return
        if pm.width() > self.PREVIEW_MAX or pm.height() > self.PREVIEW_MAX:
            pm = pm.scaled(
                self.PREVIEW_MAX,
                self.PREVIEW_MAX,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        self._preview.setPixmap(pm)
        self._preview.adjustSize()
        self._last_hover_path = path
        pos = global_pos + QPoint(18, 18)
        self._preview.move(pos)
        self._preview.show()

    def _paths_for_row(self, row: int) -> list[str]:
        row_obj = self._get_row_object(row) or {}
        paths = row_obj.get("_media_paths") or []
        if isinstance(paths, str):
            paths = [paths]
        return list(paths)

    def _tags_for_thumb(self, row: int, path: str) -> set[str]:
        """Prefer row-embedded _path_tags (exact path keys); fallback to callback map."""
        row_obj = self._get_row_object(row) or {}
        pt = row_obj.get("_path_tags")
        if isinstance(pt, dict):
            raw = pt.get(path, pt.get(str(path)))
            if raw is not None:
                return set(raw) if not isinstance(raw, set) else set(raw)
        if callable(self._get_tags_for_path):
            try:
                return set(self._get_tags_for_path(path) or set())
            except Exception:
                return set()
        return set()

    def _cell_outer_rect(self, index) -> QRect | None:
        v = self._view
        if v is None or not index.isValid():
            return None
        try:
            return v.visualRect(index)
        except RuntimeError:
            return None

    def _path_at_pos_in_row_rect(self, row: int, local_pos: QPoint, rect: QRect) -> str | None:
        paths = self._paths_for_row(row)
        n = len(paths)
        if not n:
            return None
        # local_pos is relative to rect.topLeft(); build a local-coordinate target.
        target = QRect(
            self.CELL_PAD,
            self.CELL_PAD,
            rect.width() - self.CELL_PAD * 2,
            rect.height() - self.CELL_PAD * 2,
        )
        cols_fit = self._grid_cols_for_width(n, target.width())
        for i, path in enumerate(paths):
            if self._cell_rect_inner(target, i, n, cols=cols_fit).contains(local_pos):
                return path
        return None

    def _fullsize_pixmap(self, path: str) -> QPixmap | None:
        st = self._get_state()
        blurred = bool(st.blur_all or (path in st.blurred_paths))
        pm = self._decode_unblurred_pixmap(path, 8192)
        if pm is None or pm.isNull():
            return None
        if blurred:
            pm = apply_snapchat_blur(pm)
        return pm

    def _show_fullsize_image_dialog(self, path: str) -> None:
        from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QScrollArea, QVBoxLayout

        pm = self._fullsize_pixmap(path)
        if pm is None or pm.isNull():
            return
        parent = self._view
        dlg = QDialog(parent)
        try:
            from .qt_chrome import strip_window_context_help

            strip_window_context_help(dlg)
        except Exception:
            pass
        dlg.setWindowTitle(os.path.basename(path))
        layout = QVBoxLayout(dlg)
        scroll = QScrollArea(dlg)
        scroll.setWidgetResizable(True)
        lab = QLabel()
        lab.setPixmap(pm)
        lab.setAlignment(Qt.AlignCenter)
        scroll.setWidget(lab)
        layout.addWidget(scroll)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        close_btn = bb.button(QDialogButtonBox.Close)
        if close_btn is not None:
            close_btn.clicked.connect(dlg.reject)
        layout.addWidget(bb)
        pad_w, pad_h = 48, 120
        try:
            win = parent.window() if parent is not None else None
            screen = win.screen().availableGeometry() if win is not None and hasattr(win, "screen") else None
        except Exception:
            screen = None
        if screen is not None:
            dw = min(pm.width() + pad_w, screen.width() - 40)
            dh = min(pm.height() + pad_h, screen.height() - 40)
            dlg.resize(max(400, dw), max(300, dh))
        else:
            dlg.resize(min(1200, pm.width() + pad_w), min(900, pm.height() + pad_h))
        self._hide_preview()
        dlg.exec_()

    def _open_pending_fullsize(self) -> None:
        path = self._fullsize_pending
        self._fullsize_pending = None
        if path and os.path.isfile(path) and _wants_pixmap_thumbnail(path):
            self._show_fullsize_image_dialog(path)

    def _grid_cols_for_width(self, n: int, inner_width: int) -> int:
        """How many tiles fit in the available width (at current zoom)."""
        if n <= 0:
            return 1
        tile = max(1, int(self.TILE_W))
        gap = max(0, int(self.CELL_GAP))
        denom = tile + gap
        if denom <= 0:
            return min(int(n), 1)
        cols_fit = (max(0, int(inner_width)) + gap) // denom
        cols_fit = max(1, int(cols_fit))
        return min(int(n), cols_fit)

    def _grid_dims(self, n: int) -> tuple[int, int]:
        if n <= 0:
            return (1, 1)
        cols = min(self.COLS_PER_ROW, n)
        rows = (n + cols - 1) // cols
        return (cols, rows)

    def sizeHint(self, option, index):  # noqa: N802
        paths = self._paths_for_row(index.row())
        n = len(paths)
        if n == 0:
            return QSize(self.TILE_W + self.CELL_PAD * 2, 28)
        # Match the paint layout: use as many columns as fit the available width.
        inner_w = 0
        try:
            # Use the view's current column width (stable during resizeRowsToContents).
            v = self._view
            if v is not None and hasattr(v, "columnWidth") and index.isValid():
                inner_w = max(0, int(v.columnWidth(index.column())) - self.CELL_PAD * 2)
            else:
                inner_w = max(0, int(option.rect.width()) - self.CELL_PAD * 2)
        except Exception:
            inner_w = max(0, int(option.rect.width()) - self.CELL_PAD * 2) if hasattr(option, "rect") else 0
        cols = self._grid_cols_for_width(n, inner_w) if inner_w else min(self.COLS_PER_ROW, n)
        rows = (n + cols - 1) // cols if cols > 0 else n
        w = self.CELL_PAD * 2 + cols * self.TILE_W + (cols - 1) * self.CELL_GAP
        h = self.CELL_PAD * 2 + rows * self.TILE_H + (rows - 1) * self.CELL_GAP
        return QSize(w, h)

    def _pil_to_pixmap(self, im: Image.Image) -> QPixmap:
        w, h = im.size
        data = im.tobytes("raw", "RGB")
        qimg = QImage(data, w, h, w * 3, QImage.Format_RGB888)
        return QPixmap.fromImage(qimg)

    def _pil_decode_image(self, path: str, side: int) -> QPixmap | None:
        if Image is None:
            return None
        try:
            im = Image.open(path)
            try:
                im.seek(0)
            except Exception:
                pass
            im.load()
            if ImageOps is not None and hasattr(ImageOps, "exif_transpose"):
                try:
                    im = ImageOps.exif_transpose(im)
                except Exception:
                    pass
            im = im.convert("RGB")
            im.thumbnail((side, side))
            return self._pil_to_pixmap(im)
        except Exception:
            return None

    def _video_frame_pixmap(self, path: str, side: int) -> QPixmap | None:
        sidecar = path + "_thumb.jpg"
        if os.path.isfile(sidecar):
            pm = self._pil_decode_image(sidecar, side)
            if pm and not pm.isNull():
                return pm
            pm = QPixmap(sidecar)
            if not pm.isNull():
                return pm.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if cv2 is None:
            return None
        try:
            cap = cv2.VideoCapture(path)
            if not cap.isOpened():
                return None
            ret, frame = cap.read()
            cap.release()
            if not ret or frame is None:
                return None
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            if Image is not None:
                im = Image.fromarray(rgb)
                im.thumbnail((side, side))
                pm = self._pil_to_pixmap(im)
            else:
                h, w = rgb.shape[:2]
                data = rgb.tobytes()
                qimg = QImage(data, w, h, w * 3, QImage.Format_RGB888)
                pm = QPixmap.fromImage(qimg)
            if pm.isNull():
                return None
            try:
                d = os.path.dirname(path)
                if os.access(d, os.W_OK):
                    if Image is not None:
                        Image.fromarray(rgb).save(sidecar, "JPEG", quality=85)
                    else:
                        cv2.imwrite(sidecar, frame)
            except Exception:
                pass
            return pm
        except Exception:
            return None

    def _decode_unblurred_pixmap(self, path: str, side: int) -> QPixmap | None:
        if not os.path.exists(path):
            return None
        ext = os.path.splitext(path)[1].lower()
        if ext in VIDEO_EXT:
            return self._video_frame_pixmap(path, side)
        if ext in IMAGE_EXT:
            pm = self._pil_decode_image(path, side)
            if pm and not pm.isNull():
                return pm
            pm = QPixmap(path)
            if pm.isNull():
                return None
            return pm.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return None

    def _pixmap_for(self, path: str, blurred: bool, max_side: int | None = None) -> QPixmap | None:
        """Cache keyed by (path, blurred); preview uses max_side without cache."""
        key = (path, blurred)
        if max_side is None:
            if key in self._thumb_cache:
                return self._thumb_cache[key]
        side = int(max_side or self.CACHE_MAX)

        base = self._decode_unblurred_pixmap(path, side)
        if base is None or base.isNull():
            pm = QPixmap(self.TILE_W, self.TILE_H)
            pm.fill(Qt.transparent)
            if max_side is None:
                self._thumb_cache[key] = pm
            return pm

        if blurred:
            base = apply_snapchat_blur(base)

        if max_side is None:
            self._thumb_cache[key] = base
        return base

    def _cell_rect_inner(self, target: QRect, i: int, n: int, *, cols: int | None = None) -> QRect:
        cols_eff = int(cols) if cols is not None and int(cols) > 0 else self._grid_dims(n)[0]
        col = i % cols_eff
        row = i // cols_eff
        x = target.left() + col * (self.TILE_W + self.CELL_GAP)
        y = target.top() + row * (self.TILE_H + self.CELL_GAP)
        return QRect(x, y, self.TILE_W, self.TILE_H)

    def _draw_type_badge(
        self, painter: QPainter, cell: QRect, label: str, *, corner: bool
    ) -> None:
        painter.save()
        try:
            f = QFont(painter.font())
            f.setBold(True)
            f.setPointSize(7)
            painter.setFont(f)
            metrics = painter.fontMetrics()
            tw = metrics.horizontalAdvance(label) + 8
            th = metrics.height() + 4
            if corner:
                br = QRect(cell.right() - tw - 4, cell.bottom() - th - 4, tw, th)
            else:
                br = QRect(
                    cell.left() + (cell.width() - tw) // 2,
                    cell.bottom() - th - 6,
                    tw,
                    th,
                )
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 180))
            painter.drawRoundedRect(br, 3, 3)
            painter.setPen(Qt.white)
            painter.drawText(br, Qt.AlignCenter, label)
        finally:
            painter.restore()

    def paint(self, painter: QPainter, option, index):  # noqa: N802
        painter.save()
        try:
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            selected = bool(opt.state & QStyle.State_Selected)
            paths = self._paths_for_row(index.row())
            n = len(paths)
            if not n:
                rect = opt.rect
                bg = index.data(Qt.BackgroundRole)
                if selected:
                    fill = None
                    if self._selection_bg_fn is not None:
                        try:
                            fill = self._selection_bg_fn(opt)
                        except Exception:
                            fill = None
                    if fill is not None and fill.isValid():
                        painter.fillRect(rect, fill)
                    else:
                        painter.fillRect(rect, opt.palette.highlight())
                elif bg is not None:
                    try:
                        painter.fillRect(rect, bg)
                    except TypeError:
                        pass
                else:
                    opt.text = ""
                    style = opt.widget.style() if opt.widget else QApplication.style()
                    style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
                return
            rect = opt.rect

            bg = index.data(Qt.BackgroundRole)
            # Multi-thumb cells: one QModelIndex covers the whole grid row; do not paint
            # selection highlight over the entire rect (that highlights every thumbnail).
            # Per-thumb selection uses get_selected_path() + outline below.
            if selected:
                if n <= 1:
                    fill = None
                    if self._selection_bg_fn is not None:
                        try:
                            fill = self._selection_bg_fn(opt)
                        except Exception:
                            fill = None
                    if fill is not None and fill.isValid():
                        painter.fillRect(rect, fill)
                    else:
                        painter.fillRect(rect, opt.palette.highlight())
                elif bg is not None:
                    try:
                        painter.fillRect(rect, bg)
                    except TypeError:
                        pass
            elif bg is not None:
                try:
                    painter.fillRect(rect, bg)
                except TypeError:
                    pass

            target = QRect(
                rect.left() + self.CELL_PAD,
                rect.top() + self.CELL_PAD,
                rect.width() - self.CELL_PAD * 2,
                rect.height() - self.CELL_PAD * 2,
            )
            cols_fit = self._grid_cols_for_width(n, target.width())
            st = self._get_state()
            # Optional per-tile selection/tag visuals.
            try:
                selected_path = self._get_selected_path() if callable(self._get_selected_path) else None
            except Exception:
                selected_path = None
            try:
                tag_colors = dict(self._get_tag_colors() or {}) if callable(self._get_tag_colors) else {}
            except Exception:
                tag_colors = {}
            vfont = QFont(painter.font())
            vfont.setPointSize(8)
            painter.setFont(vfont)
            for i, path in enumerate(paths):
                cell = self._cell_rect_inner(target, i, n, cols=cols_fit)
                blurred = bool(st.blur_all or (path in st.blurred_paths))
                label = _media_type_label(path)

                if not _wants_pixmap_thumbnail(path):
                    if not selected:
                        if bg is not None:
                            try:
                                painter.fillRect(cell, bg)
                            except TypeError:
                                painter.fillRect(cell, QColor(243, 244, 248))
                        else:
                            painter.fillRect(cell, QColor(243, 244, 248))
                    painter.setPen(
                        opt.palette.highlightedText().color()
                        if selected
                        else QColor(72, 76, 88)
                    )
                    base = os.path.basename(path)
                    clip = base[:44] + "…" if len(base) > 44 else base
                    painter.drawText(
                        cell.adjusted(5, 5, -5, -5),
                        Qt.AlignTop | Qt.AlignLeft | Qt.TextWordWrap,
                        clip,
                    )
                    self._draw_type_badge(painter, cell, label, corner=False)
                    continue

                if not os.path.isfile(path):
                    if not selected:
                        if bg is not None:
                            try:
                                painter.fillRect(cell, bg)
                            except TypeError:
                                painter.fillRect(cell, QColor(255, 236, 236))
                        else:
                            painter.fillRect(cell, QColor(255, 236, 236))
                    painter.setPen(
                        opt.palette.highlightedText().color()
                        if selected
                        else QColor(120, 40, 40)
                    )
                    painter.drawText(cell, Qt.AlignCenter, f"{label}\n(missing)")
                    continue

                pm = self._pixmap_for(path, blurred)
                if pm and not pm.isNull():
                    scaled = pm.scaled(cell.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    x = cell.left() + (cell.width() - scaled.width()) // 2
                    y = cell.top() + (cell.height() - scaled.height()) // 2
                    painter.drawPixmap(x, y, scaled)
                    self._draw_type_badge(painter, cell, label, corner=True)
                else:
                    painter.setPen(
                        opt.palette.highlightedText().color()
                        if selected
                        else QColor(60, 60, 70)
                    )
                    painter.drawText(
                        cell,
                        Qt.AlignCenter,
                        os.path.splitext(os.path.basename(path))[1].upper() or label,
                    )

                # Tag border (per-thumb): row model carries _path_tags for reliable paint
                tags_for = self._tags_for_thumb(index.row(), path)

                border_hex = ""
                for t in ["CSAM", "Evidence", "Child Notable/Age Difficult", "Of Interest"]:
                    if t in tags_for and t in tag_colors:
                        border_hex = str(tag_colors.get(t) or "")
                        break
                if not border_hex:
                    for t in sorted(tags_for):
                        if t in tag_colors:
                            border_hex = str(tag_colors.get(t) or "")
                            break
                if tags_for and not border_hex:
                    border_hex = "#7e57c2"

                # Selection outline first; tag chroma stripe on top (high visibility).
                if selected_path and _media_paths_equal(str(path), str(selected_path)):
                    try:
                        mw = self._view.window() if self._view is not None else None
                        dark = bool(getattr(mw, "dark_mode", False))
                        oc = QColor("#ffffff") if dark else QColor("#111111")
                        painter.setPen(QPen(oc, 3))
                        painter.setBrush(Qt.NoBrush)
                        painter.drawRect(cell.adjusted(5, 5, -5, -5))
                    except Exception:
                        pass

                if border_hex:
                    try:
                        c = QColor(border_hex)
                        if c.isValid():
                            painter.save()
                            try:
                                painter.setPen(Qt.NoPen)
                                painter.setBrush(QColor(c.red(), c.green(), c.blue(), 220))
                                stripe = 8
                                painter.drawRect(cell.left(), cell.top(), cell.width(), stripe)
                                painter.drawRect(cell.left(), cell.bottom() - stripe + 1, cell.width(), stripe)
                                painter.drawRect(cell.left(), cell.top(), stripe, cell.height())
                                painter.drawRect(cell.right() - stripe + 1, cell.top(), stripe, cell.height())
                                painter.setPen(QPen(c, 3))
                                painter.setBrush(Qt.NoBrush)
                                painter.drawRect(cell.adjusted(1, 1, -2, -2))
                            finally:
                                painter.restore()
                    except Exception:
                        pass
        finally:
            painter.restore()

    def _path_at_pos(self, index, local_pos: QPoint) -> str | None:
        rect = self._cell_outer_rect(index)
        if rect is None:
            return None
        return self._path_at_pos_in_row_rect(index.row(), local_pos, rect)

    def _path_at_viewport_pos(self, index, viewport_pos: QPoint) -> str | None:
        rect = self._cell_outer_rect(index)
        if rect is None:
            return None
        rel = viewport_pos - rect.topLeft()
        return self._path_at_pos_in_row_rect(index.row(), rel, rect)

    def helpEvent(self, event: QHelpEvent, view, option, index):  # noqa: N802
        if isinstance(event, QHelpEvent) and index.isValid():
            p = self._path_at_viewport_pos(index, event.pos())
            if p:
                self._show_preview(p, event.globalPos())
                return True
        return super().helpEvent(event, view, option, index)

    def editorEvent(self, event, model, option, index):  # noqa: N802
        paths = self._paths_for_row(index.row())
        if not paths:
            return super().editorEvent(event, model, option, index)

        rect = option.rect
        rel = QPoint()
        if isinstance(event, QMouseEvent):
            rel = event.pos() - rect.topLeft()

        path_hit = self._path_at_pos_in_row_rect(index.row(), rel, rect)
        path = path_hit or paths[0]

        if event.type() == QEvent.MouseButtonDblClick:
            self._fullsize_timer.stop()
            self._fullsize_pending = None
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return True

        if event.type() == QEvent.MouseButtonRelease and isinstance(event, QMouseEvent):
            if event.button() == Qt.LeftButton and path_hit and _wants_pixmap_thumbnail(path_hit):
                self._fullsize_pending = path_hit
                self._fullsize_timer.start(320)
                return False

        if event.type() == QEvent.ContextMenu and isinstance(event, QContextMenuEvent):
            self._fullsize_timer.stop()
            self._fullsize_pending = None
            st = self._get_state()
            menu = QMenu()
            open_act = menu.addAction("Open This Media" if path_hit else "Open First Media")
            open_all = menu.addAction("Open All Media")
            menu.addSeparator()
            is_blurred = bool(path in st.blurred_paths)
            act = menu.addAction("Unblur This Media" if is_blurred else "Blur This Media")
            chosen = menu.exec_(event.globalPos())
            if chosen == act:
                mw = None
                try:
                    v = self._view
                    if v is not None:
                        mw = v.window()
                except Exception:
                    mw = None
                if mw is not None and hasattr(mw, "toggle_blurred_media_path"):
                    mw.toggle_blurred_media_path(path)
                else:
                    if is_blurred:
                        st.blurred_paths.discard(path)
                    else:
                        st.blurred_paths.add(path)
                    self.invalidate_thumbnail_cache_for_paths(path)
                    parent = self.parent()
                    if parent is not None:
                        parent.viewport().update()
                self._hide_preview()
                return True
            if chosen == open_act:
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
                return True
            if chosen == open_all:
                for p in paths:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(p))
                return True

        return super().editorEvent(event, model, option, index)


def viewport_pos_for_table_context_menu(table, pos: QPoint) -> QPoint:
    """customContextMenuRequested positions may be table-widget or viewport coords; indexAt needs viewport."""
    from PyQt5.QtWidgets import QTableView

    if not isinstance(table, QTableView):
        return pos
    if table.indexAt(pos).isValid():
        return pos
    mapped = table.viewport().mapFrom(table, pos)
    if table.indexAt(mapped).isValid():
        return mapped
    return pos


def _media_delegate_inner_for_column(table, col: int):
    del_wrap = table.itemDelegateForColumn(col)
    if del_wrap is None:
        return None
    # Our tables commonly wrap delegates:
    # SoftRowSelectionDelegate(_inner=BorderedCellDelegate(_html_delegate=MediaThumbnailDelegate))
    # but can also be plain MediaThumbnailDelegate. Walk the chain until we find a hit-tester.
    d = del_wrap
    seen: set[int] = set()
    while d is not None and id(d) not in seen:
        seen.add(id(d))
        if hasattr(d, "_path_at_viewport_pos"):
            return d
        # SoftRowSelectionDelegate
        d = getattr(d, "_inner", None) or getattr(d, "_html_delegate", None)
    return None


def blur_media_path_for_table_context_menu(table, model, pos: QPoint) -> str | None:
    """Path for Blur/Unblur in the table context menu: exact tile hit, else first path in media cell."""
    from PyQt5.QtWidgets import QTableView

    if not isinstance(table, QTableView):
        return None
    vp_pos = viewport_pos_for_table_context_menu(table, pos)
    idx = table.indexAt(vp_pos)
    if not idx.isValid():
        return None
    cols = getattr(model, "_columns", None)
    if not cols or not isinstance(cols, (list, tuple)):
        return None
    col_i = idx.column()
    if col_i < 0 or col_i >= len(cols) or cols[col_i] not in ("media", "thumbnail"):
        return None
    inner = _media_delegate_inner_for_column(table, col_i)
    if inner is not None:
        hit = inner._path_at_viewport_pos(idx, vp_pos)
        if hit:
            return hit
    row_obj = model.rowObject(idx.row()) if hasattr(model, "rowObject") else None
    if not isinstance(row_obj, dict):
        row_obj = {}
    paths = row_obj.get("_media_paths") or []
    if isinstance(paths, str):
        paths = [paths]
    if paths:
        return str(paths[0])
    return None



