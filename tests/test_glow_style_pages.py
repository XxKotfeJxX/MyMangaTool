from __future__ import annotations

import unittest

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.gradient import GradientType, GradientValue
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.services.document_edit_service import DocumentEditService
from my_manga_tool.views.glow_style_page import GlowPreview
from my_manga_tool.views.layer_properties_dialog import GlowStylePage, LayerPropertiesDialog


_APP = QApplication.instance() or QApplication([])


COMMON_GLOW_DEFAULTS: dict[str, object] = {
    "opacity": 75,
    "blend_mode": "screen",
    "technique": "softer",
    "fill_type": "solid",
    "color": "#36c28f",
    "size": 12,
    "range": 50,
    "noise": 0,
    "jitter": 0,
    "anti_aliased": True,
    "style_scale_percent": 100,
}


def _default_settings(kind: LayerStyleKind) -> dict[str, object]:
    return DocumentEditService()._default_layer_style_settings(kind)


def _glow_style(kind: LayerStyleKind, style_id: str) -> LayerStyle:
    return LayerStyle(
        kind,
        enabled=True,
        settings=_default_settings(kind),
        id=style_id,
    )


def _assert_linear_contour(test: unittest.TestCase, contour: object) -> None:
    test.assertIsInstance(contour, dict)
    assert isinstance(contour, dict)
    test.assertEqual(1, contour.get("version"))
    points = contour.get("points")
    test.assertIsInstance(points, list)
    assert isinstance(points, list)
    test.assertGreaterEqual(len(points), 2)
    test.assertEqual({"x": 0.0, "y": 0.0}, points[0])
    test.assertEqual({"x": 1.0, "y": 1.0}, points[-1])


class GlowStylePageTests(unittest.TestCase):
    def test_large_outer_preview_is_downscaled_instead_of_clipped_or_oversized(self) -> None:
        preview = GlowPreview(LayerStyleKind.OUTER_GLOW)
        settings = _default_settings(LayerStyleKind.OUTER_GLOW)
        settings["size"] = 500
        preview.set_settings(settings)

        image, output_scale = preview._source_alpha()
        self.assertLess(output_scale, 1.0)
        self.assertLessEqual(image.width(), 320)
        self.assertLessEqual(image.height(), 180)

    def test_default_schema_is_complete_and_kind_specific(self) -> None:
        outer = _default_settings(LayerStyleKind.OUTER_GLOW)
        inner = _default_settings(LayerStyleKind.INNER_GLOW)

        for kind, settings in (
            (LayerStyleKind.OUTER_GLOW, outer),
            (LayerStyleKind.INNER_GLOW, inner),
        ):
            with self.subTest(kind=kind.value):
                for key, expected in COMMON_GLOW_DEFAULTS.items():
                    self.assertIn(key, settings)
                    self.assertEqual(expected, settings[key])
                self.assertIsInstance(settings.get("gradient"), dict)
                gradient = GradientValue.from_dict(settings["gradient"])
                self.assertEqual(GradientType.LINEAR, gradient.gradient_type)
                self.assertEqual(90.0, gradient.angle)
                self.assertEqual(
                    [(0.0, "#36c28f"), (100.0, "#6aa7ff")],
                    [(stop.position, stop.color) for stop in gradient.color_stops],
                )
                self.assertEqual(
                    [(0.0, 100.0), (100.0, 100.0)],
                    [(stop.position, stop.opacity) for stop in gradient.opacity_stops],
                )
                _assert_linear_contour(self, settings.get("contour"))

        self.assertEqual(0, outer["spread"])
        self.assertNotIn("choke", outer)
        self.assertNotIn("source", outer)
        self.assertEqual(0, inner["choke"])
        self.assertEqual("edge", inner["source"])
        self.assertNotIn("spread", inner)

    def test_dialog_builds_and_syncs_both_glow_tabs(self) -> None:
        image = QImage(24, 24, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor("#27313a"))
        layer = LayerModel.from_image("Glow layer", image)
        outer = _glow_style(LayerStyleKind.OUTER_GLOW, "outer-glow-1")
        inner = _glow_style(LayerStyleKind.INNER_GLOW, "inner-glow-1")
        layer.styles.styles.extend((inner, outer))

        dialog = LayerPropertiesDialog()
        for style in (inner, outer):
            with self.subTest(kind=style.kind.value):
                dialog.set_layer(layer, style.id)
                page = dialog._stack.currentWidget()
                self.assertIsInstance(page, GlowStylePage)
                assert isinstance(page, GlowStylePage)
                self.assertEqual(style.kind, page._style_kind)
                self.assertEqual("screen", page._blend_mode.currentData())
                self.assertEqual("softer", page._technique.currentData())
                self.assertEqual("solid", page._fill_type.currentData())
                self.assertEqual(75, page._opacity_slider.value())
                self.assertEqual(50, page._range_slider.value())
                if style.kind == LayerStyleKind.OUTER_GLOW:
                    self.assertEqual(0, page._spread_slider.value())
                else:
                    self.assertEqual(0, page._choke_slider.value())
                    self.assertEqual("edge", page._source.currentData())

                style.settings["opacity"] = 41
                style.settings["size"] = 27
                dialog.sync_layer(layer)
                self.assertEqual(41, page._opacity_slider.value())
                self.assertEqual(27, page._settings["size"])

        dialog.close()

    def test_outer_and_inner_controls_emit_complete_live_renderer_schema(self) -> None:
        for kind in (LayerStyleKind.OUTER_GLOW, LayerStyleKind.INNER_GLOW):
            with self.subTest(kind=kind.value):
                page = GlowStylePage(_glow_style(kind, f"{kind.value}-live"), 1)
                emitted: list[dict[str, object]] = []
                page.settings_changed.connect(lambda value: emitted.append(dict(value)))

                page._opacity_slider.setValue(61)
                page._blend_mode.setCurrentIndex(page._blend_mode.findData("normal"))
                page._technique.setCurrentIndex(page._technique.findData("precise"))
                page._size_slider.setValue(page._size_to_slider(36))
                page._range_slider.setValue(78)
                page._noise_slider.setValue(13)
                if kind == LayerStyleKind.OUTER_GLOW:
                    page._spread_slider.setValue(64)
                else:
                    page._source.setCurrentIndex(page._source.findData("center"))
                    page._choke_slider.setValue(57)

                page._emit_timer.stop()
                page._emit_settings_now()
                self.assertTrue(emitted)
                settings = emitted[-1]
                self.assertEqual(61, settings["opacity"])
                self.assertEqual("normal", settings["blend_mode"])
                self.assertEqual("precise", settings["technique"])
                self.assertEqual(36, settings["size"])
                self.assertEqual(78, settings["range"])
                self.assertEqual(13, settings["noise"])
                self.assertEqual(100, settings["style_scale_percent"])
                self.assertTrue(settings["anti_aliased"])
                _assert_linear_contour(self, settings["contour"])
                if kind == LayerStyleKind.OUTER_GLOW:
                    self.assertEqual(64, settings["spread"])
                    self.assertNotIn("choke", settings)
                else:
                    self.assertEqual(57, settings["choke"])
                    self.assertEqual("center", settings["source"])
                    self.assertNotIn("spread", settings)

                page.close()

    def test_color_and_gradient_pickers_switch_fill_without_losing_settings(self) -> None:
        page = GlowStylePage(_glow_style(LayerStyleKind.OUTER_GLOW, "outer-picker"), 1)
        page.show()
        _APP.processEvents()
        emitted: list[dict[str, object]] = []
        page.settings_changed.connect(lambda value: emitted.append(dict(value)))

        page._set_solid_color(QColor("#e85d45"), immediate=True)
        self.assertEqual("solid", emitted[-1]["fill_type"])
        self.assertEqual("#e85d45", emitted[-1]["color"])
        self.assertTrue(page._color_button.isVisibleTo(page))
        self.assertFalse(page._gradient_button.isVisibleTo(page))
        self.assertFalse(page._jitter_slider.isVisibleTo(page))

        gradient = GradientValue.default()
        gradient.gradient_type = GradientType.RADIAL
        gradient.angle = 37.0
        gradient.reverse = True
        page._set_gradient(gradient, immediate=True)

        self.assertEqual("gradient", emitted[-1]["fill_type"])
        self.assertEqual("radial", emitted[-1]["gradient"]["type"])
        self.assertEqual(37.0, emitted[-1]["gradient"]["angle"])
        self.assertTrue(emitted[-1]["gradient"]["reverse"])
        self.assertFalse(page._color_button.isVisibleTo(page))
        self.assertTrue(page._gradient_button.isVisibleTo(page))
        self.assertTrue(page._jitter_slider.isVisibleTo(page))

        # Switching the picker must retain the unrelated renderer controls.
        self.assertEqual(75, emitted[-1]["opacity"])
        self.assertEqual(12, emitted[-1]["size"])
        self.assertEqual(0, emitted[-1]["spread"])
        page.close()

    def test_legacy_settings_normalize_and_nonmonotonic_contour_round_trips(self) -> None:
        legacy = LayerStyle(
            LayerStyleKind.INNER_GLOW,
            enabled=True,
            settings={
                "opacity": 52,
                "blend_mode": "screen",
                "color": "#8d68dc",
                "size": 19,
                # Accepted on load, but all newly emitted data is canonical.
                "anti_alias": False,
            },
            id="legacy-inner-glow",
        )
        page = GlowStylePage(legacy, 1)
        self.assertEqual(52, page._settings["opacity"])
        self.assertEqual("#8d68dc", page._settings["color"])
        self.assertEqual(19, page._settings["size"])
        self.assertFalse(page._settings["anti_aliased"])
        self.assertEqual("edge", page._settings["source"])
        self.assertEqual(0, page._settings["choke"])
        self.assertEqual(50, page._settings["range"])

        contour = {
            "version": 1,
            "points": [
                {"x": 0.0, "y": 0.0},
                {"x": 0.25, "y": 1.0},
                {"x": 0.5, "y": 0.1},
                {"x": 0.75, "y": 0.9},
                {"x": 1.0, "y": 0.0},
            ],
        }
        page._settings["contour"] = contour
        emitted: list[dict[str, object]] = []
        page.settings_changed.connect(lambda value: emitted.append(dict(value)))
        page._emit_settings_now()

        self.assertEqual(contour, emitted[-1]["contour"])
        self.assertNotIn("anti_alias", emitted[-1])
        self.assertFalse(emitted[-1]["anti_aliased"])
        self.assertNotIn("spread", emitted[-1])
        page.close()


if __name__ == "__main__":
    unittest.main()
