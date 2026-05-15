"""Snapchat-matched thumbnail blur using OpenCV (same kernel/sigma as SnapchatParser)."""

from __future__ import annotations

import os
import tempfile

from PyQt5.QtGui import QPixmap

# Parity with SnapchatParser_v2.4.py
BLUR_KERNEL_SIZE = (401, 401)
BLUR_SIGMA = 93

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None  # type: ignore


def apply_snapchat_blur(pixmap: QPixmap) -> QPixmap:
    """Scale pixmap → temp JPEG → cv2 GaussianBlur → QPixmap (matches Snapchat flow)."""
    if cv2 is None or pixmap.isNull():
        return pixmap
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp_path = tmp.name
        pixmap.save(tmp_path, "JPG")
        img = cv2.imread(tmp_path)
        if img is None:
            return pixmap
        blurred = cv2.GaussianBlur(img, BLUR_KERNEL_SIZE, BLUR_SIGMA)
        cv2.imwrite(tmp_path, blurred)
        out = QPixmap(tmp_path)
        return out if not out.isNull() else pixmap
    except Exception:
        return pixmap
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
