from __future__ import annotations

import unittest

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from my_manga_tool.models.layer import LayerModel, LayerTransform
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.services.document_renderer import LayerRender
from my_manga_tool.services.text_layer_vector_renderer import TextLayerVectorRenderer
from my_manga_tool.views.layer_graphics_item import _source_canvas_bounds


def _outside_stroke(size: int = 53) -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.STROKE,
        enabled=True,
        settings={
            "size": size,
            "position": "outside",
            "fill_type": "solid",
            "color": "#36c28f",
            "opacity": 100,
        },
    )


def _render_scrolled(
    renderer: TextLayerVectorRenderer,
    path: QPainterPath,
    *,
    scroll_x: float,
    zoom: float = 1.0,
) -> QImage:
    image = QImage(320, 220, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.translate(-scroll_x, 0.0)
    painter.scale(zoom, zoom)
    renderer.paint_path(
        painter,
        path,
        QRectF(0, 0, 1000, 220),
        QColor("#202830"),
        [_outside_stroke()],
        TextAntiAliasMode.SMOOTH,
        effects_only=True,
        raster_clip_bounds=QRectF(0, 0, 1000, 220),
    )
    painter.end()
    return image


class TextStyleScrollZoomCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = QPainterPath()
        self.path.addRoundedRect(QRectF(180, 70, 620, 80), 18, 18)
        self.renderer = TextLayerVectorRenderer()

    def test_scroll_reuses_one_stable_wide_style_buffer(self) -> None:
        first = _render_scrolled(self.renderer, self.path, scroll_x=0)
        self.assertEqual(1, len(self.renderer._large_outside_stroke_cache))
        first_cache_key = self.renderer._large_outside_stroke_cache[0][-1].cacheKey()

        second = _render_scrolled(self.renderer, self.path, scroll_x=240)

        self.assertEqual(1, len(self.renderer._large_outside_stroke_cache))
        self.assertEqual(
            first_cache_key,
            self.renderer._large_outside_stroke_cache[0][-1].cacheKey(),
        )
        self.assertGreater(
            sum(
                first.pixelColor(x, y).alpha() > 0
                for y in range(first.height())
                for x in range(first.width())
            ),
            0,
        )
        self.assertGreater(
            sum(
                second.pixelColor(x, y).alpha() > 0
                for y in range(second.height())
                for x in range(second.width())
            ),
            0,
        )

    def test_zoom_builds_one_resolution_then_reuses_it_when_returning(self) -> None:
        _render_scrolled(self.renderer, self.path, scroll_x=0, zoom=1.0)
        _render_scrolled(self.renderer, self.path, scroll_x=120, zoom=1.33)
        self.assertEqual(2, len(self.renderer._large_outside_stroke_cache))

        original_keys = {
            entry[-1].cacheKey()
            for entry in self.renderer._large_outside_stroke_cache
        }
        _render_scrolled(self.renderer, self.path, scroll_x=40, zoom=1.0)

        self.assertEqual(2, len(self.renderer._large_outside_stroke_cache))
        self.assertEqual(
            original_keys,
            {
                entry[-1].cacheKey()
                for entry in self.renderer._large_outside_stroke_cache
            },
        )

    def test_stable_buffer_is_clipped_to_canvas_before_allocation(self) -> None:
        _render_scrolled(self.renderer, self.path, scroll_x=0)
        cached_bounds = self.renderer._large_outside_stroke_cache[0][-2]

        self.assertTrue(QRectF(0, 0, 1000, 220).contains(cached_bounds))
        cached_image = self.renderer._large_outside_stroke_cache[0][-1]
        self.assertLessEqual(cached_image.width() * cached_image.height(), 4_000_000)

    def test_layer_item_maps_canvas_clip_into_stable_source_coordinates(self) -> None:
        source = QImage(200, 100, QImage.Format.Format_ARGB32_Premultiplied)
        layer = LayerModel(
            "Text preview",
            source,
            LayerTransform(
                center_x=150,
                center_y=100,
                width=200,
                height=100,
            ),
        )
        render = LayerRender(source, 30, 200, 100)

        source_clip = _source_canvas_bounds(
            layer,
            QRectF(0, 0, 300, 200),
            QRectF(20, 20, 260, 160),
            render,
        )

        self.assertAlmostEqual(-50.0, source_clip.left())
        self.assertAlmostEqual(-50.0, source_clip.top())
        self.assertAlmostEqual(300.0, source_clip.width())
        self.assertAlmostEqual(200.0, source_clip.height())


if __name__ == "__main__":
    unittest.main()
