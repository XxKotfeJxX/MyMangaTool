from __future__ import annotations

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


def pil_mask_to_qimage(pil_image) -> QImage:
    """Convert a Photoshop L mask while keeping its values in Qt alpha.

    The general ``pil_to_qimage`` conversion intentionally makes an opaque
    RGBA image. A layer mask needs the opposite representation: white/black
    values must become alpha 255/0 so ``DestinationIn`` can apply it.
    """

    mask = pil_image.convert("L")
    rgba = mask.convert("RGBA")
    rgba.putalpha(mask)
    return pil_to_qimage(rgba)


def qimage_to_pil(image: QImage):
    from PIL import Image

    if image.isNull():
        return Image.new("RGBA", (0, 0))

    # PNG encode/decode used to make every PSD layer pay both a compression
    # cost and several full-size transient allocations.  A normalized Qt
    # buffer can be handed straight to Pillow; copy once so the returned PIL
    # image does not depend on the local QImage's lifetime.
    normalized = image.convertToFormat(QImage.Format.Format_RGBA8888)
    view = Image.frombuffer(
        "RGBA",
        (normalized.width(), normalized.height()),
        normalized.constBits(),
        "raw",
        "RGBA",
        normalized.bytesPerLine(),
        1,
    )
    return view.copy()


def qimage_to_pil_mask(image: QImage):
    """Return the alpha channel written by :func:`pil_mask_to_qimage`."""

    return qimage_to_pil(image).getchannel("A")
