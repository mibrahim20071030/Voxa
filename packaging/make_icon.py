"""Writes Voxa's icon as an .ico file: `python packaging/make_icon.py build/voxa.ico`. voxa.spec calls it."""
import os
import struct
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # it draws, but shows nothing
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QBuffer
from PySide6.QtGui import QGuiApplication

from voxa.ui.icons import APP_ICON_SIZES, app_icon


def png(size: int) -> bytes:
    buffer = QBuffer()
    app_icon().pixmap(size, size).save(buffer, "PNG")
    return bytes(buffer.data())


def ico(images: dict[int, bytes]) -> bytes:
    """A short list of the images, followed by the images themselves. A size of 256 is written as 0."""
    start = 6 + 16 * len(images)
    entries, body = b"", b""
    for size, image in images.items():
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), start + len(body))
        body += image
    return struct.pack("<HHH", 0, 1, len(images)) + entries + body


if __name__ == "__main__":
    app = QGuiApplication([])
    target = Path(sys.argv[1])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(ico({size: png(size) for size in APP_ICON_SIZES}))
