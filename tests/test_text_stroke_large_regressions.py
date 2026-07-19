from __future__ import annotations

from collections import deque
import unittest

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.services.text_layer_vector_renderer import TextLayerVectorRenderer


FILL_COLOR = QColor("#203040")
STROKE_COLOR = QColor("#36c28f")
OVERLAY_COLOR = QColor("#cf4dce")


def _outside_stroke(size: int, *, opacity: int = 100) -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.STROKE,
        enabled=True,
        settings={
            "size": size,
            "position": "outside",
            "fill_type": "solid",
            "color": STROKE_COLOR.name(),
            "opacity": opacity,
        },
    )


def _color_overlay(opacity: int, *, color: QColor = OVERLAY_COLOR) -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.COLOR_OVERLAY,
        enabled=True,
        settings={
            "color": color.name(),
            "opacity": opacity,
        },
    )


def _solid_glyph_path() -> QPainterPath:
    path = QPainterPath()
    path.addRect(QRectF(270, 210, 120, 190))
    path.addRect(QRectF(270, 350, 210, 50))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _curved_glyph_path() -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(270, 210, 120, 190))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _render_large_stroke(
    renderer: TextLayerVectorRenderer,
    *,
    size: int,
    fill_color: QColor,
    effects_only: bool,
) -> QImage:
    image = QImage(720, 620, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    renderer.paint_path(
        painter,
        _solid_glyph_path(),
        QRectF(image.rect()),
        fill_color,
        [_outside_stroke(size)],
        TextAntiAliasMode.SMOOTH,
        effects_only=effects_only,
    )
    painter.end()
    return image


def _render_curve_on_white(
    renderer: TextLayerVectorRenderer,
    *,
    size: int,
    fill_color: QColor,
    effects_only: bool,
    include_stroke: bool,
) -> QImage:
    image = QImage(720, 620, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)

    painter = QPainter(image)
    renderer.paint_path(
        painter,
        _curved_glyph_path(),
        QRectF(image.rect()),
        fill_color,
        [_outside_stroke(size)] if include_stroke else [],
        TextAntiAliasMode.SMOOTH,
        effects_only=effects_only,
    )
    painter.end()
    return image


def _render_curve_with_overlay(
    renderer: TextLayerVectorRenderer,
    *,
    size: int,
    stroke_opacity: int,
    overlay_opacity: int | None,
    overlay_color: QColor = OVERLAY_COLOR,
    fill_color: QColor = FILL_COLOR,
) -> QImage:
    image = QImage(720, 620, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)

    painter = QPainter(image)
    styles = [_outside_stroke(size, opacity=stroke_opacity)]
    if overlay_opacity is not None:
        styles.append(_color_overlay(overlay_opacity, color=overlay_color))

    renderer.paint_path(
        painter,
        _curved_glyph_path(),
        QRectF(image.rect()),
        fill_color,
        styles,
        TextAntiAliasMode.SMOOTH,
    )
    painter.end()
    return image


def _dotted_letter_path(image_size: int, dot_count: int) -> QPainterPath:
    center_x = image_size / 2.0
    center_y = image_size / 2.0
    path = QPainterPath()
    path.addRect(QRectF(center_x - 1.5, center_y - 1, 3, 22))
    if dot_count == 1:
        path.addEllipse(QRectF(center_x - 1.5, center_y - 9, 3, 3))
    else:
        path.addEllipse(QRectF(center_x - 4.5, center_y - 9, 3, 3))
        path.addEllipse(QRectF(center_x + 1.5, center_y - 9, 3, 3))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def _render_dotted_letter(dot_count: int, size: int) -> QImage:
    image_size = max(90, size * 2 + 90)
    image = QImage(
        image_size,
        image_size,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    TextLayerVectorRenderer().paint_path(
        painter,
        _dotted_letter_path(image_size, dot_count),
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


class LargeTextStrokeRegressionTests(unittest.TestCase):
    def test_large_outside_stroke_never_paints_inside_glyph(self) -> None:
        renderer = TextLayerVectorRenderer()
        transparent = QColor(0, 0, 0, 0)

        for size in (100, 200):
            for fill_color in (transparent, FILL_COLOR):
                for effects_only in (False, True):
                    with self.subTest(
                        size=size,
                        fill=fill_color.name(QColor.NameFormat.HexArgb),
                        effects_only=effects_only,
                    ):
                        image = _render_large_stroke(
                            renderer,
                            size=size,
                            fill_color=fill_color,
                            effects_only=effects_only,
                        )
                        expected = (
                            FILL_COLOR.rgba()
                            if fill_color.alpha() and not effects_only
                            else QColor(0, 0, 0, 0).rgba()
                        )

                        # Probe a core region of the vertical bar. A centered
                        # or incorrectly filled stroke produces a visible inner
                        # contour here when the radius is 100 px or more.
                        for y in range(260, 340, 8):
                            for x in range(300, 360, 8):
                                self.assertEqual(expected, image.pixelColor(x, y).rgba())

                        # Confirm that the outside part was actually rendered.
                        self.assertEqual(STROKE_COLOR.rgba(), image.pixelColor(220, 300).rgba())

    def test_large_outside_stroke_has_no_visible_inner_antialias_contour(self) -> None:
        renderer = TextLayerVectorRenderer()
        path = _curved_glyph_path()
        transparent = QColor(0, 0, 0, 0)

        for size in (100, 200):
            for fill_color, effects_only in (
                (transparent, False),
                (transparent, True),
                (FILL_COLOR, True),
            ):
                with self.subTest(
                    size=size,
                    fill=fill_color.name(QColor.NameFormat.HexArgb),
                    effects_only=effects_only,
                ):
                    baseline = _render_curve_on_white(
                        renderer,
                        size=size,
                        fill_color=fill_color,
                        effects_only=effects_only,
                        include_stroke=False,
                    )
                    stroked = _render_curve_on_white(
                        renderer,
                        size=size,
                        fill_color=fill_color,
                        effects_only=effects_only,
                        include_stroke=True,
                    )

                    max_delta = 0
                    bounds = path.boundingRect().toAlignedRect()
                    for y in range(bounds.top(), bounds.bottom() + 1):
                        for x in range(bounds.left(), bounds.right() + 1):
                            if not path.contains(QPointF(x + 0.5, y + 0.5)):
                                continue
                            expected = baseline.pixelColor(x, y)
                            actual = stroked.pixelColor(x, y)
                            max_delta = max(
                                max_delta,
                                abs(expected.red() - actual.red()),
                                abs(expected.green() - actual.green()),
                                abs(expected.blue() - actual.blue()),
                            )

                    self.assertLessEqual(max_delta, 16)

            # With identical opaque text/stroke colors the curved AA edge must
            # be a continuous solid area, not the pale one-pixel seam from two
            # independently rasterized boundaries.
            baseline = _render_curve_on_white(
                renderer,
                size=size,
                fill_color=STROKE_COLOR,
                effects_only=False,
                include_stroke=False,
            )
            stroked = _render_curve_on_white(
                renderer,
                size=size,
                fill_color=STROKE_COLOR,
                effects_only=False,
                include_stroke=True,
            )
            edge_pixels = 0
            max_seam_delta = 0
            bounds = path.boundingRect().toAlignedRect()
            for y in range(bounds.top(), bounds.bottom() + 1):
                for x in range(bounds.left(), bounds.right() + 1):
                    baseline_color = baseline.pixelColor(x, y)
                    if baseline_color in (QColor(Qt.GlobalColor.white), STROKE_COLOR):
                        continue
                    edge_pixels += 1
                    actual = stroked.pixelColor(x, y)
                    max_seam_delta = max(
                        max_seam_delta,
                        abs(STROKE_COLOR.red() - actual.red()),
                        abs(STROKE_COLOR.green() - actual.green()),
                        abs(STROKE_COLOR.blue() - actual.blue()),
                    )
            self.assertGreater(edge_pixels, 0)
            self.assertLessEqual(max_seam_delta, 16)

    def test_color_overlay_and_outside_stroke_share_one_clean_glyph_edge(self) -> None:
        renderer = TextLayerVectorRenderer()
        path = _curved_glyph_path()
        edge_bounds = path.boundingRect().adjusted(-4, -4, 4, 4).toAlignedRect()

        for size in (5, 100, 200):
            for overlay_opacity in (25, 50, 100):
                for overlay_color in (OVERLAY_COLOR, STROKE_COLOR):
                    with self.subTest(
                        size=size,
                        overlay_opacity=overlay_opacity,
                        overlay_color=overlay_color.name(),
                    ):
                        amount = overlay_opacity / 100.0
                        inverse = 1.0 - amount
                        premixed_fill = QColor.fromRgbF(
                            FILL_COLOR.redF() * inverse + overlay_color.redF() * amount,
                            FILL_COLOR.greenF() * inverse + overlay_color.greenF() * amount,
                            FILL_COLOR.blueF() * inverse + overlay_color.blueF() * amount,
                            FILL_COLOR.alphaF(),
                        )
                        reference = _render_curve_with_overlay(
                            renderer,
                            size=size,
                            stroke_opacity=100,
                            overlay_opacity=None,
                            fill_color=premixed_fill,
                        )
                        actual = _render_curve_with_overlay(
                            renderer,
                            size=size,
                            stroke_opacity=100,
                            overlay_opacity=overlay_opacity,
                            overlay_color=overlay_color,
                        )

                        # Compare both sides of the curved edge. This catches
                        # stroke color leaking inward and overlay color leaking
                        # outward from a second antialiased glyph pass.
                        max_delta = 0
                        for y in range(edge_bounds.top(), edge_bounds.bottom() + 1):
                            for x in range(edge_bounds.left(), edge_bounds.right() + 1):
                                expected = reference.pixelColor(x, y)
                                rendered = actual.pixelColor(x, y)
                                max_delta = max(
                                    max_delta,
                                    abs(expected.red() - rendered.red()),
                                    abs(expected.green() - rendered.green()),
                                    abs(expected.blue() - rendered.blue()),
                                    abs(expected.alpha() - rendered.alpha()),
                                )

                        self.assertLessEqual(max_delta, 2)
                        stroke_probe_x = int(path.boundingRect().left() - size / 2.0)
                        self.assertEqual(
                            STROKE_COLOR.rgba(),
                            actual.pixelColor(
                                stroke_probe_x,
                                int(path.boundingRect().center().y()),
                            ).rgba(),
                        )

    def test_outside_stroke_does_not_create_orbits_at_small_or_huge_sizes(self) -> None:
        for dot_count in (1, 2):
            for size in (5, 64, 100, 200):
                with self.subTest(dot_count=dot_count, size=size):
                    image = _render_dotted_letter(dot_count, size)
                    center = image.width() / 2.0
                    stroke_probe_x = int(center - size / 2.0 - 3)
                    self.assertEqual(
                        STROKE_COLOR.rgba(),
                        image.pixelColor(stroke_probe_x, int(center + 10)).rgba(),
                    )
                    visible_orbits = [
                        area for area in _enclosed_transparent_areas(image) if area > 1
                    ]
                    self.assertEqual([], visible_orbits)


if __name__ == "__main__":
    unittest.main()
