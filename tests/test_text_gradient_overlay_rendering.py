from __future__ import annotations

import unittest

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QBrush, QImage, QLinearGradient, QPainter, QPainterPath, QPen

from my_manga_tool.models.gradient import (
    GradientColorStop,
    GradientOpacityStop,
    GradientType,
    GradientValue,
)
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.services.text_layer_vector_renderer import TextLayerVectorRenderer


BASE_COLOR = QColor("#203040")
STROKE_COLOR = QColor("#36c28f")
GRADIENT_START = QColor("#e45534")
GRADIENT_MIDDLE = QColor("#35d26f")
GRADIENT_END = QColor("#3569e8")
GRADIENT_STOP_OPACITY = 60


def _curved_glyph_path() -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(270, 210, 120, 190))
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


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


def _gradient_value() -> GradientValue:
    return GradientValue(
        gradient_type=GradientType.LINEAR,
        angle=90.0,
        color_stops=[
            GradientColorStop(0.0, GRADIENT_START.name(), "start"),
            GradientColorStop(50.0, GRADIENT_MIDDLE.name(), "middle"),
            GradientColorStop(100.0, GRADIENT_END.name(), "end"),
        ],
        opacity_stops=[
            GradientOpacityStop(0.0, GRADIENT_STOP_OPACITY, "opacity-start"),
            GradientOpacityStop(100.0, GRADIENT_STOP_OPACITY, "opacity-end"),
        ],
    )


def _gradient_overlay(opacity: int) -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.GRADIENT_OVERLAY,
        enabled=True,
        settings={
            "opacity": opacity,
            "gradient": _gradient_value().to_dict(),
        },
    )


def _precomposed_color(overlay: QColor, overlay_opacity: int) -> QColor:
    amount = overlay_opacity / 100.0 * GRADIENT_STOP_OPACITY / 100.0
    inverse = 1.0 - amount
    return QColor.fromRgbF(
        BASE_COLOR.redF() * inverse + overlay.redF() * amount,
        BASE_COLOR.greenF() * inverse + overlay.greenF() * amount,
        BASE_COLOR.blueF() * inverse + overlay.blueF() * amount,
        BASE_COLOR.alphaF(),
    )


def _precomposed_gradient(path: QPainterPath, overlay_opacity: int) -> QLinearGradient:
    bounds = path.boundingRect()
    gradient = QLinearGradient(
        QPointF(bounds.left(), bounds.center().y()),
        QPointF(bounds.right(), bounds.center().y()),
    )
    gradient.setColorAt(0.0, _precomposed_color(GRADIENT_START, overlay_opacity))
    gradient.setColorAt(0.5, _precomposed_color(GRADIENT_MIDDLE, overlay_opacity))
    gradient.setColorAt(1.0, _precomposed_color(GRADIENT_END, overlay_opacity))
    return gradient


def _render_actual(
    renderer: TextLayerVectorRenderer,
    path: QPainterPath,
    *,
    stroke_size: int,
    overlay_opacity: int,
) -> QImage:
    image = QImage(720, 620, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    renderer.paint_path(
        painter,
        path,
        QRectF(image.rect()),
        BASE_COLOR,
        [_outside_stroke(stroke_size), _gradient_overlay(overlay_opacity)],
        TextAntiAliasMode.SMOOTH,
    )
    painter.end()
    return image


def _render_single_glyph_pass_reference(
    renderer: TextLayerVectorRenderer,
    path: QPainterPath,
    *,
    stroke_size: int,
    overlay_opacity: int,
) -> QImage:
    image = QImage(720, 620, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)

    # Reuse only the outside-stroke rendering so the regression remains
    # focused on the shared stroke/glyph boundary. The glyph itself is drawn
    # independently exactly once with an already-composited gradient.
    renderer.paint_path(
        painter,
        path,
        QRectF(image.rect()),
        QColor(Qt.GlobalColor.transparent),
        [_outside_stroke(stroke_size)],
        TextAntiAliasMode.SMOOTH,
        effects_only=True,
    )

    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    brush = QBrush(_precomposed_gradient(path, overlay_opacity))
    seam_width = 3.0 if stroke_size >= 30 else 2.0
    pen = QPen(brush, seam_width)
    pen.setCosmetic(True)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.strokePath(path, pen)
    painter.fillPath(path, brush)
    painter.end()
    return image


def _maximum_channel_delta(actual: QImage, expected: QImage, rect: QRectF) -> int:
    maximum = 0
    bounds = rect.toAlignedRect().intersected(actual.rect())
    for y in range(bounds.top(), bounds.bottom() + 1):
        for x in range(bounds.left(), bounds.right() + 1):
            rendered = actual.pixelColor(x, y)
            reference = expected.pixelColor(x, y)
            maximum = max(
                maximum,
                abs(rendered.red() - reference.red()),
                abs(rendered.green() - reference.green()),
                abs(rendered.blue() - reference.blue()),
                abs(rendered.alpha() - reference.alpha()),
            )
    return maximum


class TextGradientOverlayRenderingTests(unittest.TestCase):
    def test_gradient_overlay_and_outside_stroke_use_one_clean_glyph_edge(self) -> None:
        renderer = TextLayerVectorRenderer()
        path = _curved_glyph_path()
        edge_region = path.boundingRect().adjusted(-5, -5, 5, 5)

        # 53 px exercises the upper end of the formerly slow vector path;
        # 100 px exercises the optimized large-stroke path.
        for stroke_size in (5, 53, 100):
            for overlay_opacity in (35, 100):
                with self.subTest(
                    stroke_size=stroke_size,
                    overlay_opacity=overlay_opacity,
                ):
                    actual = _render_actual(
                        renderer,
                        path,
                        stroke_size=stroke_size,
                        overlay_opacity=overlay_opacity,
                    )
                    reference = _render_single_glyph_pass_reference(
                        renderer,
                        path,
                        stroke_size=stroke_size,
                        overlay_opacity=overlay_opacity,
                    )

                    # A second antialiased overlay pass changes pixels on both
                    # sides of the glyph edge and exceeds this tolerance.
                    self.assertLessEqual(
                        _maximum_channel_delta(actual, reference, edge_region),
                        2,
                    )

    def test_gradient_geometry_colors_and_opacity_match_precomposed_reference(self) -> None:
        renderer = TextLayerVectorRenderer()
        path = _curved_glyph_path()
        bounds = path.boundingRect()

        for overlay_opacity in (35, 100):
            with self.subTest(overlay_opacity=overlay_opacity):
                actual = _render_actual(
                    renderer,
                    path,
                    stroke_size=53,
                    overlay_opacity=overlay_opacity,
                )
                reference = _render_single_glyph_pass_reference(
                    renderer,
                    path,
                    stroke_size=53,
                    overlay_opacity=overlay_opacity,
                )

                # These probes sit well inside the glyph. Together they catch
                # reversed/rotated geometry, wrong stops, and ignored style or
                # gradient-stop opacity without depending on renderer internals.
                y = int(bounds.center().y())
                probes = (
                    int(bounds.left() + bounds.width() * 0.12),
                    int(bounds.center().x()),
                    int(bounds.right() - bounds.width() * 0.12),
                )
                for x in probes:
                    rendered = actual.pixelColor(x, y)
                    expected = reference.pixelColor(x, y)
                    self.assertLessEqual(abs(rendered.red() - expected.red()), 2)
                    self.assertLessEqual(abs(rendered.green() - expected.green()), 2)
                    self.assertLessEqual(abs(rendered.blue() - expected.blue()), 2)

                if overlay_opacity == 100:
                    left, middle, right = (actual.pixelColor(x, y) for x in probes)
                    self.assertGreater(left.red(), max(left.green(), left.blue()))
                    self.assertGreater(middle.green(), max(middle.red(), middle.blue()))
                    self.assertGreater(right.blue(), max(right.red(), right.green()))


if __name__ == "__main__":
    unittest.main()
