from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor


class ColorController(QObject):
    colors_changed = Signal(object, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._primary = QColor("#111111")
        self._secondary = QColor("#ffffff")

    @property
    def primary(self) -> QColor:
        return QColor(self._primary)

    @property
    def secondary(self) -> QColor:
        return QColor(self._secondary)

    def set_primary(self, color: QColor) -> None:
        if not color.isValid():
            return
        self._primary = QColor(color)
        self.colors_changed.emit(self.primary, self.secondary)

    def set_secondary(self, color: QColor) -> None:
        if not color.isValid():
            return
        self._secondary = QColor(color)
        self.colors_changed.emit(self.primary, self.secondary)

    def swap(self) -> None:
        self._primary, self._secondary = self._secondary, self._primary
        self.colors_changed.emit(self.primary, self.secondary)
