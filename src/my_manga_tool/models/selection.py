from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath, QTransform


@dataclass
class SelectionModel:
    path: QPainterPath

    @classmethod
    def from_rect(cls, rect: QRectF) -> "SelectionModel":
        path = QPainterPath()
        path.addRect(rect.normalized())
        return cls(path)

    def copy(self) -> "SelectionModel":
        return SelectionModel(QPainterPath(self.path))

    def moved(self, dx: float, dy: float) -> "SelectionModel":
        transform = QTransform()
        transform.translate(dx, dy)
        return SelectionModel(transform.map(self.path))

    def combined(self, other: "SelectionModel", operation: str) -> "SelectionModel | None":
        if operation == "add":
            path = self.path.united(other.path)
        elif operation == "subtract":
            path = self.path.subtracted(other.path)
        elif operation == "intersect":
            path = self.path.intersected(other.path)
        else:
            path = QPainterPath(other.path)

        if path.isEmpty():
            return None
        return SelectionModel(path)

    def contains(self, x: float, y: float) -> bool:
        return self.path.contains(QPointF(x, y))
