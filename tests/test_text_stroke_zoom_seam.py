from __future__ import annotations

from math import ceil
import unittest

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.gradient import GradientValue
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.views.text_editor_item import TextEditorItem


_APP = QApplication.instance() or QApplication([])

ZOOMS = (0.25, 0.5, 0.67, 1.0, 1.25, 1.33, 1.5)
STROKE_SIZES = (*range(1, 11), 30, 53)
STROKE_COLOR = QColor("#36c28f")
PATH_LEFT = 120.3
PATH_TOP = 40.2
PATH_HEIGHT = 170.0


def _outside_stroke(size: int) -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.STROKE,
        enabled=True,
        settings={
            "size": size,
            "position": "outside",
            "fill_type": "solid",
            "color": STROKE_COLOR.name(),
            "opacity": 100,
        },
    )


def _color_overlay() -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.COLOR_OVERLAY,
        enabled=True,
        settings={"color": STROKE_COLOR.name(), "opacity": 100},
    )


def _gradient_overlay() -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.GRADIENT_OVERLAY,
        enabled=True,
        settings={
            "gradient": GradientValue.default().to_dict(),
            "opacity": 100,
        },
    )


def _render_editor_preview(
    zoom: float,
    stroke_size: int,
    overlay: LayerStyle,
) -> QImage:
    item = TextEditorItem()
    item.set_frame_rect(QRectF(20, 20, 300, 220))
    item.set_vector_style_effects(
        [_outside_stroke(stroke_size), overlay],
        TextAntiAliasMode.SMOOTH,
        QColor("#111111"),
    )

    text_path = QPainterPath()
    text_path.addRect(QRectF(PATH_LEFT, PATH_TOP, 100.0, PATH_HEIGHT))

    image = QImage(
        round(360 * zoom),
        round(260 * zoom),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.scale(zoom, zoom)
    preview = item._vector_preview_image(painter, text_path)
    painter.drawImage(item._preview_cache_rect, preview)
    painter.end()
    return image


def _minimum_inner_seam_alpha(
    image: QImage,
    zoom: float,
    stroke_size: int,
) -> int:
    # The row crosses a long, flat glyph edge. Exclude the outer antialiased
    # edge of the stroke; every remaining pixel belongs to either the outside
    # stroke or the glyph, so a lower alpha can only be an internal seam.
    y = round((PATH_TOP + PATH_HEIGHT / 2.0) * zoom)
    first_x = ceil((PATH_LEFT - stroke_size) * zoom + 1.05)
    last_x = int(PATH_LEFT * zoom + 1.05)
    alphas = [
        image.pixelColor(x, y).alpha()
        for x in range(first_x, last_x + 1)
        if 0 <= x < image.width()
    ]
    return min(alphas, default=255)


class TextStrokeZoomSeamTests(unittest.TestCase):
    def test_preview_scale_uses_exact_zoom_and_screen_dpr(self) -> None:
        item = TextEditorItem()
        bounds = QRectF(0, 0, 200, 120)
        image = QImage(800, 600, QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(1.5)
        painter = QPainter(image)
        painter.scale(1.33, 1.33)
        scale = item._device_scale(painter, bounds)
        painter.end()
        self.assertAlmostEqual(scale, 1.995)

    def test_color_overlay_has_no_zoom_dependent_stroke_seam(self) -> None:
        for size in STROKE_SIZES:
            for zoom in ZOOMS:
                with self.subTest(size=size, zoom=zoom):
                    image = _render_editor_preview(zoom, size, _color_overlay())
                    self.assertGreaterEqual(
                        _minimum_inner_seam_alpha(image, zoom, size),
                        248,
                    )

    def test_gradient_overlay_keeps_the_same_clean_boundary(self) -> None:
        # Exercise both sides of the vector/raster boundary and the formerly
        # failing wide-stroke phase at 53 px / 67% without duplicating the full
        # color-overlay matrix.
        for size, zoom in ((4, 0.67), (5, 0.67), (5, 1.33), (53, 0.67)):
            with self.subTest(size=size, zoom=zoom):
                image = _render_editor_preview(zoom, size, _gradient_overlay())
                self.assertGreaterEqual(
                    _minimum_inner_seam_alpha(image, zoom, size),
                    248,
                )


if __name__ == "__main__":
    unittest.main()
