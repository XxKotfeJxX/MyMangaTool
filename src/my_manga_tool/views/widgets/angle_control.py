from __future__ import annotations

from math import atan2, cos, degrees, radians, sin

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QWidget


class AngleControl(QWidget):
    angle_changed = Signal(float)
    drag_started = Signal()
    drag_finished = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AngleControl")
        self.setFixedSize(54, 54)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Перетягни, щоб змінити кут. Shift прив'язує до 15°.")
        self._angle = 0.0

    def set_angle(self, angle: float) -> None:
        normalized = float(angle) % 360.0
        if abs(self._angle - normalized) < 0.001:
            return
        self._angle = normalized
        self.update()

    def angle(self) -> float:
        return self._angle

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = self.rect().adjusted(6, 6, -6, -6)
        center = QPointF(rect.center())
        radius = min(rect.width(), rect.height()) / 2
        angle = radians(self._angle)
        pointer = QPointF(
            center.x() + sin(angle) * radius * 0.78,
            center.y() - cos(angle) * radius * 0.78,
        )

        painter.setPen(QPen(QColor("#43505c"), 2))
        painter.setBrush(QColor("#101419"))
        painter.drawEllipse(center, radius, radius)
        painter.setPen(QPen(QColor("#36c28f"), 2))
        painter.drawLine(center, pointer)
        painter.setBrush(QColor("#36c28f"))
        painter.setPen(QPen(QColor("#0d1116"), 1))
        painter.drawEllipse(pointer, 4.5, 4.5)
        painter.setBrush(QColor("#cfe8df"))
        painter.drawEllipse(center, 2.5, 2.5)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.drag_started.emit()
            self._set_angle_from_position(event.position(), event.modifiers())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override.
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._set_angle_from_position(event.position(), event.modifiers())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_finished.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override.
        if event.key() in {Qt.Key.Key_Left, Qt.Key.Key_Right}:
            step = 15.0 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
            if event.key() == Qt.Key.Key_Left:
                step = -step
            self._commit_angle(self._angle + step)
            event.accept()
            return
        super().keyPressEvent(event)

    def _set_angle_from_position(self, position: QPointF, modifiers: Qt.KeyboardModifier) -> None:
        center = QPointF(self.rect().center())
        dx = position.x() - center.x()
        dy = position.y() - center.y()
        angle = degrees(atan2(dx, -dy)) % 360.0
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            angle = round(angle / 15.0) * 15.0
        self._commit_angle(angle)

    def _commit_angle(self, angle: float) -> None:
        normalized = float(angle) % 360.0
        if abs(self._angle - normalized) < 0.001:
            return
        self._angle = normalized
        self.update()
        self.angle_changed.emit(self._angle)
