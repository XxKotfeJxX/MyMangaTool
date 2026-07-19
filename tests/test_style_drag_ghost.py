from __future__ import annotations

import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from my_manga_tool.models.layer_style import LayerStyle, LayerStyleKind
from my_manga_tool.views.layer_properties_dialog import StyleTabRow


_APP = QApplication.instance() or QApplication([])


class _MouseEvent:
    def __init__(
        self,
        position: QPoint,
        *,
        button: Qt.MouseButton = Qt.MouseButton.NoButton,
        buttons: Qt.MouseButton = Qt.MouseButton.NoButton,
    ) -> None:
        self._position = QPointF(position)
        self._button = button
        self._buttons = buttons
        self.accepted = False

    def position(self) -> QPointF:
        return QPointF(self._position)

    def button(self) -> Qt.MouseButton:
        return self._button

    def buttons(self) -> Qt.MouseButton:
        return self._buttons

    def accept(self) -> None:
        self.accepted = True


class _HighDpiStyleRow(StyleTabRow):
    def __init__(self, preview: QPixmap, parent: QWidget) -> None:
        style = LayerStyle(LayerStyleKind.STROKE, enabled=True, id="stroke-1")
        super().__init__("layer-1", style, 1, parent)
        self._test_preview = preview

    def grab(self, rectangle=None) -> QPixmap:
        return self._test_preview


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


class StyleDragGhostTests(unittest.TestCase):
    def test_drag_preview_preserves_fractional_and_integer_dpr(self) -> None:
        body = QWidget()
        body.resize(220, 60)

        for dpr in (1.5, 2.0):
            with self.subTest(dpr=dpr):
                source = QPixmap(round(200 * dpr), round(40 * dpr))
                source.setDevicePixelRatio(dpr)
                source.fill(Qt.GlobalColor.white)
                row = _HighDpiStyleRow(source, body)
                row.resize(200, 40)
                row._press_pos = QPoint(37, 11)

                preview, hotspot = row._drag_preview()

                self.assertAlmostEqual(dpr, preview.devicePixelRatio())
                self.assertEqual(row.size(), preview.deviceIndependentSize().toSize())
                self.assertEqual(QPoint(37, 11), hotspot)
                preview_image = preview.toImage()
                self.assertGreater(
                    preview_image.pixelColor(
                        round(preview.width() * 0.75),
                        round(preview.height() * 0.65),
                    ).alpha(),
                    0,
                )
                row.deleteLater()

    def test_drag_preview_clamps_anchor_to_logical_card_bounds(self) -> None:
        body = QWidget()
        source = QPixmap(400, 80)
        source.setDevicePixelRatio(2.0)
        source.fill(Qt.GlobalColor.white)
        row = _HighDpiStyleRow(source, body)
        row.resize(200, 40)

        for press_position, expected in (
            (QPoint(-8, -3), QPoint(0, 0)),
            (QPoint(250, 90), QPoint(199, 39)),
        ):
            with self.subTest(press_position=press_position):
                row._press_pos = press_position
                _preview, hotspot = row._drag_preview()
                self.assertEqual(expected, hotspot)

    def test_ghost_keeps_press_anchor_and_dpr_inside_scrolled_list(self) -> None:
        scroll = QScrollArea()
        scroll.resize(240, 100)
        body = QWidget()
        body.resize(220, 420)
        scroll.setWidget(body)

        source = QPixmap(400, 80)
        source.setDevicePixelRatio(2.0)
        source.fill(Qt.GlobalColor.white)
        row = _HighDpiStyleRow(source, body)
        row.setGeometry(10, 260, 200, 40)

        scroll.show()
        _APP.processEvents()
        scroll.verticalScrollBar().setValue(190)
        self.assertGreater(scroll.verticalScrollBar().value(), 0)

        press_position = QPoint(29, 14)
        move_position = QPoint(70, 20)
        row.mousePressEvent(
            _MouseEvent(
                press_position,
                button=Qt.MouseButton.LeftButton,
                buttons=Qt.MouseButton.LeftButton,
            )
        )

        _DragSpy.last = None
        with patch("my_manga_tool.views.layer_properties_dialog.QDrag", _DragSpy):
            row.mouseMoveEvent(
                _MouseEvent(
                    move_position,
                    buttons=Qt.MouseButton.LeftButton,
                )
            )

        drag = _DragSpy.last
        self.assertIsNotNone(drag)
        assert drag is not None and drag.pixmap is not None and drag.hotspot is not None

        self.assertEqual(2.0, drag.pixmap.devicePixelRatio())
        self.assertEqual(row.size(), drag.pixmap.deviceIndependentSize().toSize())
        self.assertEqual(press_position, drag.hotspot)

        # Native DnD positions the preview at cursor - hotspot. Keeping the
        # press point as the hotspot prevents a jump when the drag begins,
        # regardless of the scroll area's viewport offset.
        self.assertEqual(move_position - press_position, move_position - drag.hotspot)


if __name__ == "__main__":
    unittest.main()
