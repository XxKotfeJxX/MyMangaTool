from __future__ import annotations

from collections import OrderedDict
from math import log

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ...models.brush import BrushPreset, BrushSettings


SIZE_SLIDER_MAX = 1000
BRUSH_SIZE_MAX = 500


class BrushPreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BrushPreview")
        self.setFixedHeight(92)
        self._settings = BrushSettings("hard_round", 18, 85)
        self._preset: BrushPreset | None = None
        self._color = QColor("#111111")

    def set_state(self, settings: BrushSettings, preset: BrushPreset, color: QColor) -> None:
        self._settings = settings.copy()
        self._preset = preset
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#11161b"))

        if self._preset is None:
            painter.end()
            return

        preview_rect = QRectF(14, 12, self.width() - 28, self.height() - 24)
        center = preview_rect.center()
        radius = min(preview_rect.width(), preview_rect.height()) * 0.36
        size_scale = min(1.0, max(0.16, self._settings.size / 120))
        _paint_brush_tip(
            painter,
            QRectF(
                center.x() - radius * size_scale,
                center.y() - radius * size_scale,
                radius * size_scale * 2,
                radius * size_scale * 2,
            ),
            self._preset,
            self._color,
            self._settings.hardness,
            preview=True,
        )
        painter.end()


class BrushPresetRow(QFrame):
    clicked = Signal(str)

    def __init__(self, preset: BrushPreset, active: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._preset_id = preset.id
        self.setObjectName("BrushPresetRow")
        self.setProperty("activePreset", active)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(36)

        icon = QLabel(self)
        icon.setObjectName("BrushPresetIcon")
        icon.setPixmap(make_brush_icon(preset, QColor("#dce3ea")).pixmap(28, 28))
        icon.setFixedSize(30, 30)

        label = QLabel(preset.name, self)
        label.setObjectName("BrushPresetName")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 2)
        layout.setSpacing(8)
        layout.addWidget(icon)
        layout.addWidget(label, 1)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._preset_id)
            event.accept()
            return
        super().mousePressEvent(event)


class BrushPopover(QFrame):
    size_changed = Signal(int)
    hardness_changed = Signal(int)
    preset_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BrushPopover")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFixedSize(330, 520)
        self.hide()

        self._settings = BrushSettings("hard_round", 18, 85)
        self._presets: tuple[BrushPreset, ...] = ()
        self._recent: tuple[BrushPreset, ...] = ()
        self._color = QColor("#111111")
        self._last_recent_key: tuple[str, ...] = ()
        self._last_presets_key: tuple[str, ...] = ()
        self._last_active_preset_id = ""
        self._last_color_key = ""

        self._preview = BrushPreview(self)
        self._size_value = QLabel("18 px", self)
        self._size_value.setObjectName("BrushValueLabel")
        self._hardness_value = QLabel("85%", self)
        self._hardness_value.setObjectName("BrushValueLabel")

        self._size_slider = QSlider(Qt.Orientation.Horizontal, self)
        self._size_slider.setObjectName("BrushSizeSlider")
        self._size_slider.setRange(0, SIZE_SLIDER_MAX)
        self._size_slider.valueChanged.connect(self._on_size_slider_changed)

        self._hardness_slider = QSlider(Qt.Orientation.Horizontal, self)
        self._hardness_slider.setObjectName("BrushHardnessSlider")
        self._hardness_slider.setRange(0, 100)
        self._hardness_slider.valueChanged.connect(self._on_hardness_slider_changed)

        self._recent_container = QWidget(self)
        self._recent_container.setObjectName("BrushRecentContainer")
        self._recent_layout = QHBoxLayout(self._recent_container)
        self._recent_layout.setContentsMargins(0, 0, 0, 0)
        self._recent_layout.setSpacing(6)

        self._preset_container = QWidget(self)
        self._preset_container.setObjectName("BrushPresetContainer")
        self._preset_layout = QVBoxLayout(self._preset_container)
        self._preset_layout.setContentsMargins(0, 0, 10, 14)
        self._preset_layout.setSpacing(6)
        self._preset_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        scroll = QScrollArea(self)
        scroll.setObjectName("BrushPresetScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setViewportMargins(0, 0, 4, 0)
        scroll.setWidget(self._preset_container)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(9)
        layout.addWidget(self._preview)
        layout.addLayout(self._slider_row("Розмір", self._size_value, self._size_slider))
        layout.addLayout(self._slider_row("Жорсткість", self._hardness_value, self._hardness_slider))
        layout.addWidget(self._recent_container)
        layout.addWidget(scroll, 1)

    def set_state(
        self,
        settings: BrushSettings,
        recent: tuple[BrushPreset, ...],
        presets: tuple[BrushPreset, ...],
        color: QColor,
    ) -> None:
        self._settings = settings.copy()
        self._recent = recent
        self._presets = presets
        self._color = QColor(color)

        preset = self._active_preset()
        self._preview.set_state(self._settings, preset, self._color)

        self._size_slider.blockSignals(True)
        self._size_slider.setValue(size_to_slider_value(self._settings.size))
        self._size_slider.blockSignals(False)
        self._size_value.setText(f"{self._settings.size} px")

        self._hardness_slider.blockSignals(True)
        self._hardness_slider.setValue(self._settings.hardness)
        self._hardness_slider.blockSignals(False)
        self._hardness_value.setText(f"{self._settings.hardness}%")

        self._refresh_brush_lists_if_needed()

    def show_at(self, viewport_pos) -> None:
        if self.parentWidget() is not None:
            parent_rect = self.parentWidget().rect()
            x = min(max(8, viewport_pos.x()), max(8, parent_rect.width() - self.width() - 8))
            y = min(max(8, viewport_pos.y()), max(8, parent_rect.height() - self.height() - 8))
            self.move(x, y)
        self.show()
        self.raise_()

    def _active_preset(self) -> BrushPreset:
        return next(
            (preset for preset in self._presets if preset.id == self._settings.preset_id),
            self._presets[0],
        )

    def _slider_row(self, title: str, value_label: QLabel, slider: QSlider) -> QGridLayout:
        title_label = QLabel(title, self)
        title_label.setObjectName("BrushSliderLabel")
        row = QGridLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setHorizontalSpacing(8)
        row.setVerticalSpacing(4)
        row.addWidget(title_label, 0, 0)
        row.addWidget(value_label, 0, 1, Qt.AlignmentFlag.AlignRight)
        row.addWidget(slider, 1, 0, 1, 2)
        return row

    def _rebuild_recent(self) -> None:
        _clear_layout(self._recent_layout)
        for preset in self._recent[:5]:
            button = QToolButton(self._recent_container)
            button.setObjectName("BrushRecentButton")
            button.setCheckable(True)
            button.setChecked(preset.id == self._settings.preset_id)
            button.setIcon(make_brush_icon(preset, self._color))
            button.setIconSize(QSize(28, 28))
            button.setFixedSize(42, 38)
            button.setToolTip(preset.name)
            button.clicked.connect(lambda _checked=False, preset_id=preset.id: self.preset_selected.emit(preset_id))
            self._recent_layout.addWidget(button)
        self._recent_layout.addStretch(1)

    def _rebuild_presets(self) -> None:
        _clear_layout(self._preset_layout)
        grouped: OrderedDict[str, list[BrushPreset]] = OrderedDict()
        for preset in self._presets:
            grouped.setdefault(preset.category_name, []).append(preset)

        for category_name, presets in grouped.items():
            label = QLabel(category_name, self._preset_container)
            label.setObjectName("BrushCategoryLabel")
            self._preset_layout.addWidget(label)
            for preset in presets:
                row = BrushPresetRow(
                    preset=preset,
                    active=preset.id == self._settings.preset_id,
                    parent=self._preset_container,
                )
                row.clicked.connect(self.preset_selected)
                self._preset_layout.addWidget(row)
        bottom_gap = QWidget(self._preset_container)
        bottom_gap.setFixedHeight(12)
        self._preset_layout.addWidget(bottom_gap)

    def _refresh_brush_lists_if_needed(self) -> None:
        recent_key = tuple(preset.id for preset in self._recent)
        presets_key = tuple(preset.id for preset in self._presets)
        active_preset_id = self._settings.preset_id
        color_key = self._color.name(QColor.NameFormat.HexArgb)

        if recent_key != self._last_recent_key or active_preset_id != self._last_active_preset_id or color_key != self._last_color_key:
            self._rebuild_recent()
            self._last_recent_key = recent_key

        if presets_key != self._last_presets_key or active_preset_id != self._last_active_preset_id:
            self._rebuild_presets()
            self._last_presets_key = presets_key

        self._last_active_preset_id = active_preset_id
        self._last_color_key = color_key

    def _on_size_slider_changed(self, value: int) -> None:
        size = slider_value_to_size(value)
        self._settings.size = size
        self._size_value.setText(f"{size} px")
        self._preview.set_state(self._settings, self._active_preset(), self._color)
        self.size_changed.emit(size)

    def _on_hardness_slider_changed(self, value: int) -> None:
        self._settings.hardness = value
        self._hardness_value.setText(f"{value}%")
        self._preview.set_state(self._settings, self._active_preset(), self._color)
        self.hardness_changed.emit(value)


def slider_value_to_size(value: int) -> int:
    if value <= 0:
        return 0
    normalized = max(0.0, min(1.0, value / SIZE_SLIDER_MAX))
    return round((BRUSH_SIZE_MAX + 1) ** normalized - 1)


def size_to_slider_value(size: int) -> int:
    if size <= 0:
        return 0
    normalized = log(min(BRUSH_SIZE_MAX, size) + 1, BRUSH_SIZE_MAX + 1)
    return round(normalized * SIZE_SLIDER_MAX)


def make_brush_icon(preset: BrushPreset, color: QColor) -> QIcon:
    pixmap = QPixmap(34, 34)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _paint_brush_tip(painter, QRectF(5, 5, 24, 24), preset, color, preset.default_hardness, preview=False)
    painter.end()
    return QIcon(pixmap)


def _paint_brush_tip(
    painter: QPainter,
    rect: QRectF,
    preset: BrushPreset,
    color: QColor,
    hardness: int,
    preview: bool,
) -> None:
    center = rect.center()
    radius = min(rect.width(), rect.height()) / 2
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setOpacity(1.0 if preview else max(0.55, preset.opacity))

    tip_color = QColor(color)
    if preset.tip in {"soft_round", "airbrush", "watercolor"} or hardness < 80:
        transparent = QColor(tip_color)
        transparent.setAlpha(0)
        gradient = QRadialGradient(center, radius)
        inner = max(0.02, min(0.82, hardness / 100))
        if preset.tip in {"airbrush", "watercolor"}:
            inner = min(inner, 0.18)
        gradient.setColorAt(0, tip_color)
        gradient.setColorAt(inner, tip_color)
        gradient.setColorAt(1, transparent)
        painter.setBrush(gradient)
        painter.drawEllipse(rect)
    elif preset.tip == "pastel":
        painter.setBrush(tip_color)
        painter.drawRoundedRect(rect.adjusted(2, 5, -2, -5), 3, 3)
    elif preset.tip in {"grass", "leaves"}:
        painter.setBrush(tip_color)
        for index in range(6):
            x = rect.left() + 5 + (index % 3) * radius * 0.72
            y = rect.top() + 7 + (index // 3) * radius * 0.62
            if preset.tip == "grass":
                painter.drawRect(QRectF(x, y - 5, 2.4, 12))
            else:
                painter.drawEllipse(QRectF(x - 2.5, y - 2.0, 7, 5))
    elif preset.tip == "bristle":
        painter.setBrush(tip_color)
        painter.drawEllipse(rect.adjusted(3, 4, -3, -4))
        painter.setPen(QPen(QColor("#111820"), 1.0))
        for index in range(4):
            y = rect.top() + 8 + index * 4
            painter.drawLine(rect.left() + 7, y, rect.right() - 7, y + 1)
    else:
        painter.setBrush(tip_color)
        painter.drawEllipse(rect)

    painter.restore()


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
