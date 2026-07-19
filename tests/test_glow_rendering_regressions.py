from __future__ import annotations

from time import perf_counter
import unittest

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from my_manga_tool.models.gradient import GradientColorStop, GradientOpacityStop, GradientValue
from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.services.document_edit_service import DocumentEditService
from my_manga_tool.services.document_renderer import DocumentRenderer, LayerRender
from my_manga_tool.services.glow_renderer import GlowRenderer
from my_manga_tool.services.text_layer_vector_renderer import TextLayerVectorRenderer


SOURCE_SIZE = 220
CENTER = 110
BASE_COLOR = QColor("#182838")
OUTER_COLOR = QColor("#ff593d")
INNER_COLOR = QColor("#55f28f")


def _linear_contour() -> dict[str, object]:
    return {
        "version": 1,
        "points": [
            {"x": 0.0, "y": 0.0},
            {"x": 1.0, "y": 1.0},
        ],
    }


def _ring_contour() -> dict[str, object]:
    return {
        "version": 1,
        "points": [
            {"x": 0.0, "y": 0.0},
            {"x": 0.25, "y": 1.0},
            {"x": 0.5, "y": 0.0},
            {"x": 0.75, "y": 1.0},
            {"x": 1.0, "y": 0.0},
        ],
    }


def _glow_style(
    kind: LayerStyleKind,
    *,
    style_id: str | None = None,
    **overrides: object,
) -> LayerStyle:
    settings = DocumentEditService()._default_layer_style_settings(kind)
    settings.update(
        {
            "opacity": 100,
            "blend_mode": "normal",
            "technique": "precise",
            "fill_type": "solid",
            "color": (
                OUTER_COLOR.name()
                if kind == LayerStyleKind.OUTER_GLOW
                else INNER_COLOR.name()
            ),
            "size": 18,
            "range": 100,
            "noise": 0,
            "jitter": 0,
            "contour": _linear_contour(),
            "anti_aliased": True,
            "style_scale_percent": 100,
        }
    )
    settings.update(overrides)
    return LayerStyle(
        kind,
        enabled=True,
        settings=settings,
        id=style_id or f"{kind.value}-test",
    )


def _ring_path() -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    path.addEllipse(QRectF(CENTER - 58, CENTER - 58, 116, 116))
    path.addEllipse(QRectF(CENTER - 28, CENTER - 28, 56, 56))
    return path


def _disk_path(radius: float = 30.0) -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(CENTER - radius, CENTER - radius, radius * 2, radius * 2))
    return path


def _component_path() -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(QRectF(40, 60, 50, 50))
    path.addEllipse(QRectF(117, 97, 76, 76))
    return path


def _path_image(path: QPainterPath, color: QColor = BASE_COLOR) -> QImage:
    image = QImage(
        SOURCE_SIZE,
        SOURCE_SIZE,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.fillPath(path, color)
    painter.end()
    return image


def _render_raster(path: QPainterPath, *styles: LayerStyle) -> LayerRender:
    layer = LayerModel.from_image("Glow geometry", _path_image(path))
    layer.styles.styles.extend(styles)
    render = DocumentRenderer().layer_render(layer)
    if not render.paint_passes:
        return render
    return LayerRender(
        render.flattened_image(),
        render.padding,
        render.source_width,
        render.source_height,
        render.paint_passes,
    )


def _render_text(path: QPainterPath, *styles: LayerStyle) -> QImage:
    image = QImage(
        SOURCE_SIZE,
        SOURCE_SIZE,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    TextLayerVectorRenderer().paint_path(
        painter,
        path,
        QRectF(image.rect()),
        BASE_COLOR,
        list(styles),
        TextAntiAliasMode.SMOOTH,
    )
    painter.end()
    return image


def _alpha(image: QImage, x: int, y: int) -> int:
    return image.pixelColor(x, y).alpha()


def _green(image: QImage, x: int, y: int) -> int:
    return image.pixelColor(x, y).green()


def _red(image: QImage, x: int, y: int) -> int:
    return image.pixelColor(x, y).red()


class GlowRenderingRegressionTests(unittest.TestCase):
    def test_vector_raster_scale_preserves_logical_glow_size(self) -> None:
        style = _glow_style(LayerStyleKind.OUTER_GLOW, size=16)
        renderer = GlowRenderer()
        source = _path_image(_disk_path(30))

        doubled = QImage(
            SOURCE_SIZE * 2,
            SOURCE_SIZE * 2,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        doubled.fill(Qt.GlobalColor.transparent)
        painter = QPainter(doubled)
        painter.scale(2.0, 2.0)
        painter.drawImage(0, 0, source)
        painter.end()

        native = renderer.render(source, style, output_scale=1.0)
        high_dpi = renderer.render(doubled, style, output_scale=2.0)
        for logical_distance in (2, 7, 13, 18):
            with self.subTest(distance=logical_distance):
                native_alpha = _alpha(
                    native,
                    CENTER + 30 + logical_distance,
                    CENTER,
                )
                high_dpi_alpha = _alpha(
                    high_dpi,
                    (CENTER + 30 + logical_distance) * 2,
                    CENTER * 2,
                )
                self.assertLessEqual(abs(native_alpha - high_dpi_alpha), 12)

    def test_inner_precise_sees_transparency_beyond_opaque_buffer_edges(self) -> None:
        source = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
        source.fill(QColor("#ffffff"))
        for technique in ("precise", "softer"):
            with self.subTest(technique=technique):
                style = _glow_style(
                    LayerStyleKind.INNER_GLOW,
                    size=12,
                    source="edge",
                    technique=technique,
                )
                image = GlowRenderer().render(source, style)

                self.assertGreater(_alpha(image, 0, 24), 180)
                self.assertLess(_alpha(image, 24, 24), 10)

    def test_contour_above_zero_cannot_fill_buffer_or_escape_inner_alpha(self) -> None:
        raised_contour = {
            "version": 1,
            "points": [
                {"x": 0.0, "y": 1.0},
                {"x": 1.0, "y": 1.0},
            ],
        }
        outer = _render_raster(
            _disk_path(30),
            _glow_style(
                LayerStyleKind.OUTER_GLOW,
                size=18,
                contour=raised_contour,
            ),
        )
        self.assertEqual(0, _alpha(outer.image, 0, 0))

        inner = _render_raster(
            _disk_path(30),
            _glow_style(
                LayerStyleKind.INNER_GLOW,
                size=18,
                contour=raised_contour,
            ),
        )
        self.assertEqual(0, _alpha(inner.image, 20, 20))

    def test_raster_outer_glow_keeps_a_backdrop_blend_pass(self) -> None:
        screen = _glow_style(
            LayerStyleKind.OUTER_GLOW,
            size=18,
            blend_mode="screen",
        )
        render = _render_raster(_disk_path(30), screen)

        self.assertEqual(1, len(render.paint_passes))
        self.assertEqual(
            QPainter.CompositionMode.CompositionMode_Screen,
            render.paint_passes[0].composition_mode,
        )

        def composite(blend_mode: str) -> QImage:
            layer = LayerModel.from_image("Backdrop blend", _path_image(_disk_path(30)))
            layer.styles.styles.append(
                _glow_style(
                    LayerStyleKind.OUTER_GLOW,
                    size=18,
                    blend_mode=blend_mode,
                )
            )
            document = DocumentModel(None, SOURCE_SIZE, SOURCE_SIZE, "PNG", [layer])
            return DocumentRenderer().render_composite(document)

        screen_pixel = composite("screen").pixelColor(CENTER + 35, CENTER)
        normal_pixel = composite("normal").pixelColor(CENTER + 35, CENTER)
        self.assertGreaterEqual(screen_pixel.green(), 250)
        self.assertLess(normal_pixel.green(), 220)

    def test_precise_glow_handles_wide_and_tall_masks(self) -> None:
        style = _glow_style(LayerStyleKind.OUTER_GLOW, size=14)
        renderer = GlowRenderer()
        for width, height in ((160, 80), (80, 160)):
            with self.subTest(size=(width, height)):
                source = QImage(
                    width,
                    height,
                    QImage.Format.Format_ARGB32_Premultiplied,
                )
                source.fill(Qt.GlobalColor.transparent)
                painter = QPainter(source)
                painter.fillRect(
                    QRectF(width * 0.35, height * 0.35, width * 0.3, height * 0.3),
                    QColor("#ffffff"),
                )
                painter.end()
                image = renderer.render(source, style)
                self.assertFalse(image.isNull())
                self.assertGreater(_alpha(image, width // 2, height // 2), 0)

    def test_vector_outer_glow_keeps_off_canvas_source_context(self) -> None:
        image = QImage(40, 30, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setClipRect(QRectF(image.rect()))
        path = QPainterPath()
        path.addRect(QRectF(-10, 8, 5, 14))
        TextLayerVectorRenderer().paint_path(
            painter,
            path,
            QRectF(-10, 0, 50, 30),
            BASE_COLOR,
            [_glow_style(LayerStyleKind.OUTER_GLOW, size=12)],
            TextAntiAliasMode.SMOOTH,
        )
        painter.end()

        self.assertGreater(_alpha(image, 1, 15), 35)

    def test_outer_glow_respects_holes_padding_and_is_behind_content(self) -> None:
        style = _glow_style(
            LayerStyleKind.OUTER_GLOW,
            size=18,
            style_scale_percent=150,
        )
        render = _render_raster(_ring_path(), style)
        image = render.image
        offset = render.padding

        self.assertGreaterEqual(offset, 27)
        self.assertEqual(SOURCE_SIZE + offset * 2, image.width())
        self.assertEqual(SOURCE_SIZE + offset * 2, image.height())

        # Both the exterior and the transparent hole are outside boundaries
        # of the same alpha topology and therefore receive Outer Glow.
        self.assertGreater(_alpha(image, offset + 47, offset + CENTER), 40)
        self.assertGreater(_alpha(image, offset + 87, offset + CENTER), 40)
        self.assertLessEqual(_alpha(image, offset + CENTER, offset + CENTER), 3)

        # The effect is composited before the opaque content, never painted
        # as a colored haze on top of it.
        opaque_ring = image.pixelColor(offset + 60, offset + CENTER)
        self.assertLessEqual(abs(opaque_ring.red() - BASE_COLOR.red()), 2)
        self.assertLessEqual(abs(opaque_ring.green() - BASE_COLOR.green()), 2)
        self.assertLessEqual(abs(opaque_ring.blue() - BASE_COLOR.blue()), 2)

        # Padding must include the tail instead of clipping it into a visible
        # rectangle at any output edge.
        for point in (
            (0, image.height() // 2),
            (image.width() - 1, image.height() // 2),
            (image.width() // 2, 0),
            (image.width() // 2, image.height() - 1),
        ):
            self.assertEqual(0, _alpha(image, *point))

    def test_inner_edge_is_clipped_and_lights_outer_and_hole_boundaries(self) -> None:
        render = _render_raster(
            _ring_path(),
            _glow_style(LayerStyleKind.INNER_GLOW, size=10, source="edge"),
        )
        image = render.image
        offset = render.padding

        self.assertEqual(0, _alpha(image, offset + 47, offset + CENTER))
        self.assertEqual(0, _alpha(image, offset + 87, offset + CENTER))
        self.assertEqual(0, _alpha(image, offset + CENTER, offset + CENTER))

        near_outer = _green(image, offset + 56, offset + CENTER)
        middle = _green(image, offset + 67, offset + CENTER)
        near_hole = _green(image, offset + 78, offset + CENTER)
        self.assertGreater(near_outer, middle + 45)
        self.assertGreater(near_hole, middle + 45)

    def test_inner_center_uses_each_component_and_ring_medial_axis(self) -> None:
        center_style = _glow_style(
            LayerStyleKind.INNER_GLOW,
            size=13,
            source="center",
        )
        components = _render_raster(_component_path(), center_style)
        image = components.image
        offset = components.padding

        for center, edge in (
            ((65, 85), (43, 85)),
            ((155, 135), (120, 135)),
        ):
            with self.subTest(component=center):
                self.assertGreater(
                    _green(image, offset + center[0], offset + center[1]),
                    _green(image, offset + edge[0], offset + edge[1]) + 45,
                )

        ring = _render_raster(
            _ring_path(),
            _glow_style(LayerStyleKind.INNER_GLOW, size=10, source="center"),
        )
        ring_image = ring.image
        ring_offset = ring.padding
        medial_axis = _green(ring_image, ring_offset + 67, ring_offset + CENTER)
        outer_edge = _green(ring_image, ring_offset + 54, ring_offset + CENTER)
        hole_edge = _green(ring_image, ring_offset + 80, ring_offset + CENTER)
        self.assertGreater(medial_axis, outer_edge + 40)
        self.assertGreater(medial_axis, hole_edge + 40)
        self.assertEqual(0, _alpha(ring_image, ring_offset + CENTER, ring_offset + CENTER))

    def test_spread_choke_and_range_change_density_not_geometry(self) -> None:
        disk = _disk_path(30)
        outer_soft = _render_raster(
            disk,
            _glow_style(LayerStyleKind.OUTER_GLOW, size=40, spread=0, range=100),
        )
        outer_dense = _render_raster(
            disk,
            _glow_style(LayerStyleKind.OUTER_GLOW, size=40, spread=75, range=100),
        )
        soft_probe = _alpha(
            outer_soft.image,
            outer_soft.padding + CENTER + 30 + 15,
            outer_soft.padding + CENTER,
        )
        dense_probe = _alpha(
            outer_dense.image,
            outer_dense.padding + CENTER + 30 + 15,
            outer_dense.padding + CENTER,
        )
        self.assertGreater(dense_probe, soft_probe + 30)

        range_100 = _render_raster(
            disk,
            _glow_style(LayerStyleKind.OUTER_GLOW, size=40, spread=0, range=100),
        )
        range_50 = _render_raster(
            disk,
            _glow_style(LayerStyleKind.OUTER_GLOW, size=40, spread=0, range=50),
        )
        range_distance = 30
        alpha_100 = _alpha(
            range_100.image,
            range_100.padding + CENTER + 30 + range_distance,
            range_100.padding + CENTER,
        )
        alpha_50 = _alpha(
            range_50.image,
            range_50.padding + CENTER + 30 + range_distance,
            range_50.padding + CENTER,
        )
        self.assertGreater(alpha_50, alpha_100 + 25)

        inner_soft = _render_raster(
            disk,
            _glow_style(LayerStyleKind.INNER_GLOW, size=24, choke=0, source="edge"),
        )
        inner_dense = _render_raster(
            disk,
            _glow_style(LayerStyleKind.INNER_GLOW, size=24, choke=75, source="edge"),
        )
        inside_distance = 12
        soft_red = _red(
            inner_soft.image,
            inner_soft.padding + CENTER + 30 - inside_distance,
            inner_soft.padding + CENTER,
        )
        dense_red = _red(
            inner_dense.image,
            inner_dense.padding + CENTER + 30 - inside_distance,
            inner_dense.padding + CENTER,
        )
        self.assertGreater(dense_red, soft_red + 25)

        for render in (outer_soft, outer_dense, range_100, range_50):
            self.assertLessEqual(
                _alpha(
                    render.image,
                    render.padding + CENTER + 30 + 43,
                    render.padding + CENTER,
                ),
                3,
            )

    def test_nonmonotonic_contour_produces_multiple_stable_rings(self) -> None:
        render = _render_raster(
            _disk_path(30),
            _glow_style(
                LayerStyleKind.OUTER_GLOW,
                size=40,
                spread=0,
                range=100,
                contour=_ring_contour(),
            ),
        )
        image = render.image
        origin = render.padding + CENTER + 30
        y = render.padding + CENTER
        probes = {distance: _alpha(image, origin + distance, y) for distance in (2, 10, 20, 30, 38)}

        self.assertGreater(probes[10], probes[2] + 70, probes)
        self.assertGreater(probes[10], probes[20] + 110, probes)
        self.assertGreater(probes[30], probes[20] + 110, probes)
        self.assertGreater(probes[30], probes[38] + 70, probes)

    def test_noise_and_gradient_jitter_are_deterministic_between_repaints(self) -> None:
        gradient = GradientValue(
            color_stops=[
                GradientColorStop(0.0, "#ff3b30", "red"),
                GradientColorStop(100.0, "#3478f6", "blue"),
            ],
            opacity_stops=[
                GradientOpacityStop(0.0, 100.0, "opacity-start"),
                GradientOpacityStop(100.0, 100.0, "opacity-end"),
            ],
        )
        noisy_style = _glow_style(
            LayerStyleKind.OUTER_GLOW,
            style_id="stable-noise-and-jitter",
            size=36,
            fill_type="gradient",
            gradient=gradient.to_dict(),
            noise=32,
            jitter=28,
        )
        source = _path_image(_disk_path(30))
        layer = LayerModel.from_image("Deterministic glow", source)
        layer.styles.styles.append(noisy_style)
        renderer = DocumentRenderer()

        first = renderer.layer_render(layer).flattened_image()
        second = renderer.layer_render(layer).flattened_image()
        self.assertEqual(first, second)

        plain = _render_raster(
            _disk_path(30),
            _glow_style(
                LayerStyleKind.OUTER_GLOW,
                style_id="stable-noise-and-jitter",
                size=36,
                fill_type="gradient",
                gradient=gradient.to_dict(),
                noise=0,
                jitter=0,
            ),
        ).image
        self.assertNotEqual(first, plain)

        visible_colors: list[QColor] = []
        padding = (first.width() - SOURCE_SIZE) // 2
        y = padding + CENTER
        for distance in range(2, 35):
            color = first.pixelColor(padding + CENTER + 30 + distance, y)
            if color.alpha() >= 35:
                visible_colors.append(color)
        self.assertTrue(any(color.red() > color.blue() + 25 for color in visible_colors))
        self.assertTrue(any(color.blue() > color.red() + 25 for color in visible_colors))

    def test_semitransparent_source_alpha_is_not_binarized(self) -> None:
        image = QImage(SOURCE_SIZE, SOURCE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.fillRect(QRectF(25, 55, 55, 70), QColor(24, 40, 56, 255))
        painter.fillRect(QRectF(140, 55, 55, 70), QColor(24, 40, 56, 92))
        painter.end()

        for technique, spread in (("softer", 0), ("softer", 50), ("precise", 50)):
            with self.subTest(technique=technique, spread=spread):
                layer = LayerModel.from_image("Coverage-aware glow", image)
                layer.styles.styles.append(
                    _glow_style(
                        LayerStyleKind.OUTER_GLOW,
                        size=18,
                        technique=technique,
                        spread=spread,
                    )
                )
                raw_render = DocumentRenderer().layer_render(layer)
                render = LayerRender(
                    raw_render.flattened_image(),
                    raw_render.padding,
                    raw_render.source_width,
                    raw_render.source_height,
                    raw_render.paint_passes,
                )
                y = render.padding + 90
                opaque_alpha = _alpha(render.image, render.padding + 21, y)
                translucent_alpha = _alpha(render.image, render.padding + 136, y)
                self.assertGreater(opaque_alpha, translucent_alpha + 20)
                self.assertGreater(translucent_alpha, 3)

    def test_text_vector_path_preserves_the_same_glow_topology(self) -> None:
        outer = _glow_style(LayerStyleKind.OUTER_GLOW, size=18)
        inner = _glow_style(LayerStyleKind.INNER_GLOW, size=10, source="edge")
        raster_outer = _render_raster(_ring_path(), outer)
        text_outer = _render_text(_ring_path(), outer)
        text_inner = _render_text(_ring_path(), inner)

        # Raster and vector routes both see the hole as an exterior region.
        self.assertGreater(
            _alpha(
                raster_outer.image,
                raster_outer.padding + 87,
                raster_outer.padding + CENTER,
            ),
            40,
        )
        self.assertGreater(_alpha(text_outer, 87, CENTER), 40)
        self.assertLessEqual(_alpha(text_outer, CENTER, CENTER), 3)

        # The vector Inner Glow is clipped and follows both sides of the ring.
        self.assertEqual(0, _alpha(text_inner, 47, CENTER))
        self.assertEqual(0, _alpha(text_inner, 87, CENTER))
        self.assertGreater(_green(text_inner, 56, CENTER), _green(text_inner, 67, CENTER) + 40)
        self.assertGreater(_green(text_inner, 78, CENTER), _green(text_inner, 67, CENTER) + 40)

    def test_complex_two_glow_render_stays_interactive(self) -> None:
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for row in range(4):
            for column in range(7):
                x = 12 + column * 29
                y = 18 + row * 45
                path.addRoundedRect(QRectF(x, y, 21, 32), 6, 6)
                path.addEllipse(QRectF(x + 6, y + 9, 9, 13))

        outer = _glow_style(
            LayerStyleKind.OUTER_GLOW,
            size=28,
            spread=22,
            technique="softer",
            noise=8,
        )
        inner = _glow_style(
            LayerStyleKind.INNER_GLOW,
            size=18,
            choke=15,
            source="edge",
            technique="precise",
        )

        # Warm Qt image conversion and painter allocation outside the timing.
        _render_raster(_disk_path(8), outer)
        started_at = perf_counter()
        render = _render_raster(path, inner, outer)
        elapsed = perf_counter() - started_at

        self.assertFalse(render.image.isNull())
        self.assertLess(elapsed, 5.0, f"two-glow render stalled for {elapsed:.3f}s")


if __name__ == "__main__":
    unittest.main()
