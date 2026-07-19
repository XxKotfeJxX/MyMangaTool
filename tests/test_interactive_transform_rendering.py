from __future__ import annotations

import unittest
from unittest.mock import Mock

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QGraphicsView

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel, LayerTransform
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.models.text import TextAntiAliasMode
from my_manga_tool.services.text_layer_vector_renderer import TextLayerVectorRenderer
from my_manga_tool.views.canvas_view import CanvasView
from my_manga_tool.views.text_editor_item import TextEditorItem


_APP = QApplication.instance() or QApplication([])


def _wide_stroke() -> LayerStyle:
    return LayerStyle(
        LayerStyleKind.STROKE,
        enabled=True,
        settings={
            "size": 72,
            "position": "outside",
            "fill_type": "solid",
            "color": "#36c28f",
            "opacity": 100,
        },
    )


def _paint_wide_style(renderer: TextLayerVectorRenderer, zoom: float) -> None:
    path = QPainterPath()
    path.addRoundedRect(QRectF(90, 60, 320, 100), 24, 24)
    image = QImage(640, 360, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.scale(zoom, zoom)
    renderer.paint_path(
        painter,
        path,
        QRectF(0, 0, 520, 220),
        QColor("#172027"),
        [_wide_stroke()],
        TextAntiAliasMode.SMOOTH,
        raster_clip_bounds=QRectF(-80, -80, 680, 380),
    )
    painter.end()


class InteractiveLayerTransformTests(unittest.TestCase):
    def setUp(self) -> None:
        image = QImage(180, 120, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor("#36c28f"))
        self.layer = LayerModel(
            "Heavy layer",
            image,
            LayerTransform(240, 180, 180, 120),
        )
        self.document = DocumentModel(
            path=None,
            canvas_width=640,
            canvas_height=480,
            format_name="PNG",
            layers=[self.layer],
            selected_layer_id=self.layer.id,
        )
        self.view = CanvasView()
        self.view.resize(720, 560)
        self.view.set_document(self.document)
        _APP.processEvents()

    def tearDown(self) -> None:
        self.view.close()
        self.view.deleteLater()
        _APP.processEvents()

    def test_geometry_preview_reuses_render_and_commits_only_once(self) -> None:
        item = self.view._layer_items[self.layer.id]
        original_render = item._render
        item._display_render = Mock(side_effect=AssertionError("content rerendered"))
        committed: list[LayerTransform] = []
        self.view.layer_transform_changed.connect(
            lambda _layer_id, transform: committed.append(transform.copy())
        )

        self.view._start_move_interaction(item, QPointF(100, 100))
        interaction = self.view._interaction
        self.assertIsNotNone(interaction)
        for step in range(1, 41):
            transform = interaction.start_transform.moved(step * 2.0, step * 1.5)
            self.view._preview_layer_transform(interaction, transform)

        self.assertIs(original_render, item._render)
        self.assertEqual([], committed)
        self.view._finish_interactive_transform(interaction, commit=True)

        self.assertEqual(1, len(committed))
        self.assertAlmostEqual(320.0, committed[0].center_x)
        self.assertAlmostEqual(240.0, committed[0].center_y)

    def test_canvas_updates_only_dirty_regions(self) -> None:
        self.assertEqual(
            QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate,
            self.view.viewportUpdateMode(),
        )

    def test_cached_geometry_preview_matches_exact_pixel_layer_render(self) -> None:
        self.layer.styles.styles = [_wide_stroke()]
        item = self.view._layer_items[self.layer.id]
        item.sync_from_model()
        transformed = LayerTransform(330, 245, 255, 165, 31)

        item.begin_interactive_transform()
        self.layer.transform = transformed
        item.sync_transform_from_model()
        preview = self._scene_image()

        item.end_interactive_transform()
        item.sync_from_model()
        exact = self._scene_image()

        self.assertEqual(preview, exact)

    def test_text_move_and_rotation_do_not_rebuild_text_style(self) -> None:
        editor = TextEditorItem()
        editor.setPlainText("Styled text")
        editor.setTextWidth(240)
        editor.set_frame_rect(QRectF(0, 0, 240, 90))
        self.view._scene.addItem(editor)
        self.view._text_editor_item = editor
        self.view._sync_text_editor_style = Mock()

        self.view._apply_text_editor_transform(
            LayerTransform(240, 180, 240, 90, 0),
        )
        self.view._apply_text_editor_transform(
            LayerTransform(260, 200, 240, 90, 27),
        )

        self.view._sync_text_editor_style.assert_not_called()
        self.assertAlmostEqual(27.0, editor.rotation())

    def test_text_resize_defers_expensive_style_rebuild_until_release(self) -> None:
        editor = TextEditorItem()
        editor.setPlainText("Styled text")
        editor.setTextWidth(240)
        editor.set_frame_rect(QRectF(0, 0, 240, 90))
        self.view._scene.addItem(editor)
        self.view._text_editor_item = editor
        self.view._sync_text_editor_style = Mock()

        self.view._start_text_editor_transform("se", QPointF(240, 90))
        interaction = self.view._interaction
        self.assertIsNotNone(interaction)
        self.view._apply_text_editor_transform(
            LayerTransform(150, 65, 300, 130, 0),
        )

        self.view._sync_text_editor_style.assert_not_called()
        self.view._finish_interactive_transform(interaction, commit=True)
        self.view._sync_text_editor_style.assert_called_once_with()

    def _scene_image(self) -> QImage:
        image = QImage(640, 480, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        self.view._scene.render(
            painter,
            QRectF(0, 0, 640, 480),
            QRectF(0, 0, 640, 480),
        )
        painter.end()
        return image


class InteractiveStyleCacheTests(unittest.TestCase):
    def test_resize_reuses_heavy_effect_then_restores_exact_final_scale(self) -> None:
        renderer = TextLayerVectorRenderer()
        renderer.set_interactive_transform(True)

        _paint_wide_style(renderer, 1.0)
        self.assertEqual(1, len(renderer._large_outside_stroke_cache))
        first_image_key = renderer._large_outside_stroke_cache[0][-1].cacheKey()

        _paint_wide_style(renderer, 1.75)
        self.assertEqual(1, len(renderer._large_outside_stroke_cache))
        self.assertEqual(
            first_image_key,
            renderer._large_outside_stroke_cache[0][-1].cacheKey(),
        )

        renderer.set_interactive_transform(False)
        _paint_wide_style(renderer, 1.75)
        self.assertEqual(2, len(renderer._large_outside_stroke_cache))
        self.assertIn(
            1.75,
            {entry[4] for entry in renderer._large_outside_stroke_cache},
        )

    def test_text_editor_uses_full_cache_only_during_transform(self) -> None:
        editor = TextEditorItem()
        editor.set_frame_rect(QRectF(0, 0, 260, 100))
        editor.set_canvas_rect(QRectF(0, 0, 180, 100))
        editor.setPos(-80, 0)

        clipped = editor._vector_preview_bounds()
        editor.begin_interactive_transform()
        full = editor._vector_preview_bounds()
        editor.end_interactive_transform()

        self.assertLess(clipped.width(), full.width())
        self.assertEqual(QRectF(0, 0, 260, 100), full)

    def test_text_resize_scales_one_snapshot_instead_of_rerendering_styles(self) -> None:
        editor = TextEditorItem()
        editor.set_frame_rect(QRectF(0, 0, 260, 100))
        editor.set_canvas_rect(QRectF(-100, -100, 600, 400))
        path = QPainterPath()
        path.addRoundedRect(QRectF(20, 20, 180, 55), 12, 12)
        editor.set_vector_style_effects(
            [_wide_stroke()],
            TextAntiAliasMode.SMOOTH,
            QColor("#172027"),
            path,
        )

        image = QImage(520, 300, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        editor._vector_preview_image(painter, path)
        painter.end()

        editor.begin_interactive_transform("resize")
        self.assertFalse(editor._interactive_snapshot.isNull())
        editor.set_frame_rect(QRectF(0, 0, 420, 170))
        editor._vector_preview_image = Mock(
            side_effect=AssertionError("style preview rerendered")
        )

        output = QImage(620, 360, QImage.Format.Format_ARGB32_Premultiplied)
        output.fill(Qt.GlobalColor.transparent)
        painter = QPainter(output)
        editor._paint_vector_style_effects(painter)
        painter.end()

        self.assertGreater(
            sum(
                output.pixelColor(x, y).alpha() > 0
                for y in range(output.height())
                for x in range(output.width())
            ),
            0,
        )


if __name__ == "__main__":
    unittest.main()
