from __future__ import annotations

from io import BytesIO

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage


def pil_to_qimage(pil_image) -> QImage:
    rgba = pil_image.convert("RGBA")
    width, height = rgba.size
    data = rgba.tobytes("raw", "RGBA")
    bytes_per_line = width * 4
    return QImage(
        data,
        width,
        height,
        bytes_per_line,
        QImage.Format.Format_RGBA8888,
    ).copy()


def qimage_to_pil(image: QImage):
    from PIL import Image

    byte_array = QByteArray()
    buffer = QBuffer(byte_array)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return Image.open(BytesIO(bytes(byte_array))).convert("RGBA")
