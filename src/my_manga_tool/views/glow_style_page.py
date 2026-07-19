from __future__ import annotations

from copy import deepcopy
from math import ceil, expm1, log1p

from PySide6.QtCore import QLineF, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..models.glow import (
    GLOW_BLEND_MODES,
    GLOW_CONTOUR_PRESETS,
    GLOW_FILL_TYPES,
    GLOW_KINDS,
    GLOW_SOURCES,
    GLOW_TECHNIQUES,
    contour_for_preset,
    contour_preset_id,
    glow_padding,
    normalize_glow_contour,
    normalize_glow_settings,
)
from ..models.gradient import GradientValue, gradient_from_settings
from ..models.layer_style import LayerStyle, LayerStyleKind, STYLE_LABELS
from .gradient_picker_dialog import GradientPickerDialog
from .widgets.color_picker_dialog import GradientColorPickerDialog
from .widgets.gradient_picker_controls import GradientPreviewButton, JumpSlider

try:
    from ..services.glow_renderer import GlowRenderer
except ImportError:  # The UI remains usable while the renderer is developed independently.
    GlowRenderer = None  # type: ignore[assignment,misc]


GLOW_SIZE_SLIDER_MAX = 1000
GLOW_SIZE_UI_MAX = 500.0
GLOW_UPDATE_THROTTLE_MS = 48
GLOW_DRAG_UPDATE_THROTTLE_MS = 120


class GlowStylePage(QFrame):
    settings_changed = Signal(object)

    def __init__(self, style: LayerStyle, index: int, parent: QWidget | None = None) -> None:
        if style.kind not in GLOW_KINDS:
            raise ValueError(f"GlowStylePage cannot edit {style.kind!r}")
        super().__init__(parent)
        self.setObjectName("LayerPropertiesPage")
        self._kind = style.kind
        self._style_kind = self._kind
        self._updating = True
        self._settings = normalize_glow_settings(self._kind, style.settings)
        self._gradient = gradient_from_settings(self._settings)
        self._gradient_dialog: GradientPickerDialog | None = None
        self._color_dialog: GradientColorPickerDialog | None = None
        self._dragging_slider = False
        self._value_labels: dict[str, QLabel] = {}

        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.timeout.connect(self._emit_settings_now)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 10, 14)
        root.setSpacing(10)

        title = QLabel(f"{STYLE_LABELS[self._kind]} {index}", self)
        title.setObjectName("LayerPropertiesSectionTitle")
        root.addWidget(title)

        self._preview = GlowPreview(self._kind, self)
        self._preview.setFixedHeight(96)
        self._preview.set_settings(self._settings)
        root.addWidget(self._preview)

        self._controls_scroll = QScrollArea(self)
        self._controls_scroll.setObjectName("GlowControlsScroll")
        self._controls_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._controls_scroll.setWidgetResizable(True)
        self._controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        controls = QWidget(self._controls_scroll)
        controls.setObjectName("GlowControls")
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 5, 0)
        controls_layout.setSpacing(9)

        structure, structure_layout = self._section("Структура", controls)
        self._blend_mode = self._combo(GLOW_BLEND_MODES, structure)
        structure_layout.addWidget(self._combo_row("Режим змішування", self._blend_mode, structure))
        opacity_row, self._opacity_slider = self._percent_slider("Непрозорість", "opacity", structure)
        noise_row, self._noise_slider = self._percent_slider("Шум", "noise", structure)
        structure_layout.addWidget(opacity_row)
        structure_layout.addWidget(noise_row)

        self._fill_type = self._combo(GLOW_FILL_TYPES, structure)
        structure_layout.addWidget(self._combo_row("Заповнення", self._fill_type, structure))

        self._color_button = QPushButton(structure)
        self._color_button.setObjectName("GlowColorButton")
        self._color_button.clicked.connect(self._pick_color)
        self._gradient_button = GradientPreviewButton(structure)
        self._gradient_button.setObjectName("GlowGradientButton")
        self._gradient_button.setToolTip("Відкрити Gradient Picker світіння")
        self._gradient_button.clicked.connect(self._open_gradient_picker)
        structure_layout.addWidget(self._color_button)
        structure_layout.addWidget(self._gradient_button)
        controls_layout.addWidget(structure)

        elements, elements_layout = self._section("Елементи", controls)
        self._technique = self._combo(GLOW_TECHNIQUES, elements)
        elements_layout.addWidget(self._combo_row("Техніка", self._technique, elements))

        self._source: QComboBox | None = None
        if self._kind == LayerStyleKind.INNER_GLOW:
            self._source = self._combo(GLOW_SOURCES, elements)
            elements_layout.addWidget(self._combo_row("Джерело", self._source, elements))
            amount_row, self._choke_slider = self._percent_slider("Стиснення", "choke", elements)
            self._spread_slider: QSlider | None = None
        else:
            amount_row, self._spread_slider = self._percent_slider("Поширення", "spread", elements)
            self._choke_slider = None
        elements_layout.addWidget(amount_row)

        size_row, self._size_slider = self._size_control(elements)
        elements_layout.addWidget(size_row)
        controls_layout.addWidget(elements)

        quality, quality_layout = self._section("Якість", controls)
        self._contour = QComboBox(quality)
        for label, preset_id, _payload in GLOW_CONTOUR_PRESETS:
            self._contour.addItem(label, preset_id)
        self._contour.addItem("Користувацький", "custom")
        quality_layout.addWidget(self._combo_row("Контур", self._contour, quality))

        self._contour_preview = GlowContourPreview(quality)
        quality_layout.addWidget(self._contour_preview)
        self._anti_aliased = QCheckBox("Згладжувати переходи контуру", quality)
        self._anti_alias = self._anti_aliased  # Compatibility for older UI callers/tests.
        quality_layout.addWidget(self._anti_aliased)

        range_row, self._range_slider = self._percent_slider("Діапазон", "range", quality, minimum=1)
        self._jitter_row, self._jitter_slider = self._percent_slider("Тремтіння градієнта", "jitter", quality)
        quality_layout.addWidget(range_row)
        quality_layout.addWidget(self._jitter_row)
        controls_layout.addWidget(quality)
        controls_layout.addStretch(1)

        self._controls_scroll.setWidget(controls)
        root.addWidget(self._controls_scroll, 1)

        self._connect_controls()
        self._sync_controls()
        self._updating = False

    def sync_style(self, style: LayerStyle) -> None:
        if style.kind != self._kind or self._picker_is_open():
            return
        next_settings = normalize_glow_settings(self._kind, style.settings)
        if next_settings == self._settings:
            return
        self._updating = True
        self._settings = next_settings
        self._gradient = gradient_from_settings(self._settings)
        self._sync_controls()
        self._updating = False
        self._preview.set_settings(self._settings)

    def _section(self, title: str, parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
        section = QFrame(parent)
        section.setObjectName("GlowControlGroup")
        layout = QVBoxLayout(section)
        layout.setContentsMargins(10, 8, 10, 9)
        layout.setSpacing(7)
        label = QLabel(title, section)
        label.setObjectName("GlowControlGroupTitle")
        layout.addWidget(label)
        return section, layout

    def _combo(self, choices: tuple[tuple[str, str], ...], parent: QWidget) -> QComboBox:
        combo = QComboBox(parent)
        for label, value in choices:
            combo.addItem(label, value)
        return combo

    def _combo_row(self, label: str, combo: QComboBox, parent: QWidget) -> QWidget:
        row = QWidget(parent)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(QLabel(label, row))
        layout.addWidget(combo, 1)
        return row

    def _percent_slider(
        self,
        label: str,
        key: str,
        parent: QWidget,
        minimum: int = 0,
    ) -> tuple[QWidget, QSlider]:
        row = QWidget(parent)
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(QLabel(label, row))
        header.addStretch(1)
        value = QLabel("", row)
        value.setObjectName("LayerPropertiesValue")
        self._value_labels[key] = value
        header.addWidget(value)
        slider = JumpSlider(Qt.Orientation.Horizontal, row)
        slider.setRange(minimum, 100)
        layout.addLayout(header)
        layout.addWidget(slider)
        return row, slider

    def _size_control(self, parent: QWidget) -> tuple[QWidget, QSlider]:
        row = QWidget(parent)
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(QLabel("Розмір", row))
        header.addStretch(1)
        value = QLabel("", row)
        value.setObjectName("LayerPropertiesValue")
        self._value_labels["size"] = value
        header.addWidget(value)
        slider = JumpSlider(Qt.Orientation.Horizontal, row)
        slider.setRange(0, GLOW_SIZE_SLIDER_MAX)
        layout.addLayout(header)
        layout.addWidget(slider)
        return row, slider

    def _connect_controls(self) -> None:
        self._blend_mode.currentIndexChanged.connect(
            lambda _index: self._set_choice("blend_mode", self._blend_mode)
        )
        self._technique.currentIndexChanged.connect(
            lambda _index: self._set_choice("technique", self._technique)
        )
        self._fill_type.currentIndexChanged.connect(self._on_fill_type_changed)
        if self._source is not None:
            self._source.currentIndexChanged.connect(lambda _index: self._set_choice("source", self._source))
        self._contour.currentIndexChanged.connect(self._on_contour_preset_changed)
        self._anti_aliased.toggled.connect(lambda checked: self._set_setting("anti_aliased", bool(checked)))

        self._connect_slider(self._opacity_slider, lambda value: self._set_setting("opacity", value))
        self._connect_slider(self._noise_slider, lambda value: self._set_setting("noise", value))
        self._connect_slider(self._range_slider, lambda value: self._set_setting("range", value))
        self._connect_slider(self._jitter_slider, lambda value: self._set_setting("jitter", value))
        if self._spread_slider is not None:
            self._connect_slider(self._spread_slider, lambda value: self._set_setting("spread", value))
        if self._choke_slider is not None:
            self._connect_slider(self._choke_slider, lambda value: self._set_setting("choke", value))
        self._connect_slider(
            self._size_slider,
            lambda value: self._set_setting("size", self._slider_to_size(value)),
        )

    def _connect_slider(self, slider: QSlider, callback) -> None:
        slider.sliderPressed.connect(self._begin_slider_drag)
        slider.valueChanged.connect(callback)
        slider.sliderReleased.connect(self._finish_slider_drag)

    def _set_choice(self, key: str, combo: QComboBox) -> None:
        self._set_setting(key, str(combo.currentData()))

    def _on_fill_type_changed(self) -> None:
        if self._updating:
            return
        self._settings["fill_type"] = str(self._fill_type.currentData())
        self._sync_fill_visibility()
        self._emit_settings()

    def _on_contour_preset_changed(self) -> None:
        if self._updating:
            return
        preset = contour_for_preset(str(self._contour.currentData()))
        if preset is None:
            return
        self._settings["contour"] = preset
        self._contour_preview.set_contour(preset)
        self._emit_settings()

    def _set_setting(self, key: str, value: object) -> None:
        if self._updating or self._settings.get(key) == value:
            return
        self._settings[key] = value
        self._emit_settings()

    def _emit_settings(self, immediate: bool = False) -> None:
        self._sync_labels()
        self._preview.set_settings(self._settings)
        if immediate:
            self._emit_timer.stop()
            self._emit_settings_now()
            return
        if not self._emit_timer.isActive():
            delay = GLOW_DRAG_UPDATE_THROTTLE_MS if self._dragging_slider else GLOW_UPDATE_THROTTLE_MS
            self._emit_timer.start(delay)

    def _emit_settings_now(self) -> None:
        self.settings_changed.emit(deepcopy(self._settings))

    def _begin_slider_drag(self) -> None:
        self._dragging_slider = True

    def _finish_slider_drag(self) -> None:
        self._dragging_slider = False
        self._emit_settings(immediate=True)

    def _sync_controls(self) -> None:
        self._set_combo(self._blend_mode, str(self._settings["blend_mode"]))
        self._set_combo(self._technique, str(self._settings["technique"]))
        self._set_combo(self._fill_type, str(self._settings["fill_type"]))
        if self._source is not None:
            self._set_combo(self._source, str(self._settings["source"]))

        self._opacity_slider.setValue(int(self._settings["opacity"]))
        self._noise_slider.setValue(int(self._settings["noise"]))
        self._range_slider.setValue(int(self._settings["range"]))
        self._jitter_slider.setValue(int(self._settings["jitter"]))
        if self._spread_slider is not None:
            self._spread_slider.setValue(int(self._settings["spread"]))
        if self._choke_slider is not None:
            self._choke_slider.setValue(int(self._settings["choke"]))
        self._size_slider.setValue(self._size_to_slider(float(self._settings["size"])))
        self._anti_aliased.setChecked(bool(self._settings["anti_aliased"]))

        preset_id = contour_preset_id(self._settings["contour"]) or "custom"
        self._set_combo(self._contour, preset_id)
        self._contour_preview.set_contour(self._settings["contour"])
        self._gradient_button.set_gradient(self._gradient)
        self._sync_labels()
        self._sync_fill_visibility()

    def _set_combo(self, combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    def _sync_labels(self) -> None:
        for key in ("opacity", "noise", "range", "jitter", "spread", "choke"):
            label = self._value_labels.get(key)
            if label is not None and key in self._settings:
                label.setText(f"{int(self._settings[key])}%")
        size = float(self._settings["size"])
        self._value_labels["size"].setText(f"{size:g} px")

        color = QColor(str(self._settings["color"]))
        if not color.isValid():
            color = QColor("#36c28f")
        self._color_button.setText(color.name())
        self._color_button.setStyleSheet(
            f"background: {color.name()}; color: #f4f7f9; border: 1px solid #44505c; border-radius: 5px;"
        )

    def _sync_fill_visibility(self) -> None:
        gradient = str(self._settings["fill_type"]) == "gradient"
        self._color_button.setVisible(not gradient)
        self._gradient_button.setVisible(gradient)
        self._jitter_row.setVisible(gradient)

    def _pick_color(self) -> None:
        if self._color_dialog is not None and self._color_dialog.isVisible():
            self._color_dialog.raise_()
            self._color_dialog.activateWindow()
            return
        active = GradientColorPickerDialog.active_dialog()
        if active is not None:
            active.raise_()
            active.activateWindow()
            return

        dialog = GradientColorPickerDialog(QColor(str(self._settings["color"])), self.window())
        dialog.preview_changed.connect(lambda color: self._set_solid_color(color, immediate=False))
        dialog.saved.connect(lambda color: self._set_solid_color(color, immediate=True))
        dialog.canceled.connect(lambda color: self._set_solid_color(color, immediate=True))
        dialog.finished.connect(lambda _result: self._clear_color_dialog())
        self._color_dialog = dialog
        self._place_color_dialog(dialog)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _open_gradient_picker(self) -> None:
        if self._gradient_dialog is not None and self._gradient_dialog.isVisible():
            self._gradient_dialog.raise_()
            self._gradient_dialog.activateWindow()
            return
        active = GradientPickerDialog.active_dialog()
        if active is not None:
            active.raise_()
            active.activateWindow()
            return

        dialog = GradientPickerDialog(self._gradient, self.window(), spatial_controls=False)
        dialog.preview_changed.connect(lambda gradient: self._set_gradient(gradient, immediate=False))
        dialog.saved.connect(lambda gradient: self._set_gradient(gradient, immediate=True))
        dialog.canceled.connect(lambda gradient: self._set_gradient(gradient, immediate=True))
        dialog.finished.connect(lambda _result: self._clear_gradient_dialog())
        self._gradient_dialog = dialog

        parent_window = self.window()
        if parent_window is not None:
            parent_geometry = parent_window.geometry()
            dialog.resize(
                min(max(520, int(parent_geometry.width() * 0.42)), int(parent_geometry.width() * 0.8)),
                min(max(390, int(parent_geometry.height() * 0.54)), int(parent_geometry.height() * 0.8)),
            )
            dialog.move(dialog.clamped_window_pos(parent_geometry.topLeft() + QPoint(24, 24)))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _set_solid_color(self, color: QColor, immediate: bool) -> None:
        if not color.isValid():
            return
        self._settings["fill_type"] = "solid"
        self._settings["color"] = color.name(QColor.NameFormat.HexRgb)
        self._updating = True
        self._set_combo(self._fill_type, "solid")
        self._updating = False
        self._sync_fill_visibility()
        self._emit_settings(immediate=immediate)

    def _set_gradient(self, gradient: GradientValue, immediate: bool) -> None:
        self._gradient = gradient.copy()
        self._settings["fill_type"] = "gradient"
        self._settings["gradient"] = self._gradient.to_dict()
        self._updating = True
        self._set_combo(self._fill_type, "gradient")
        self._updating = False
        self._gradient_button.set_gradient(self._gradient)
        self._sync_fill_visibility()
        self._emit_settings(immediate=immediate)

    def _picker_is_open(self) -> bool:
        return bool(
            self._gradient_dialog is not None
            and self._gradient_dialog.isVisible()
            or self._color_dialog is not None
            and self._color_dialog.isVisible()
        )

    def _clear_gradient_dialog(self) -> None:
        self._gradient_dialog = None

    def _clear_color_dialog(self) -> None:
        self._color_dialog = None

    def _place_color_dialog(self, dialog: GradientColorPickerDialog) -> None:
        parent_window = self.window()
        if parent_window is None:
            return
        parent_geometry = parent_window.geometry()
        dialog.resize(
            min(max(460, int(parent_geometry.width() * 0.34)), int(parent_geometry.width() * 0.7)),
            min(max(360, int(parent_geometry.height() * 0.5)), int(parent_geometry.height() * 0.75)),
        )
        dialog.move(parent_geometry.topLeft() + QPoint(28, 28))

    def _size_to_slider(self, size: float) -> int:
        capped = max(0.0, min(GLOW_SIZE_UI_MAX, size))
        if capped <= 0.0:
            return 0
        return round(log1p(capped) / log1p(GLOW_SIZE_UI_MAX) * GLOW_SIZE_SLIDER_MAX)

    def _slider_to_size(self, slider_value: int) -> float:
        if slider_value <= 0:
            return 0.0
        value = expm1(slider_value / GLOW_SIZE_SLIDER_MAX * log1p(GLOW_SIZE_UI_MAX))
        return round(max(0.0, min(GLOW_SIZE_UI_MAX, value)), 1)


class GlowContourPreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GlowContourPreview")
        self.setFixedHeight(54)
        self._contour = normalize_glow_contour(None)

    def set_contour(self, contour: object) -> None:
        self._contour = normalize_glow_contour(contour)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#10151a"))
        graph = QRectF(self.rect()).adjusted(8.0, 7.0, -8.0, -7.0)
        painter.setPen(QPen(QColor("#26313a"), 1.0))
        for fraction in (0.25, 0.5, 0.75):
            x = graph.left() + graph.width() * fraction
            y = graph.top() + graph.height() * fraction
            painter.drawLine(QLineF(x, graph.top(), x, graph.bottom()))
            painter.drawLine(QLineF(graph.left(), y, graph.right(), y))

        points = self._contour.get("points", [])
        path = QPainterPath()
        for index, point in enumerate(points):
            x = graph.left() + graph.width() * float(point["x"])
            y = graph.bottom() - graph.height() * float(point["y"])
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        painter.setPen(QPen(QColor("#36c28f"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)
        painter.end()


class GlowPreview(QWidget):
    def __init__(self, kind: LayerStyleKind, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GlowPreview")
        self._kind = kind
        self._settings = normalize_glow_settings(kind, {})
        self._renderer = GlowRenderer() if GlowRenderer is not None else None
        self._render_key: str | None = None
        self._render = None
        self._render_failed = False

    def set_settings(self, settings: dict[str, object]) -> None:
        self._settings = normalize_glow_settings(self._kind, settings)
        self._render_key = None
        self._render_failed = False
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#11161b"))
        painter.fillRect(0, 0, self.width() // 2, self.height(), QColor("#232a31"))

        source, output_scale = self._source_alpha()
        content = self._colored_content(source)
        render = self._glow_render(source, output_scale)
        if render is None:
            target = QRectF(0.0, 0.0, float(source.width()), float(source.height()))
            self._place_preview(painter, target, lambda: painter.drawImage(target, content))
            painter.setPen(QColor("#8f9ba8"))
            painter.drawText(
                self.rect().adjusted(8, 4, -8, -4),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                "preview renderer unavailable",
            )
            painter.end()
            return

        source_rect = QRectF(0.0, 0.0, float(source.width()), float(source.height()))
        if isinstance(render, QImage):
            image = render
            bounds = source_rect
        else:
            image = getattr(render, "image", QImage())
            bounds = getattr(render, "bounds", QRectF())
        if not isinstance(image, QImage) or image.isNull() or not isinstance(bounds, QRectF):
            painter.drawImage(QPoint(18, 18), content)
            painter.end()
            return

        union = source_rect.united(bounds)

        def paint_effect() -> None:
            blend_mode = _composition_mode(str(self._settings.get("blend_mode", "screen")))
            if self._kind == LayerStyleKind.OUTER_GLOW:
                painter.setCompositionMode(blend_mode)
                painter.drawImage(bounds, image)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                painter.drawImage(source_rect, content)
            else:
                painter.drawImage(source_rect, content)
                painter.setCompositionMode(blend_mode)
                painter.drawImage(bounds, image)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        self._place_preview(painter, union, paint_effect)
        painter.end()

    def _glow_render(self, source: QImage, output_scale: float):
        if self._renderer is None or self._render_failed:
            return None
        key = repr((self._kind.value, self._settings))
        if self._render_key == key:
            return self._render
        style = LayerStyle(
            self._kind,
            enabled=True,
            settings=deepcopy(self._settings),
            id="glow-preview",
        )
        try:
            self._render = self._renderer.render(
                source,
                style,
                output_scale=output_scale,
                seed=0,
            )
        except (AttributeError, RuntimeError, TypeError, ValueError):
            self._render = None
            self._render_failed = True
        self._render_key = key
        return self._render

    def _place_preview(self, painter: QPainter, bounds: QRectF, paint) -> None:
        available = QRectF(self.rect()).adjusted(16.0, 9.0, -16.0, -9.0)
        scale = min(
            available.width() / max(1.0, bounds.width()),
            available.height() / max(1.0, bounds.height()),
        )
        painter.save()
        painter.translate(available.center())
        painter.scale(scale, scale)
        painter.translate(-bounds.center())
        paint()
        painter.restore()

    def _source_alpha(self) -> tuple[QImage, float]:
        logical_padding = (
            ceil(glow_padding(self._settings))
            if self._kind == LayerStyleKind.OUTER_GLOW
            else 0
        )
        logical_width = 176 + logical_padding * 2
        logical_height = 60 + logical_padding * 2
        # A 500 px glow should remain representative without allocating a
        # megapixel preview on every slider move. Rasterize the entire logical
        # preview uniformly into this small working budget instead of clipping.
        output_scale = min(
            1.0,
            320.0 / max(1, logical_width),
            180.0 / max(1, logical_height),
        )
        source = QImage(
            max(1, ceil(logical_width * output_scale)),
            max(1, ceil(logical_height * output_scale)),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        source.fill(Qt.GlobalColor.transparent)
        painter = QPainter(source)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(output_scale, output_scale)
        painter.translate(logical_padding, logical_padding)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        text = QPainterPath()
        text.addText(8, 47, QFont("Segoe UI", 40, QFont.Weight.Bold), "Aa")
        painter.drawPath(text)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#ffffff"), 9.0))
        painter.drawEllipse(QRectF(125, 13, 38, 38))
        painter.end()
        return source, output_scale

    def _colored_content(self, source: QImage) -> QImage:
        content = QImage(source.size(), QImage.Format.Format_ARGB32_Premultiplied)
        content.fill(QColor("#7f8a96"))
        painter = QPainter(content)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, source)
        painter.end()
        return content


def _composition_mode(value: str) -> QPainter.CompositionMode:
    return {
        "multiply": QPainter.CompositionMode.CompositionMode_Multiply,
        "screen": QPainter.CompositionMode.CompositionMode_Screen,
        "overlay": QPainter.CompositionMode.CompositionMode_Overlay,
        "color_dodge": QPainter.CompositionMode.CompositionMode_ColorDodge,
        "linear_dodge": QPainter.CompositionMode.CompositionMode_Plus,
    }.get(value, QPainter.CompositionMode.CompositionMode_SourceOver)
