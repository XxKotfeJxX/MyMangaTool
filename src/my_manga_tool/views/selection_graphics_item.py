from __future__ import annotations

from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGraphicsPathItem, QStyleOptionGraphicsItem, QWidget


class SelectionGraphicsItem(QGraphicsPathItem):
    def __init__(self, path: QPainterPath | None = None, preview: bool = False) -> None:
        super().__init__(path or QPainterPath())
        self._preview = preview
        self.setZValue(2000 if preview else 1500)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        fill_color = QColor(54, 194, 143, 30 if self._preview else 20)
        painter.setBrush(fill_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(self.path())

        painter.setBrush(Qt.BrushStyle.NoBrush)
        white_pen = QPen(QColor("#f7fffb"), 1.2, Qt.PenStyle.DashLine)
        white_pen.setDashPattern([4, 4])
        painter.setPen(white_pen)
        painter.drawPath(self.path())

        green_pen = QPen(QColor("#36c28f"), 1.2, Qt.PenStyle.DashLine)
        green_pen.setDashPattern([4, 4])
        green_pen.setDashOffset(4)
        painter.setPen(green_pen)
        painter.drawPath(self.path())
        painter.restore()
