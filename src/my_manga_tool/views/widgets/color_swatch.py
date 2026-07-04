from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QToolButton, QWidget


class ColorSwatch(QWidget):
    primary_requested = Signal()
    secondary_requested = Signal()
    swap_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ColorSwatch")
        self.setFixedSize(42, 54)
        self._primary = QColor("#111111")
        self._secondary = QColor("#ffffff")

        self._secondary_button = QToolButton(self)
        self._secondary_button.setObjectName("SecondaryColorButton")
        self._secondary_button.setGeometry(14, 20, 24, 24)
        self._secondary_button.setToolTip("Побічний колір")
        self._secondary_button.clicked.connect(self.secondary_requested)

        self._primary_button = QToolButton(self)
        self._primary_button.setObjectName("PrimaryColorButton")
        self._primary_button.setGeometry(4, 6, 28, 28)
        self._primary_button.setToolTip("Основний колір")
        self._primary_button.clicked.connect(self.primary_requested)

        self._swap_button = QToolButton(self)
        self._swap_button.setObjectName("SwapColorsButton")
        self._swap_button.setText("↔")
        self._swap_button.setGeometry(26, 4, 14, 14)
        self._swap_button.setToolTip("Поміняти кольори місцями")
        self._swap_button.clicked.connect(self.swap_requested)

        self.set_colors(self._primary, self._secondary)

    def set_colors(self, primary: QColor, secondary: QColor) -> None:
        self._primary = QColor(primary)
        self._secondary = QColor(secondary)
        self._apply_button_color(self._primary_button, self._primary)
        self._apply_button_color(self._secondary_button, self._secondary)

    def _apply_button_color(self, button: QToolButton, color: QColor) -> None:
        border = "#f7fffb" if color.lightness() < 70 else "#20262d"
        button.setStyleSheet(
            f"background: {color.name()}; border: 1px solid {border}; border-radius: 3px;"
        )
