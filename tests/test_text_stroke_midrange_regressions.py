from __future__ import annotations

from collections import deque
from math import hypot
from time import perf_counter
import unittest

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.services.text_layer_vector_renderer import TextLayerVectorRenderer


FILL_COLOR = QColor("#203040")
STROKE_COLOR = QColor("#36c28f")
MIDRANGE_SIZES = (30, 40, 53)
# Cover both ends of the reported 30..53 slowdown and the vector/raster
# transition. A one-pixel change must not bring back a different topology.
BOUNDARY_SIZES = (29, 30, 40, 53, 54, 63, 64)

CURVE_IMAGE_SIZE = 300
CURVE_CENTER_X = 145.0
CURVE_BODY_START_Y = 125.0
CURVE_BODY_END_Y = 220.0
CURVE_BODY_RADIUS = 12.0
CURVE_DOT_CENTER_Y = 85.0
CURVE_DOT_RADIUS = 10.0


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


def _curved_diacritic_path() -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(
        QRectF(
            CURVE_CENTER_X - CURVE_BODY_RADIUS,
            CURVE_BODY_START_Y - CURVE_BODY_RADIUS,
            CURVE_BODY_RADIUS * 2.0,
            CURVE_BODY_END_Y
            - CURVE_BODY_START_Y
            + CURVE_BODY_RADIUS * 2.0,
        ),
        CURVE_BODY_RADIUS,
        CURVE_BODY_RADIUS,
        Qt.SizeMode.AbsoluteSize,
    )
    path.addEllipse(
        QRectF(
            CURVE_CENTER_X - CURVE_DOT_RADIUS,
            CURVE_DOT_CENTER_Y - CURVE_DOT_RADIUS,
            CURVE_DOT_RADIUS * 2.0,
            CURVE_DOT_RADIUS * 2.0,
        )
    )
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _render_effects_only(path: QPainterPath, size: int) -> QImage:
    image = QImage(
        CURVE_IMAGE_SIZE,
        CURVE_IMAGE_SIZE,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    TextLayerVectorRenderer().paint_path(
        painter,
        path,
        QRectF(image.rect()),
        QColor(0, 0, 0, 0),
        [_outside_stroke(size)],
        TextAntiAliasMode.SMOOTH,
        effects_only=True,
    )
    painter.end()
    return image


def _analytic_outside_coverage(x: float, y: float, size: int) -> bool:
    nearest_body_y = min(
        CURVE_BODY_END_Y,
        max(CURVE_BODY_START_Y, y),
    )
    distance_to_body = hypot(x - CURVE_CENTER_X, y - nearest_body_y)
    distance_to_dot = hypot(x - CURVE_CENTER_X, y - CURVE_DOT_CENTER_Y)
    inside_glyph = (
        distance_to_body <= CURVE_BODY_RADIUS
        or distance_to_dot <= CURVE_DOT_RADIUS
    )
    inside_dilation = (
        distance_to_body <= CURVE_BODY_RADIUS + size
        or distance_to_dot <= CURVE_DOT_RADIUS + size
    )
    return inside_dilation and not inside_glyph


def _dotted_letter_path(image_size: int, dot_count: int) -> QPainterPath:
    center_x = image_size / 2.0
    center_y = image_size / 2.0
    path = QPainterPath()
    path.addRoundedRect(
        QRectF(center_x - 2.0, center_y - 1.0, 4.0, 28.0),
        2.0,
        2.0,
        Qt.SizeMode.AbsoluteSize,
    )
    if dot_count == 1:
        path.addEllipse(QRectF(center_x - 2.0, center_y - 12.0, 4.0, 4.0))
    else:
        path.addEllipse(QRectF(center_x - 5.0, center_y - 12.0, 4.0, 4.0))
        path.addEllipse(QRectF(center_x + 1.0, center_y - 12.0, 4.0, 4.0))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _render_dotted_letter(dot_count: int, size: int) -> QImage:
    image_size = max(180, size * 2 + 100)
    image = QImage(
        image_size,
        image_size,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    path = _dotted_letter_path(image_size, dot_count)

    painter = QPainter(image)
    TextLayerVectorRenderer().paint_path(
        painter,
        path,
        QRectF(image.rect()),
        FILL_COLOR,
        [_outside_stroke(size)],
        TextAntiAliasMode.SMOOTH,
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


def _complex_diacritic_text_path(glyph_count: int = 25) -> QPainterPath:
    path = QPainterPath()
    for index in range(glyph_count):
        x = 40.0 + (index % 10) * 44.0
        y = 60.0 + (index // 10) * 100.0
        path.addRoundedRect(
            QRectF(x, y, 24.0, 66.0),
            8.0,
            8.0,
            Qt.SizeMode.AbsoluteSize,
        )
        path.addEllipse(QRectF(x + 7.0, y - 20.0, 10.0, 10.0))
        path.addEllipse(QRectF(x + 4.0, y + 18.0, 16.0, 22.0))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _cold_render_duration(path: QPainterPath, size: int) -> float:
    image = QImage(540, 440, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer = TextLayerVectorRenderer()

    started_at = perf_counter()
    renderer.paint_path(
        painter,
        path,
        QRectF(image.rect()),
        FILL_COLOR,
        [_outside_stroke(size)],
        TextAntiAliasMode.SMOOTH,
    )
    painter.end()
    return perf_counter() - started_at


class MidrangeTextStrokeRegressionTests(unittest.TestCase):
    def test_midrange_and_boundaries_have_no_orbits_or_inner_stroke(self) -> None:
        curve = _curved_diacritic_path()

        for size in BOUNDARY_SIZES:
            with self.subTest(size=size, invariant="inner-stroke"):
                effects = _render_effects_only(curve, size)
                for y in range(140, 211, 10):
                    self.assertEqual(0, effects.pixelColor(145, y).alpha())
                self.assertEqual(0, effects.pixelColor(145, 85).alpha())
                self.assertGreaterEqual(
                    effects.pixelColor(int(133 - size / 2), 175).alpha(),
                    240,
                )

            for dot_count in (1, 2):
                with self.subTest(
                    size=size,
                    dot_count=dot_count,
                    invariant="orbit",
                ):
                    image = _render_dotted_letter(dot_count, size)
                    visible_orbits = [
                        area
                        for area in _enclosed_transparent_areas(image)
                        if area > 1
                    ]
                    self.assertEqual([], visible_orbits)

    def test_midrange_curves_match_supersampled_analytic_reference(self) -> None:
        path = _curved_diacritic_path()
        sample_offsets = tuple(
            ((sample_x + 0.5) / 4.0, (sample_y + 0.5) / 4.0)
            for sample_y in range(4)
            for sample_x in range(4)
        )

        for size in MIDRANGE_SIZES:
            with self.subTest(size=size):
                image = _render_effects_only(path, size)
                left = int(CURVE_CENTER_X - CURVE_DOT_RADIUS - size - 3)
                right = int(CURVE_CENTER_X + CURVE_DOT_RADIUS + size + 3)
                top = int(CURVE_DOT_CENTER_Y - CURVE_DOT_RADIUS - size - 3)
                bottom = int(CURVE_BODY_END_Y + CURVE_BODY_RADIUS + size + 3)
                total_delta = 0
                severe_deltas = 0
                pixel_count = 0

                for y in range(top, bottom):
                    for x in range(left, right):
                        covered_samples = sum(
                            _analytic_outside_coverage(
                                x + offset_x,
                                y + offset_y,
                                size,
                            )
                            for offset_x, offset_y in sample_offsets
                        )
                        expected_alpha = round(
                            255 * covered_samples / len(sample_offsets)
                        )
                        delta = abs(image.pixelColor(x, y).alpha() - expected_alpha)
                        total_delta += delta
                        severe_deltas += delta > 128
                        pixel_count += 1

                # The reference is an independent 4x4 analytic supersample of
                # the exact capsule/circle dilation. These tolerances allow the
                # intentional subpixel seam guard, but reject flattened curves,
                # missing lobes, and coarse low-resolution stroke masks.
                self.assertLessEqual(total_delta / pixel_count, 7.0)
                self.assertLessEqual(severe_deltas, 450)

    def test_midrange_cold_render_does_not_stall(self) -> None:
        # Warm up Qt's image/painter machinery outside the measured section.
        _cold_render_duration(_complex_diacritic_text_path(1), 5)
        path = _complex_diacritic_text_path()
        durations = {
            size: _cold_render_duration(path, size)
            for size in MIDRANGE_SIZES
        }

        # Four seconds for all three cold renders is deliberately much looser
        # than normal execution (<1 s total), while still catching the old
        # multi-second path-boolean stalls around 40..53 px.
        self.assertLess(
            sum(durations.values()),
            4.0,
            f"midrange cold renders stalled: {durations}",
        )


if __name__ == "__main__":
    unittest.main()
