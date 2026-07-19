from __future__ import annotations

import unittest

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.gradient import GradientType, GradientValue
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.views.layer_properties_dialog import (
    GradientOverlayStylePage,
    LayerPropertiesDialog,
)


_APP = QApplication.instance() or QApplication([])


def _gradient_style() -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.GRADIENT_OVERLAY,
        enabled=True,
        settings={
            "opacity": 68,
            "gradient": GradientValue.default().to_dict(),
            "blend_mode": "normal",
        },
        id="gradient-overlay-1",
    )


class GradientOverlayStylePageTests(unittest.TestCase):
    def test_layer_properties_builds_gradient_overlay_page(self) -> None:
        style = _gradient_style()
        image = QImage(24, 24, QImage.Format.Format_ARGB32_Premultiplied)
        layer = LayerModel.from_image("Gradient layer", image)
        layer.styles.styles.append(style)

        dialog = LayerPropertiesDialog()
        dialog.set_layer(layer, style.id)

        page = dialog._stack.currentWidget()
        self.assertIsInstance(page, GradientOverlayStylePage)
        assert isinstance(page, GradientOverlayStylePage)
        self.assertEqual(68, page._opacity_slider.value())
        self.assertEqual("GradientOverlayButton", page._gradient_button.objectName())
        dialog.close()

    def test_live_gradient_and_opacity_changes_emit_renderer_schema(self) -> None:
        page = GradientOverlayStylePage(_gradient_style(), 1)
        emitted: list[dict[str, object]] = []
        page.settings_changed.connect(lambda settings: emitted.append(dict(settings)))

        gradient = GradientValue.default()
        gradient.gradient_type = GradientType.RADIAL
        gradient.angle = 37.0
        page._set_gradient(gradient, immediate=True)

        self.assertTrue(emitted)
        self.assertEqual("radial", emitted[-1]["gradient"]["type"])
        self.assertEqual(37.0, emitted[-1]["gradient"]["angle"])
        self.assertEqual(68, emitted[-1]["opacity"])

        page._opacity_slider.setValue(42)
        page._emit_timer.stop()
        page._emit_settings_now()
        self.assertEqual(42, emitted[-1]["opacity"])
        self.assertNotIn("color", emitted[-1])


if __name__ == "__main__":
    unittest.main()
