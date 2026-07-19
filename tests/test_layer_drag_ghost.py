from __future__ import annotations

import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidgetItem, QToolButton, QWidget

from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.layer_style import LayerStyle, LayerStyleCollection, LayerStyleKind
from my_manga_tool.views.widgets.layer_list import LayerListWidget
from my_manga_tool.views.widgets.layer_row import LayerRow, LayerStyleSummaryRow


_APP = QApplication.instance() or QApplication([])


class _HighDpiLayerRow(LayerRow):
    def __init__(
        self,
        layer: LayerModel,
        dpr: float,
        parent: QWidget | None = None,
    ) -> None:
        self._test_dpr = dpr
        super().__init__(layer, parent)

    def devicePixelRatioF(self) -> float:  # noqa: N802 - mirrors Qt API.
        return self._test_dpr


class _DragSpy:
    last: "_DragSpy | None" = None

    def __init__(self, source: QWidget) -> None:
        self.source = source
        self.pixmap: QPixmap | None = None
        self.hotspot: QPoint | None = None
        _DragSpy.last = self

    def setMimeData(self, mime_data) -> None:  # noqa: N802 - mirrors Qt API.
        self.mime_data = mime_data

    def setPixmap(self, pixmap: QPixmap) -> None:  # noqa: N802 - mirrors Qt API.
        self.pixmap = pixmap

    def setHotSpot(self, hotspot: QPoint) -> None:  # noqa: N802 - mirrors Qt API.
        self.hotspot = QPoint(hotspot)

    def exec(self, action):
        self.action = action
        return action


def _styled_layer() -> LayerModel:
    image = QImage(8, 8, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    layer = LayerModel.from_image(
        "Hidden styled text",
        image,
        visible=False,
        opacity=0.73,
        kind="text",
    )
    layer.styles = LayerStyleCollection(
        visible=False,
        styles=[
            LayerStyle(LayerStyleKind.STROKE, enabled=True, visible=True, id="stroke"),
            LayerStyle(
                LayerStyleKind.COLOR_OVERLAY,
                enabled=True,
                visible=False,
                id="color-overlay",
            ),
            LayerStyle(
                LayerStyleKind.GRADIENT_OVERLAY,
                enabled=True,
                visible=True,
                id="gradient-overlay",
            ),
            LayerStyle(
                LayerStyleKind.DROP_SHADOW,
                enabled=False,
                visible=True,
                id="disabled-shadow",
            ),
        ],
    )
    return layer


def _render_row_snapshot(row: LayerRow, dpr: float) -> QPixmap:
    physical_size = QSize(
        round(row.width() * dpr),
        round(row.height() * dpr),
    )
    snapshot = QPixmap(physical_size)
    snapshot.setDevicePixelRatio(dpr)
    snapshot.fill(Qt.GlobalColor.transparent)
    painter = QPainter(snapshot)
    row.render(painter, QPoint())
    painter.end()
    return snapshot


def _snapshot_with_opacity(snapshot: QPixmap, opacity: float) -> QPixmap:
    ghost = QPixmap(snapshot.size())
    ghost.setDevicePixelRatio(snapshot.devicePixelRatio())
    ghost.fill(Qt.GlobalColor.transparent)

    painter = QPainter(ghost)
    painter.setOpacity(opacity)
    painter.drawPixmap(0, 0, snapshot)
    painter.end()
    return ghost


def _physical_rect(widget: QWidget, row: QWidget, dpr: float) -> QRect:
    origin = widget.mapTo(row, QPoint())
    return QRect(
        round(origin.x() * dpr),
        round(origin.y() * dpr),
        round(widget.width() * dpr),
        round(widget.height() * dpr),
    )


def _rgba(image: QImage) -> QImage:
    return image.convertToFormat(QImage.Format.Format_RGBA8888)


class LayerDragGhostTests(unittest.TestCase):
    def test_ghost_is_full_row_snapshot_at_fractional_and_integer_dpr(self) -> None:
        for dpr in (1.5, 2.0):
            with self.subTest(dpr=dpr):
                row = _HighDpiLayerRow(_styled_layer(), dpr)
                row.resize(300, row.sizeHint().height())
                row.show()
                _APP.processEvents()

                style_rows = row.findChildren(LayerStyleSummaryRow)
                self.assertEqual(3, len(style_rows))
                self.assertGreater(row.height(), 96)

                row_snapshot = _render_row_snapshot(row, dpr)
                exact_snapshot = _snapshot_with_opacity(row_snapshot, 1.0)
                dimmed_snapshot = _snapshot_with_opacity(row_snapshot, 0.82)
                ghost = row.drag_pixmap()

                self.assertAlmostEqual(dpr, ghost.devicePixelRatio())
                self.assertEqual(row.size(), ghost.deviceIndependentSize().toSize())
                self.assertEqual(row_snapshot.size(), ghost.size())

                # Compare the real visibility icons and every active style row
                # after applying the ghost's opacity. The green card border is
                # intentionally excluded, so this does not over-specify its AA.
                controls = row.findChildren(QToolButton)
                self.assertEqual(5, len(controls))
                exact_image = exact_snapshot.toImage()
                dimmed_image = dimmed_snapshot.toImage()
                ghost_image = ghost.toImage()
                for control in controls:
                    rect = _physical_rect(control, row, dpr)
                    self.assertFalse(rect.isEmpty())
                    actual = _rgba(ghost_image.copy(rect))
                    candidates = (
                        _rgba(exact_image.copy(rect)),
                        _rgba(dimmed_image.copy(rect)),
                    )
                    self.assertTrue(
                        any(actual == candidate for candidate in candidates),
                        control.objectName(),
                    )

                for style_row in style_rows:
                    rect = _physical_rect(style_row, row, dpr)
                    actual = _rgba(ghost_image.copy(rect))
                    candidates = (
                        _rgba(exact_image.copy(rect)),
                        _rgba(dimmed_image.copy(rect)),
                    )
                    self.assertTrue(
                        any(actual == candidate for candidate in candidates),
                        style_row._style_id,
                    )

                row.close()
                row.deleteLater()

    def test_layer_list_uses_logical_press_anchor_as_hotspot(self) -> None:
        layer_list = LayerListWidget()
        layer_list.resize(320, 240)
        item = QListWidgetItem()
        layer = _styled_layer()
        item.setData(Qt.ItemDataRole.UserRole, layer.id)
        layer_list.addItem(item)

        row = _HighDpiLayerRow(layer, 2.0, layer_list)
        item.setSizeHint(row.sizeHint())
        layer_list.setItemWidget(item, row)
        layer_list.setCurrentItem(item)
        layer_list.show()
        _APP.processEvents()

        expected_hotspot = QPoint(47, 23)
        viewport_press = row.mapTo(layer_list.viewport(), expected_hotspot)
        QTest.mousePress(
            layer_list.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            viewport_press,
        )

        _DragSpy.last = None
        with patch("my_manga_tool.views.widgets.layer_list.QDrag", _DragSpy):
            layer_list.startDrag(Qt.DropAction.MoveAction)

        drag = _DragSpy.last
        self.assertIsNotNone(drag)
        assert drag is not None and drag.pixmap is not None and drag.hotspot is not None

        logical_size = drag.pixmap.deviceIndependentSize().toSize()
        self.assertEqual(row.size(), logical_size)
        self.assertAlmostEqual(2.0, drag.pixmap.devicePixelRatio())
        self.assertEqual(expected_hotspot, drag.hotspot)
        self.assertNotEqual(drag.pixmap.rect().center(), drag.hotspot)

        # A press position converted from the viewport can fall just outside
        # the card while layouts settle. The native hotspot must remain inside
        # the pixmap's logical bounds, never its physical DPR-scaled bounds.
        layer_list._drag_press_position = row.mapTo(
            layer_list.viewport(),
            QPoint(-12, logical_size.height() + 9),
        )
        self.assertEqual(
            QPoint(0, logical_size.height() - 1),
            layer_list._drag_hot_spot(row, drag.pixmap),
        )

        layer_list.close()
        layer_list.deleteLater()


if __name__ == "__main__":
    unittest.main()
