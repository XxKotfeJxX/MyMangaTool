from __future__ import annotations

import unittest

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from my_manga_tool.controllers.application_controller import ApplicationController
from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.text import TextStyle
from my_manga_tool.services.text_engine import TextEngine
from my_manga_tool.views.main_window import MainWindow


_APP = QApplication.instance() or QApplication([])


def _pixel_layer() -> LayerModel:
    image = QImage(40, 40, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#4d70b8"))
    return LayerModel.from_image("Pixel", image, left=210, top=30)


class _VisibilityFlow:
    def __init__(self) -> None:
        self.text_layer = TextEngine().create_text_layer(
            "Editable",
            QRectF(20, 20, 160, 70),
            TextStyle(font_family="Arial", font_size=28, color=QColor("#27384b")),
        )
        self.pixel_layer = _pixel_layer()
        self.document = DocumentModel(
            path=None,
            canvas_width=300,
            canvas_height=150,
            format_name="PNG",
            layers=[self.text_layer, self.pixel_layer],
            selected_layer_id=self.pixel_layer.id,
        )
        self.controller = ApplicationController()
        self.window = MainWindow(self.controller)

        # There is no public constructor for an unsaved DocumentModel.  Feed
        # it through the same signals used after a successful file load, then
        # exercise the normal workspace/controller/canvas connections.
        self.controller._documents._document = self.document
        self.controller.document_loaded.emit(self.document)
        self.controller.select_layer(self.pixel_layer.id)
        self.controller.select_tool("text_horizontal")
        self.window.show()
        _APP.processEvents()

    @property
    def canvas(self):
        return self.window._canvas

    @property
    def workspace(self):
        return self.window._workspace

    def click_layer(self, layer: LayerModel) -> None:
        row = self.workspace._layer_rows[layer.id]
        QTest.mouseClick(row, Qt.MouseButton.LeftButton)
        _APP.processEvents()

    def click_visibility(self, layer: LayerModel) -> None:
        button = self.workspace._layer_rows[layer.id]._visibility_button
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        _APP.processEvents()

    def has_visible_text_representation(self) -> bool:
        source_visible = self.canvas._layer_items[self.text_layer.id].isVisible()
        session = self.canvas._text_edit_session
        editor = self.canvas._text_editor_item
        editor_visible = bool(
            session is not None
            and session.layer_id == self.text_layer.id
            and editor is not None
            and editor.isVisible()
        )
        return source_visible or editor_visible

    def close(self) -> None:
        self.window.close()
        self.window.deleteLater()
        _APP.processEvents()


class TextLayerVisibilityFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.flow = _VisibilityFlow()

    def tearDown(self) -> None:
        self.flow.close()

    def test_switching_away_from_active_edit_restores_visible_text_source(self) -> None:
        self.flow.click_layer(self.flow.text_layer)
        self.assertIsNotNone(self.flow.canvas._text_editor_item)
        self.assertTrue(self.flow.has_visible_text_representation())
        self.assertFalse(self.flow.canvas._layer_items[self.flow.text_layer.id].isVisible())

        self.flow.click_layer(self.flow.pixel_layer)

        self.assertIsNone(self.flow.canvas._text_editor_item)
        self.assertTrue(self.flow.text_layer.visible)
        self.assertTrue(self.flow.canvas._layer_items[self.flow.text_layer.id].isVisible())
        self.assertTrue(self.flow.has_visible_text_representation())

    def test_visibility_toggle_controls_active_text_editor_after_layer_switches(self) -> None:
        # Enter, leave, and re-enter text editing through the layer list.  This
        # is the click sequence that used to leave the source graphics item
        # hidden while the editor overlay ignored the eye state.
        self.flow.click_layer(self.flow.text_layer)
        self.flow.click_layer(self.flow.pixel_layer)
        self.flow.click_layer(self.flow.text_layer)
        self.assertTrue(self.flow.has_visible_text_representation())

        self.flow.click_visibility(self.flow.text_layer)

        self.assertFalse(self.flow.text_layer.visible)
        self.assertFalse(self.flow.has_visible_text_representation())

        self.flow.click_visibility(self.flow.text_layer)

        self.assertTrue(self.flow.text_layer.visible)
        self.assertTrue(self.flow.has_visible_text_representation())


if __name__ == "__main__":
    unittest.main()
