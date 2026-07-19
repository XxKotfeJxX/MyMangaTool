from __future__ import annotations

import unittest

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QStyleOptionGraphicsItem

from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.views.text_editor_item import TextEditorItem


_APP = QApplication.instance() or QApplication([])


def _outside_stroke(size: int) -> LayerStyle:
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


def _editor(*, styled: bool) -> TextEditorItem:
    item = TextEditorItem()
    item.document().setDocumentMargin(0)
    font = QFont("Arial")
    font.setPixelSize(48)
    item.setFont(font)
    item.setPlainText("M")
    item.setTextWidth(120)
    item.setPos(80, 30)
    item.setTransformOriginPoint(60, 45)
    item.set_frame_rect(QRectF(0, 0, 120, 90))
    item.set_canvas_rect(QRectF(0, 0, 120, 120))
    if styled:
        item.set_vector_style_effects(
            [_outside_stroke(100)],
            TextAntiAliasMode.SMOOTH,
            QColor("#202020"),
        )
    return item


def _render(item: TextEditorItem) -> QImage:
    image = QImage(240, 180, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setWorldTransform(item.sceneTransform())
    item.paint(painter, QStyleOptionGraphicsItem())
    painter.end()
    return image


class TextEditorCanvasClipTests(unittest.TestCase):
    def test_text_content_is_hidden_outside_canvas_but_editor_frame_remains(self) -> None:
        for styled in (False, True):
            with self.subTest(styled=styled):
                image = _render(_editor(styled=styled))

                # Headless Qt installations can have an empty font database,
                # in which case the fallback glyph is a hollow box.  Check a
                # small interior region instead of depending on one glyph
                # pixel that may legitimately be transparent.
                visible_text_pixels = sum(
                    image.pixelColor(x, y).alpha() > 0
                    for y in range(35, 90)
                    for x in range(85, 119)
                )
                self.assertGreater(visible_text_pixels, 0)
                self.assertEqual(0, image.pixelColor(130, 70).alpha())
                self.assertEqual(0, image.pixelColor(170, 70).alpha())

                # The top-right resize handle is outside the canvas and must
                # remain visible even though text and effects are clipped.
                self.assertGreater(image.pixelColor(200, 30).alpha(), 0)

    def test_large_preview_buffer_is_limited_to_visible_canvas_area(self) -> None:
        item = _editor(styled=True)
        _render(item)

        preview = item._preview_cache_rect
        canvas_local_bounds = item._canvas_clip_path().boundingRect()
        self.assertTrue(canvas_local_bounds.contains(preview))
        self.assertLessEqual(item._preview_cache.width() * item._preview_cache.height(), 120 * 120)

    def test_rotated_style_content_uses_exact_canvas_clip(self) -> None:
        item = _editor(styled=True)
        item.setRotation(27)
        image = QImage(240, 180, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)

        painter = QPainter(image)
        painter.setWorldTransform(item.sceneTransform())
        item._clip_content_to_canvas(painter)
        item._paint_vector_style_effects(painter)
        painter.end()

        visible_inside = 0
        for y in range(image.height()):
            for x in range(image.width()):
                alpha = image.pixelColor(x, y).alpha()
                if x < 120 and y < 120:
                    visible_inside += int(alpha > 0)
                else:
                    self.assertEqual(0, alpha)
        self.assertGreater(visible_inside, 0)


if __name__ == "__main__":
    unittest.main()
