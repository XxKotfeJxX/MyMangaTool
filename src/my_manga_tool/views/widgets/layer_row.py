from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from ...models.layer import LayerModel
from ...models.layer_style import LayerStyle
from .icon_factory import make_visibility_icon


class LayerStyleSummaryRow(QWidget):
    double_clicked = Signal(str, str)

    def __init__(self, layer_id: str, style_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerStyleRow")
        self._layer_id = layer_id
        self._style_id = style_id

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self._layer_id, self._style_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class LayerRow(QWidget):
    visibility_toggled = Signal(str)
    styles_visibility_toggled = Signal(str)
    style_visibility_toggled = Signal(str, str)
    properties_requested = Signal(str)
    style_properties_requested = Signal(str, str)

    BASE_HEIGHT = 38
    STYLE_HEADER_HEIGHT = 20
    STYLE_ROW_HEIGHT = 19

    def __init__(self, layer: LayerModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerRow")
        self._layer = layer
        self._style_signature = self._make_style_signature(layer)

        self._visibility_button = QToolButton(self)
        self._visibility_button.setObjectName("LayerVisibilityButton")
        self._visibility_button.setAutoRaise(True)
        self._visibility_button.setFixedSize(30, 30)
        self._visibility_button.setIconSize(QSize(20, 20))
        self._visibility_button.clicked.connect(lambda: self.visibility_toggled.emit(self._layer.id))

        self._name_label = QLabel(self)
        self._name_label.setObjectName("LayerName")
        self._name_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        self._meta_label = QLabel(self)
        self._meta_label.setObjectName("LayerMeta")
        self._meta_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)

        self._top_layout = QHBoxLayout()
        self._top_layout.setContentsMargins(6 + layer.depth * 14, 0, 8, 0)
        self._top_layout.setSpacing(8)
        self._top_layout.addWidget(self._visibility_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._top_layout.addWidget(self._name_label, 1)
        self._top_layout.addWidget(self._meta_label)

        self._styles_container = QWidget(self)
        self._styles_container.setObjectName("LayerStylesContainer")
        self._styles_layout = QVBoxLayout(self._styles_container)
        self._styles_layout.setContentsMargins(42 + layer.depth * 14, 0, 8, 5)
        self._styles_layout.setSpacing(1)

        self._root_layout.addLayout(self._top_layout)
        self._root_layout.addWidget(self._styles_container)

        self.refresh(layer)

    def refresh(self, layer: LayerModel) -> None:
        self._layer = layer
        self._style_signature = self._make_style_signature(layer)
        self._top_layout.setContentsMargins(6 + layer.depth * 14, 0, 8, 0)
        self._styles_layout.setContentsMargins(42 + layer.depth * 14, 0, 8, 5)
        self._visibility_button.setIcon(make_visibility_icon(layer.visible))
        self._visibility_button.setToolTip("Шар видимий" if layer.visible else "Шар прихований")
        self._name_label.setText(layer.name)
        self._meta_label.setText(f"{round(layer.opacity * 100)}%")
        self._rebuild_style_rows(layer)
        self.setMinimumHeight(self.sizeHint().height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override.
        height = self.BASE_HEIGHT
        active_styles = self._active_styles(self._layer)
        if active_styles:
            height += self.STYLE_HEADER_HEIGHT
            height += len(active_styles) * self.STYLE_ROW_HEIGHT
            height += 5
        return QSize(0, height)

    def has_structural_change(self, layer: LayerModel) -> bool:
        return self._style_signature != self._make_style_signature(layer)

    def drag_pixmap(self) -> QPixmap:
        width = max(220, self.width())
        height = min(max(self.sizeHint().height(), self.BASE_HEIGHT), 96)
        pixmap = QPixmap(width, height)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1, 1, width - 2, height - 2)
        painter.setPen(QPen(QColor("#36c28f"), 1.4))
        painter.setBrush(QColor(24, 35, 31, 184))
        painter.drawRoundedRect(rect, 4, 4)

        painter.setPen(QColor(220, 227, 234, 210))
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        painter.drawText(QRectF(38, 7, width - 78, 18), Qt.AlignmentFlag.AlignLeft, self._layer.name)
        painter.setPen(QColor(135, 147, 160, 205))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(QRectF(width - 50, 7, 42, 18), Qt.AlignmentFlag.AlignRight, f"{round(self._layer.opacity * 100)}%")

        painter.setPen(QColor(174, 184, 196, 210))
        painter.drawEllipse(QRectF(13, 13, 11, 7))
        if self._active_styles(self._layer) and height > self.BASE_HEIGHT:
            painter.setPen(QColor(159, 170, 182, 205))
            painter.drawText(QRectF(42, 35, width - 50, 18), Qt.AlignmentFlag.AlignLeft, "Стилі шару")
        painter.end()
        return pixmap

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.properties_requested.emit(self._layer.id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _rebuild_style_rows(self, layer: LayerModel) -> None:
        self._clear_styles()
        active_styles = self._active_styles(layer)
        self._styles_container.setVisible(bool(active_styles))
        if not active_styles:
            return

        header = QWidget(self._styles_container)
        header.setObjectName("LayerStyleHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(5)

        eye = self._small_eye(layer.styles.visible, header)
        eye.clicked.connect(lambda: self.styles_visibility_toggled.emit(layer.id))
        title = QLabel("Стилі шару", header)
        title.setObjectName("LayerStyleHeaderLabel")
        header_layout.addWidget(eye, 0, Qt.AlignmentFlag.AlignVCenter)
        header_layout.addWidget(title, 1)
        self._styles_layout.addWidget(header)

        seen: dict[str, int] = {}
        for style in active_styles:
            self._styles_layout.addWidget(self._style_row(layer.id, style, seen))

    def _style_row(self, layer_id: str, style: LayerStyle, seen: dict[str, int]) -> QWidget:
        row = LayerStyleSummaryRow(layer_id, style.id, self._styles_container)
        row.double_clicked.connect(self.style_properties_requested)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(15, 0, 0, 0)
        layout.setSpacing(5)

        eye = self._small_eye(style.visible, row)
        eye.clicked.connect(lambda: self.style_visibility_toggled.emit(layer_id, style.id))

        seen[style.label] = seen.get(style.label, 0) + 1
        suffix = f" {seen[style.label]}" if seen[style.label] > 1 else ""
        label = QLabel(f"{style.label}{suffix}", row)
        label.setObjectName("LayerStyleLabel")
        label.setProperty("styleEnabled", style.enabled)

        layout.addWidget(eye, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(label, 1)
        return row

    def _small_eye(self, visible: bool, parent: QWidget) -> QToolButton:
        button = QToolButton(parent)
        button.setObjectName("LayerStyleVisibilityButton")
        button.setAutoRaise(True)
        button.setFixedSize(20, 18)
        button.setIcon(make_visibility_icon(visible))
        button.setIconSize(QSize(14, 14))
        return button

    def _clear_styles(self) -> None:
        while self._styles_layout.count():
            item = self._styles_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _make_style_signature(self, layer: LayerModel) -> tuple[tuple[str, str], ...]:
        return tuple((style.id, style.kind.value) for style in self._active_styles(layer))

    def _active_styles(self, layer: LayerModel) -> list[LayerStyle]:
        return [style for style in layer.styles.styles if style.enabled]
