#!/usr/bin/env python
"""
Generates resources/icon.ico — the LingvoOS application icon.
Run once after cloning: python tools/create_icon.py
"""
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPixmap


def _make_png_bytes(size: int) -> bytes:
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#89B4FA"))
    painter.setPen(Qt.PenStyle.NoPen)
    m = max(1, size // 32)
    painter.drawEllipse(m, m, size - 2 * m, size - 2 * m)
    painter.setPen(QColor("#1E1E2E"))
    font = QFont("Segoe UI", max(6, int(size * 0.47)), QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), int(Qt.AlignmentFlag.AlignCenter), "L")
    painter.end()

    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    tmp.close()
    pixmap.save(tmp.name, "PNG")
    data = Path(tmp.name).read_bytes()
    os.unlink(tmp.name)
    return data


def _build_ico(entries: list[tuple[int, bytes]]) -> bytes:
    """Pack PNG images into ICO format. Windows Vista+ supports PNG-in-ICO."""
    count = len(entries)
    header = struct.pack("<HHH", 0, 1, count)
    entry_size = 16
    data_offset = 6 + count * entry_size

    dir_bytes = b""
    img_bytes = b""
    offset = data_offset
    for size, png in entries:
        w = 0 if size >= 256 else size   # 0 means 256 in ICO format
        h = 0 if size >= 256 else size
        # ICONDIRENTRY: width, height, colorcount, reserved, planes, bitcount, bytesInRes, offset
        dir_bytes += struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png), offset)
        img_bytes += png
        offset += len(png)

    return header + dir_bytes + img_bytes


def main() -> None:
    _app = QApplication.instance() or QApplication(sys.argv)  # держим живым: QPainter требует QApplication
    sizes = [16, 32, 48, 64, 128, 256]
    entries = [(s, _make_png_bytes(s)) for s in sizes]
    ico_data = _build_ico(entries)

    out = Path(__file__).resolve().parent.parent / "resources" / "icon.ico"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(ico_data)
    print(f"Created: {out}  ({len(ico_data):,} bytes)")


if __name__ == "__main__":
    main()
