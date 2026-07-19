from __future__ import annotations

import unittest

from PySide6.QtCore import QPoint, QPointF
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.views.canvas_view import CanvasView


_APP = QApplication.instance() or QApplication([])


class CanvasZoomAnchorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.view = CanvasView()
        self.view.resize(800, 600)
        self.view.show()
        _APP.processEvents()
        self.view.set_document(
            DocumentModel(
                path=None,
                canvas_width=1000,
                canvas_height=700,
                format_name="PNG",
                layers=[],
            )
        )
        _APP.processEvents()

    def tearDown(self) -> None:
        self.view.close()
        self.view.deleteLater()
        _APP.processEvents()

    def assert_anchor_stable(self, viewport_pos: QPoint, factor: float) -> None:
        before = self.view.mapToScene(viewport_pos)

        self.view.zoom_by(factor, QPointF(viewport_pos))
        _APP.processEvents()

        after = self.view.mapToScene(viewport_pos)
        # Scroll bars work in integer device pixels. At a fractional fit zoom
        # that can be just under two scene pixels, while the regression moved
        # the anchor by dozens of pixels on the very first step.
        self.assertLess(abs(after.x() - before.x()), 2.1)
        self.assertLess(abs(after.y() - before.y()), 2.1)

    def test_first_zoom_after_fit_keeps_the_scene_point_under_cursor(self) -> None:
        self.assert_anchor_stable(QPoint(170, 145), 1.18)

    def test_repeated_zoom_in_and_out_keeps_different_cursor_anchors(self) -> None:
        for position, factor in (
            (QPoint(650, 430), 1.18),
            (QPoint(260, 180), 1.18),
            (QPoint(510, 350), 1 / 1.18),
            (QPoint(120, 470), 1 / 1.18),
        ):
            with self.subTest(position=position, factor=factor):
                self.assert_anchor_stable(position, factor)

    def test_zoom_buttons_still_use_the_viewport_center(self) -> None:
        center = self.view.viewport().rect().center()
        before = self.view.mapToScene(center)

        self.view.zoom_in()
        _APP.processEvents()

        after = self.view.mapToScene(center)
        self.assertLess(abs(after.x() - before.x()), 2.1)
        self.assertLess(abs(after.y() - before.y()), 2.1)


if __name__ == "__main__":
    unittest.main()
