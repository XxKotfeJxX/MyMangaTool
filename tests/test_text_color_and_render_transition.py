from __future__ import annotations

import unittest
from unittest.mock import patch

from PySide6.QtCore import QRectF, QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from my_manga_tool.controllers.application_controller import ApplicationController
from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAlignment, TextAntiAliasMode, TextStyle
from my_manga_tool.services.text_engine import TextEngine
from my_manga_tool.views.main_window import MainWindow


_APP = QApplication.instance() or QApplication([])


def _pixel_layer() -> LayerModel:
    image = QImage(32, 32, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#456a91"))
    return LayerModel.from_image("Pixel", image, left=310, top=40)


class _TextWindowFlow:
    def __init__(self, *, styled: bool = False) -> None:
        style = TextStyle(
            font_family="Arial",
            font_size=30,
            color=QColor("#1a2735"),
            leading=42 if styled else None,
            anti_alias=(TextAntiAliasMode.STRONG if styled else TextAntiAliasMode.SMOOTH),
        )
        self.text_layer = TextEngine().create_text_layer(
            "Styled text wraps across two lines",
            QRectF(24.25, 28.75, 240, 105),
            style,
        )
        self.text_layer.text.geometry.alignment = TextAlignment.CENTER
        if styled:
            self.text_layer.styles.styles = [
                LayerStyle(
                    LayerStyleKind.STROKE,
                    enabled=True,
                    settings={
                        "opacity": 100,
                        "fill_type": "solid",
                        "position": "outside",
                        "color": "#17344e",
                        "size": 8,
                    },
                ),
                LayerStyle(
                    LayerStyleKind.COLOR_OVERLAY,
                    enabled=True,
                    settings={"opacity": 100, "color": "#42c59a", "blend_mode": "normal"},
                ),
            ]

        self.pixel_layer = _pixel_layer()
        self.document = DocumentModel(
            path=None,
            canvas_width=430,
            canvas_height=190,
            format_name="PNG",
            layers=[self.text_layer, self.pixel_layer],
            selected_layer_id=self.pixel_layer.id,
        )
        self.controller = ApplicationController()
        self.window = MainWindow(self.controller)
        self.controller._documents._document = self.document
        self.controller.document_loaded.emit(self.document)
        self.controller.select_layer(self.pixel_layer.id)
        self.controller.select_tool("text_horizontal")
        self.controller.select_layer(self.text_layer.id)
        self.window.show()
        _APP.processEvents()

    def close(self) -> None:
        self.window.close()
        self.window.deleteLater()
        _APP.processEvents()


class TextColorAndRenderTransitionTests(unittest.TestCase):
    def test_text_color_button_updates_visible_color_overlay_and_base_fill(self) -> None:
        flow = _TextWindowFlow(styled=True)
        try:
            chosen = QColor("#df4f86")
            with patch(
                "my_manga_tool.views.main_window.QColorDialog.getColor",
                return_value=chosen,
            ):
                flow.window._open_text_color_dialog()
            _APP.processEvents()

            overlay = flow.text_layer.styles.by_kind(LayerStyleKind.COLOR_OVERLAY)[0]
            self.assertEqual(chosen.name(), overlay.settings["color"])
            self.assertEqual(chosen.name(), flow.window._canvas._text_style.color.name())

            flow.window._canvas.commit_text_edit()
            _APP.processEvents()
            self.assertEqual(chosen.name(), flow.text_layer.text.style.color.name())
        finally:
            flow.close()

    def test_switching_layers_keeps_text_path_transform_and_styles_identical(self) -> None:
        flow = _TextWindowFlow(styled=True)
        try:
            editor = flow.window._canvas._text_editor_item
            self.assertIsNotNone(editor)
            assert editor is not None
            self.assertIsNotNone(editor._external_text_path)
            active_path = editor._text_path()
            original_transform = (
                flow.text_layer.transform.center_x,
                flow.text_layer.transform.center_y,
                flow.text_layer.transform.width,
                flow.text_layer.transform.height,
                flow.text_layer.transform.rotation_degrees,
            )
            original_styles = editor._style_signature()

            flow.controller.select_layer(flow.pixel_layer.id)
            _APP.processEvents()

            transform = flow.text_layer.transform
            self.assertEqual(
                original_transform,
                (
                    transform.center_x,
                    transform.center_y,
                    transform.width,
                    transform.height,
                    transform.rotation_degrees,
                ),
            )
            final_path = TextEngine().render_path(
                flow.text_layer.text,
                QSize(round(abs(transform.width)), round(abs(transform.height))),
            )
            self.assertEqual(active_path, final_path)
            self.assertEqual(
                original_styles,
                tuple(
                    (
                        style.id,
                        style.kind.value,
                        style.enabled,
                        style.visible,
                        tuple(
                            sorted(
                                (str(key), repr(value))
                                for key, value in style.settings.items()
                            )
                        ),
                    )
                    for style in flow.text_layer.styles.styles
                ),
            )
        finally:
            flow.close()


if __name__ == "__main__":
    unittest.main()
