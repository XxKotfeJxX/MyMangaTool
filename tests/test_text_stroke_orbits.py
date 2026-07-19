from __future__ import annotations

from collections import deque
import unittest

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.services.text_layer_vector_renderer import TextLayerVectorRenderer


IMAGE_SIZE = 70
STROKE_COLOR = QColor("#36c28f")


def _synthetic_dotted_letter(dot_count: int) -> QPainterPath:
    path = QPainterPath()
    path.addRect(QRectF(32, 30, 3, 22))
    if dot_count == 1:
        path.addEllipse(QRectF(32, 22, 3, 3))
    else:
        path.addEllipse(QRectF(29, 22, 3, 3))
        path.addEllipse(QRectF(35, 22, 3, 3))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _render_outside_stroke(dot_count: int, size: int, same_color: bool) -> QImage:
    image = QImage(
        IMAGE_SIZE,
        IMAGE_SIZE,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)

    fill_color = QColor("#111111")
    stroke_color = fill_color if same_color else QColor("#e63246")
    style = LayerStyle(
        LayerStyleKind.STROKE,
        enabled=True,
        settings={
            "size": size,
            "position": "outside",
            "fill_type": "solid",
            "color": stroke_color.name(),
            "opacity": 100,
        },
    )

    painter = QPainter(image)
    TextLayerVectorRenderer().paint_path(
        painter,
        _synthetic_dotted_letter(dot_count),
        QRectF(image.rect()),
        fill_color,
        [style],
        TextAntiAliasMode.SMOOTH,
    )
    painter.end()
    return image


def _synthetic_l_path() -> QPainterPath:
    path = QPainterPath()
    path.addRect(QRectF(30, 20, 20, 50))
    path.addRect(QRectF(30, 52, 40, 18))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _render_transparent_l(*, effects_only: bool) -> QImage:
    image = QImage(100, 90, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    style = LayerStyle(
        LayerStyleKind.STROKE,
        enabled=True,
        settings={
            "size": 8,
            "position": "outside",
            "fill_type": "solid",
            "color": STROKE_COLOR.name(),
            "opacity": 100,
        },
    )

    painter = QPainter(image)
    TextLayerVectorRenderer().paint_path(
        painter,
        _synthetic_l_path(),
        QRectF(image.rect()),
        QColor(0, 0, 0, 0),
        [style],
        TextAntiAliasMode.SMOOTH,
        effects_only=effects_only,
    )
    painter.end()
    return image


def _enclosed_transparent_areas(image: QImage) -> list[int]:
    transparent = {
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() == 0
    }
    exterior: set[tuple[int, int]] = set()
    pending: deque[tuple[int, int]] = deque()

    for x in range(image.width()):
        for point in ((x, 0), (x, image.height() - 1)):
            if point in transparent and point not in exterior:
                exterior.add(point)
                pending.append(point)
    for y in range(image.height()):
        for point in ((0, y), (image.width() - 1, y)):
            if point in transparent and point not in exterior:
                exterior.add(point)
                pending.append(point)

    while pending:
        x, y = pending.popleft()
        for point in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if point in transparent and point not in exterior:
                exterior.add(point)
                pending.append(point)

    enclosed = transparent - exterior
    areas: list[int] = []
    while enclosed:
        start = enclosed.pop()
        component = {start}
        pending.append(start)
        while pending:
            x, y = pending.popleft()
            for point in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if point in enclosed:
                    enclosed.remove(point)
                    component.add(point)
                    pending.append(point)
        areas.append(len(component))
    return areas


class TextStrokeOrbitTests(unittest.TestCase):
    def test_thick_outside_stroke_does_not_create_orbits_around_dots(self) -> None:
        for dot_count in (1, 2):
            for size in (5, 6, 8):
                for same_color in (False, True):
                    with self.subTest(
                        dot_count=dot_count,
                        size=size,
                        same_color=same_color,
                    ):
                        image = _render_outside_stroke(dot_count, size, same_color)
                        visible_orbits = [
                            area for area in _enclosed_transparent_areas(image) if area > 1
                        ]
                        self.assertEqual([], visible_orbits)

    def test_outside_stroke_does_not_bleed_into_transparent_text(self) -> None:
        for effects_only in (False, True):
            with self.subTest(effects_only=effects_only):
                image = _render_transparent_l(effects_only=effects_only)

                for y in range(30, 48):
                    for x in range(34, 37):
                        self.assertEqual(0, image.pixelColor(x, y).alpha())

                for y in range(30, 48):
                    for x in range(24, 27):
                        self.assertEqual(
                            STROKE_COLOR.rgba(),
                            image.pixelColor(x, y).rgba(),
                        )


if __name__ == "__main__":
    unittest.main()
