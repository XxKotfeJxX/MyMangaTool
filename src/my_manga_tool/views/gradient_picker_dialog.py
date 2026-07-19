from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizeGrip,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..models.gradient import (
    GradientColorSpace,
    GradientInterpolationCurve,
    MAX_GRADIENT_STOPS,
    GradientColorStop,
    GradientMidpoint,
    GradientOpacityStop,
    GradientType,
    GradientValue,
)
from ..services.gradient_renderer import GradientRenderer
from .widgets.angle_control import AngleControl
from .widgets.color_picker_dialog import GradientColorPickerDialog
from .widgets.gradient_picker_controls import (
    ActiveMidpoint,
    ActiveStop,
    GradientLargePreview,
    GradientStopBar,
    JumpSlider,
)


PICKER_PREVIEW_THROTTLE_MS = 16


class GradientPickerDialog(QDialog):
    preview_changed = Signal(object)
    saved = Signal(object)
    canceled = Signal(object)
    _active_dialog: "GradientPickerDialog | None" = None

    def __init__(
        self,
        gradient: GradientValue,
        parent: QWidget | None = None,
        *,
        spatial_controls: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("GradientPickerDialog")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumSize(520, 430)
        self.resize(680, 500)

        self._renderer = GradientRenderer()
        self._spatial_controls = spatial_controls
        self._original = gradient.copy()
        self._draft = gradient.copy()
        self._history: list[GradientValue] = [self._draft.copy()]
        self._history_index = 0
        self._active = ActiveStop("color", self._draft.color_stops[0].id)
        self._active_midpoint: ActiveMidpoint | None = None
        self._sampled_color: str | None = None
        self._sampled_opacity: float | None = None
        self._drag_origin: QPoint | None = None
        self._saving = False
        self._cancel_emitted = False
        self._continuous_change = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._emit_preview)

        title = QLabel("Редактор градієнта" if spatial_controls else "Редактор градієнта світіння", self)
        title.setObjectName("GradientPickerTitle")
        reset = QPushButton("Скинути", self)
        reset.setObjectName("GradientResetButton")
        reset.clicked.connect(self._reset_gradient)
        close = QToolButton(self)
        close.setObjectName("GradientPickerCloseButton")
        close.setText("x")
        close.setFixedSize(28, 26)
        close.clicked.connect(self.reject)

        self._title_bar = QFrame(self)
        self._title_bar.setObjectName("GradientPickerTitleBar")
        self._title_bar.installEventFilter(self)
        title_layout = QHBoxLayout(self._title_bar)
        title_layout.setContentsMargins(12, 5, 8, 5)
        title_layout.addWidget(title, 1)
        title_layout.addWidget(reset)
        title_layout.addWidget(close)

        self._preview = GradientLargePreview(self)
        self._preview.set_gradient(self._draft)

        self._bar = GradientStopBar(self)
        self._bar.set_gradient(self._draft)
        self._bar.set_active(self._active)
        self._bar.stop_selected.connect(self._select_stop)
        self._bar.stop_activated.connect(self._activate_stop)
        self._bar.stop_added.connect(self._add_stop)
        self._bar.stop_moved.connect(self._move_stop)
        self._bar.midpoint_selected.connect(self._select_midpoint)
        self._bar.midpoint_moved.connect(self._move_midpoint)
        self._bar.sample_requested.connect(self._sample_gradient_value)
        self._bar.drag_started.connect(self._begin_continuous_change)
        self._bar.drag_finished.connect(self._finish_continuous_change)

        self._type_combo = QComboBox(self)
        self._type_combo.addItem("Лінійний", GradientType.LINEAR.value)
        self._type_combo.addItem("Радіальний", GradientType.RADIAL.value)
        self._type_combo.addItem("Конічний", GradientType.CONIC.value)
        self._type_combo.addItem("Кутовий", GradientType.ANGULAR.value)
        self._type_combo.currentIndexChanged.connect(self._on_type_changed)

        self._angle = QDoubleSpinBox(self)
        self._angle.setRange(0.0, 359.0)
        self._angle.setDecimals(1)
        self._angle.setSuffix("°")
        self._angle.valueChanged.connect(self._on_angle_changed)
        self._angle_control = AngleControl(self)
        self._angle_control.angle_changed.connect(self._on_angle_control_changed)
        self._angle_control.drag_started.connect(self._begin_continuous_change)
        self._angle_control.drag_finished.connect(self._finish_continuous_change)

        self._reverse = QPushButton("Розвернути", self)
        self._reverse.clicked.connect(self._reverse_gradient)

        self._curve = QComboBox(self)
        self._curve.addItem("Linear", GradientInterpolationCurve.LINEAR.value)
        self._curve.addItem("Smooth", GradientInterpolationCurve.SMOOTH.value)
        self._curve.addItem("Ease In", GradientInterpolationCurve.EASE_IN.value)
        self._curve.addItem("Ease Out", GradientInterpolationCurve.EASE_OUT.value)
        self._curve.currentIndexChanged.connect(self._on_curve_changed)

        self._color_space = QComboBox(self)
        self._color_space.addItem("sRGB", GradientColorSpace.SRGB.value)
        self._color_space.addItem("Linear RGB", GradientColorSpace.LINEAR_RGB.value)
        self._color_space.addItem("OKLab", GradientColorSpace.OKLAB.value)
        self._color_space.currentIndexChanged.connect(self._on_color_space_changed)

        self._smooth = QCheckBox("Плавні переходи", self)
        self._smooth.stateChanged.connect(self._on_smooth_changed)

        if not spatial_controls:
            self._preview.hide()
            self._type_combo.hide()
            self._angle.hide()
            self._angle_control.hide()

        self._position = QDoubleSpinBox(self)
        self._position.setRange(0.0, 100.0)
        self._position.setDecimals(1)
        self._position.setSuffix("%")
        self._position.valueChanged.connect(self._on_position_changed)

        self._color_button = QPushButton(self)
        self._color_button.setObjectName("GradientColorButton")
        self._color_button.clicked.connect(self._pick_color)

        self._opacity_slider = JumpSlider(Qt.Orientation.Horizontal, self)
        self._opacity_slider.setObjectName("GradientOpacitySlider")
        self._opacity_slider.setRange(0, 100)
        self._opacity_slider.sliderPressed.connect(self._begin_continuous_change)
        self._opacity_slider.sliderReleased.connect(self._finish_continuous_change)
        self._opacity_slider.valueChanged.connect(self._on_opacity_changed)
        self._opacity_spin = QSpinBox(self)
        self._opacity_spin.setRange(0, 100)
        self._opacity_spin.setSuffix("%")
        self._opacity_spin.valueChanged.connect(self._on_opacity_spin_changed)

        self._opacity_value = QLabel("", self)
        self._opacity_value.setObjectName("GradientValueLabel")
        self._sample_buffer = QLabel("", self)
        self._sample_buffer.setObjectName("GradientSampleBuffer")

        save = QPushButton("Зберегти", self)
        save.setObjectName("GradientSaveButton")
        save.clicked.connect(self.accept)
        cancel = QPushButton("Скасувати", self)
        cancel.clicked.connect(self.reject)

        body = QFrame(self)
        body.setObjectName("GradientPickerBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(14, 14, 14, 12)
        body_layout.setSpacing(12)
        if spatial_controls:
            body_layout.addWidget(self._preview)
        body_layout.addWidget(self._bar)

        top_controls = QHBoxLayout()
        if spatial_controls:
            top_controls.addWidget(QLabel("Тип", body))
            top_controls.addWidget(self._type_combo, 1)
            top_controls.addWidget(self._angle_control)
            top_controls.addWidget(QLabel("Кут", body))
            top_controls.addWidget(self._angle)
        else:
            top_controls.addWidget(QLabel("Напрямок градієнта визначається інтенсивністю світіння", body))
            top_controls.addStretch(1)
        top_controls.addWidget(self._reverse)
        body_layout.addLayout(top_controls)

        edit_controls = QHBoxLayout()
        edit_controls.addWidget(QLabel("Позиція", body))
        edit_controls.addWidget(self._position)
        edit_controls.addWidget(self._color_button, 1)
        edit_controls.addWidget(self._opacity_slider, 1)
        edit_controls.addWidget(self._opacity_spin)
        edit_controls.addWidget(self._opacity_value)
        body_layout.addLayout(edit_controls)

        extra_controls = QHBoxLayout()
        extra_controls.addWidget(QLabel("Перехід", body))
        extra_controls.addWidget(self._curve, 1)
        extra_controls.addWidget(QLabel("Простір", body))
        extra_controls.addWidget(self._color_space, 1)
        extra_controls.addWidget(self._smooth)
        body_layout.addLayout(extra_controls)
        body_layout.addWidget(self._sample_buffer)

        footer = QFrame(self)
        footer.setObjectName("GradientPickerFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(10, 6, 8, 6)
        footer_layout.addStretch(1)
        footer_layout.addWidget(cancel)
        footer_layout.addWidget(save)
        footer_layout.addWidget(QSizeGrip(self))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._title_bar)
        root.addWidget(body, 1)
        root.addWidget(footer)

        self._add_shortcut(QKeySequence.StandardKey.Undo, self._undo)
        self._add_shortcut(QKeySequence.StandardKey.Redo, self._redo)
        self._add_shortcut(QKeySequence("Ctrl+Shift+Z"), self._redo)
        self._add_shortcut(QKeySequence("Ctrl+Y"), self._redo)

        self._sync_controls()
        self._emit_preview()

    @classmethod
    def active_dialog(cls) -> "GradientPickerDialog | None":
        if cls._active_dialog is not None and cls._active_dialog.isVisible():
            return cls._active_dialog
        return None

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override.
        GradientPickerDialog._active_dialog = self
        super().showEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().resizeEvent(event)
        self.move(self.clamped_window_pos(self.pos()))

    def accept(self) -> None:  # noqa: N802 - Qt override.
        self._saving = True
        self._flush_preview()
        self.saved.emit(self._draft.copy())
        super().accept()

    def reject(self) -> None:  # noqa: N802 - Qt override.
        self._emit_cancel_once()
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if not self._saving:
            self._emit_cancel_once()
        if GradientPickerDialog._active_dialog is self:
            GradientPickerDialog._active_dialog = None
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.key() == Qt.Key.Key_Delete:
            self._delete_active_stop()
            event.accept()
            return
        if event.key() in {Qt.Key.Key_Left, Qt.Key.Key_Right}:
            step = 10.0 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
            if event.key() == Qt.Key.Key_Left:
                step = -step
            if self._active_midpoint is not None:
                self._nudge_active_midpoint(step)
            else:
                self._nudge_active_stop(step)
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched: object, event) -> bool:  # noqa: N802 - Qt override.
        if watched is self._title_bar:
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return True
            if event.type() == QEvent.Type.MouseMove and self._drag_origin is not None:
                self.move(self.clamped_window_pos(event.globalPosition().toPoint() - self._drag_origin))
                event.accept()
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._drag_origin = None
        return super().eventFilter(watched, event)

    def _select_stop(self, kind: str, stop_id: str) -> None:
        self._active = ActiveStop(kind, stop_id)
        self._active_midpoint = None
        self._bar.set_active(self._active)
        self._bar.set_active_midpoint(None)
        self._sync_controls()

    def _select_midpoint(self, kind: str, left_stop_id: str, right_stop_id: str) -> None:
        self._active_midpoint = ActiveMidpoint(kind, left_stop_id, right_stop_id)
        self._bar.set_active_midpoint(self._active_midpoint)

    def _activate_stop(self, kind: str, stop_id: str) -> None:
        self._select_stop(kind, stop_id)
        if kind == "color":
            self._pick_color()

    def _add_stop(self, kind: str, position: float) -> None:
        if kind == "color":
            if len(self._draft.color_stops) >= MAX_GRADIENT_STOPS:
                return
            color = self._sampled_color or self._renderer.sample_color(self._draft, position).name(
                QColor.NameFormat.HexRgb
            )
            self._sampled_color = None
            stop = GradientColorStop(position, color)
            self._draft.color_stops.append(stop)
        else:
            if len(self._draft.opacity_stops) >= MAX_GRADIENT_STOPS:
                return
            opacity = self._sampled_opacity
            self._sampled_opacity = None
            stop = GradientOpacityStop(
                position,
                self._renderer.sample_opacity(self._draft, position) if opacity is None else opacity,
            )
            self._draft.opacity_stops.append(stop)
        self._active = ActiveStop(kind, stop.id)
        self._normalize_and_update(record_history=True)
        self._sync_sample_buffer()

    def _move_stop(self, kind: str, stop_id: str, position: float) -> None:
        stop = self._find_stop(kind, stop_id)
        if stop is None:
            return
        stop.position = max(0.0, min(100.0, position))
        self._normalize_and_update(record_history=False)

    def _move_midpoint(self, kind: str, left_stop_id: str, right_stop_id: str, position: float) -> None:
        midpoint = self._find_midpoint(kind, left_stop_id, right_stop_id)
        if midpoint is None:
            return
        self._active_midpoint = ActiveMidpoint(kind, left_stop_id, right_stop_id)
        midpoint.position = max(1.0, min(99.0, position))
        self._normalize_and_update(record_history=False)

    def _on_type_changed(self) -> None:
        self._draft.gradient_type = GradientType(str(self._type_combo.currentData()))
        self._normalize_and_update(record_history=True)

    def _on_angle_changed(self) -> None:
        self._draft.angle = self._angle.value()
        self._normalize_and_update(record_history=True)

    def _on_angle_control_changed(self, angle: float) -> None:
        self._draft.angle = angle
        self._normalize_and_update(record_history=not self._continuous_change)

    def _on_curve_changed(self) -> None:
        self._draft.interpolation_curve = GradientInterpolationCurve(str(self._curve.currentData()))
        self._normalize_and_update(record_history=True)

    def _on_color_space_changed(self) -> None:
        self._draft.color_space = GradientColorSpace(str(self._color_space.currentData()))
        self._normalize_and_update(record_history=True)

    def _on_smooth_changed(self) -> None:
        self._draft.smooth_transitions = self._smooth.isChecked()
        self._normalize_and_update(record_history=True)

    def _on_position_changed(self) -> None:
        stop = self._find_stop(self._active.kind, self._active.stop_id)
        if stop is None:
            return
        stop.position = self._position.value()
        self._normalize_and_update(record_history=True)

    def _on_opacity_changed(self) -> None:
        if self._active.kind != "opacity":
            return
        stop = self._find_stop("opacity", self._active.stop_id)
        if stop is None:
            return
        stop.opacity = float(self._opacity_slider.value())
        self._normalize_and_update(record_history=not self._continuous_change)

    def _on_opacity_spin_changed(self) -> None:
        if self._active.kind != "opacity":
            return
        stop = self._find_stop("opacity", self._active.stop_id)
        if stop is None:
            return
        stop.opacity = float(self._opacity_spin.value())
        self._normalize_and_update(record_history=True)

    def _pick_color(self) -> None:
        if self._active.kind != "color":
            return
        stop = self._find_stop("color", self._active.stop_id)
        if stop is None:
            return
        dialog = GradientColorPickerDialog(QColor(stop.color), self)
        dialog.preview_changed.connect(
            lambda color, stop_id=stop.id: self._set_color_stop(stop_id, QColor(color), record_history=False)
        )
        dialog.saved.connect(
            lambda color, stop_id=stop.id: self._set_color_stop(stop_id, QColor(color), record_history=True)
        )
        dialog.canceled.connect(
            lambda color, stop_id=stop.id: self._set_color_stop(stop_id, QColor(color), record_history=False)
        )
        dialog.exec()

    def _reverse_gradient(self) -> None:
        self._draft.color_midpoints = [
            GradientMidpoint(midpoint.right_stop_id, midpoint.left_stop_id, 100.0 - midpoint.position)
            for midpoint in self._draft.color_midpoints
        ]
        self._draft.opacity_midpoints = [
            GradientMidpoint(midpoint.right_stop_id, midpoint.left_stop_id, 100.0 - midpoint.position)
            for midpoint in self._draft.opacity_midpoints
        ]
        for stop in self._draft.color_stops:
            stop.position = 100.0 - stop.position
        for stop in self._draft.opacity_stops:
            stop.position = 100.0 - stop.position
        self._draft.reverse = False
        self._normalize_and_update(record_history=True)

    def _delete_active_stop(self) -> None:
        stops = self._draft.color_stops if self._active.kind == "color" else self._draft.opacity_stops
        if len(stops) <= 2:
            active_index = next(
                (index for index, stop in enumerate(stops) if stop.id == self._active.stop_id),
                0,
            )
            stop = stops[active_index]
            other = stops[1 - active_index]
            stop.position = 100.0 if stop.position >= other.position else 0.0
            self._normalize_and_update(record_history=True)
            return

        if self._active.kind == "color":
            self._draft.color_stops = [
                stop for stop in self._draft.color_stops if stop.id != self._active.stop_id
            ]
            self._active = ActiveStop("color", self._draft.color_stops[0].id)
        else:
            self._draft.opacity_stops = [
                stop for stop in self._draft.opacity_stops if stop.id != self._active.stop_id
            ]
            self._active = ActiveStop("opacity", self._draft.opacity_stops[0].id)
        self._normalize_and_update(record_history=True)

    def _find_stop(self, kind: str, stop_id: str):
        stops = self._draft.color_stops if kind == "color" else self._draft.opacity_stops
        return next((stop for stop in stops if stop.id == stop_id), None)

    def _set_color_stop(self, stop_id: str, color: QColor, record_history: bool) -> None:
        stop = self._find_stop("color", stop_id)
        if stop is None or not color.isValid():
            return
        stop.color = color.name(QColor.NameFormat.HexRgb)
        self._normalize_and_update(record_history=record_history)

    def _find_midpoint(self, kind: str, left_stop_id: str, right_stop_id: str) -> GradientMidpoint | None:
        midpoints = self._draft.color_midpoints if kind == "color" else self._draft.opacity_midpoints
        return next(
            (
                midpoint
                for midpoint in midpoints
                if midpoint.left_stop_id == left_stop_id and midpoint.right_stop_id == right_stop_id
            ),
            None,
        )

    def _nudge_active_stop(self, delta: float) -> None:
        stop = self._find_stop(self._active.kind, self._active.stop_id)
        if stop is None:
            return
        stop.position = max(0.0, min(100.0, stop.position + delta))
        self._normalize_and_update(record_history=True)

    def _nudge_active_midpoint(self, delta: float) -> None:
        if self._active_midpoint is None:
            return
        midpoint = self._find_midpoint(
            self._active_midpoint.kind,
            self._active_midpoint.left_stop_id,
            self._active_midpoint.right_stop_id,
        )
        if midpoint is None:
            self._active_midpoint = None
            return
        midpoint.position = max(1.0, min(99.0, midpoint.position + delta))
        self._normalize_and_update(record_history=True)

    def _reset_gradient(self) -> None:
        self._draft = self._original.copy()
        self._active = ActiveStop("color", self._draft.color_stops[0].id)
        self._active_midpoint = None
        self._normalize_and_update(record_history=True)

    def _sample_gradient_value(self, position: float, include_color: bool, include_opacity: bool) -> None:
        if include_color:
            self._sampled_color = self._renderer.sample_color(self._draft, position).name(QColor.NameFormat.HexRgb)
        if include_opacity:
            self._sampled_opacity = self._renderer.sample_opacity(self._draft, position)
        self._sync_sample_buffer()

    def _normalize_and_update(self, record_history: bool = True) -> None:
        self._draft = GradientValue.from_dict(self._draft.to_dict())
        if self._find_stop(self._active.kind, self._active.stop_id) is None:
            self._active = ActiveStop("color", self._draft.color_stops[0].id)
        if record_history:
            self._append_history_state()
        self._preview.set_gradient(self._draft)
        self._bar.set_gradient(self._draft)
        self._bar.set_active(self._active)
        self._sync_active_midpoint()
        self._bar.set_active_midpoint(self._active_midpoint)
        self._sync_controls()
        if not self._preview_timer.isActive():
            self._preview_timer.start(PICKER_PREVIEW_THROTTLE_MS)

    def _sync_controls(self) -> None:
        self._type_combo.blockSignals(True)
        self._angle.blockSignals(True)
        self._curve.blockSignals(True)
        self._color_space.blockSignals(True)
        self._smooth.blockSignals(True)
        self._position.blockSignals(True)
        self._opacity_slider.blockSignals(True)
        self._opacity_spin.blockSignals(True)

        self._type_combo.setCurrentIndex(self._type_combo.findData(self._draft.gradient_type.value))
        self._angle.setValue(float(self._draft.angle) % 360)
        self._angle_control.set_angle(float(self._draft.angle) % 360)
        self._curve.setCurrentIndex(self._curve.findData(self._draft.interpolation_curve.value))
        self._color_space.setCurrentIndex(self._color_space.findData(self._draft.color_space.value))
        self._smooth.setChecked(bool(self._draft.smooth_transitions))
        stop = self._find_stop(self._active.kind, self._active.stop_id)
        self._position.setValue(float(stop.position if stop is not None else 0))
        color_active = self._active.kind == "color"
        self._color_button.setVisible(color_active)
        self._opacity_slider.setVisible(not color_active)
        self._opacity_spin.setVisible(not color_active)
        self._opacity_value.setVisible(not color_active)
        if color_active and stop is not None:
            self._color_button.setText(str(stop.color))
            self._color_button.setStyleSheet(
                f"background: {stop.color}; color: #f4f7f9; border: 1px solid #44505c; border-radius: 5px;"
            )
        elif stop is not None:
            opacity = round(float(stop.opacity))
            self._opacity_slider.setValue(opacity)
            self._opacity_spin.setValue(opacity)
            self._opacity_value.setText(f"{opacity}%")

        self._type_combo.blockSignals(False)
        self._angle.blockSignals(False)
        self._curve.blockSignals(False)
        self._color_space.blockSignals(False)
        self._smooth.blockSignals(False)
        self._position.blockSignals(False)
        self._opacity_slider.blockSignals(False)
        self._opacity_spin.blockSignals(False)
        self._sync_sample_buffer()

    def _emit_preview(self) -> None:
        self.preview_changed.emit(self._draft.copy())

    def _flush_preview(self) -> None:
        if self._preview_timer.isActive():
            self._preview_timer.stop()
        self._emit_preview()

    def _append_history_state(self) -> None:
        current = self._draft.copy()
        if self._history and self._history[self._history_index].to_dict() == current.to_dict():
            return
        self._history = self._history[: self._history_index + 1]
        self._history.append(current)
        self._history_index = len(self._history) - 1

    def _begin_continuous_change(self) -> None:
        self._continuous_change = True

    def _finish_continuous_change(self) -> None:
        if not self._continuous_change:
            return
        self._continuous_change = False
        self._append_history_state()
        self._sync_controls()
        if self._preview_timer.isActive():
            self._preview_timer.stop()
        self._emit_preview()

    def _undo(self) -> None:
        if self._history_index <= 0:
            return
        self._history_index -= 1
        self._draft = self._history[self._history_index].copy()
        self._active = ActiveStop("color", self._draft.color_stops[0].id)
        self._normalize_and_update(record_history=False)

    def _redo(self) -> None:
        if self._history_index >= len(self._history) - 1:
            return
        self._history_index += 1
        self._draft = self._history[self._history_index].copy()
        self._active = ActiveStop("color", self._draft.color_stops[0].id)
        self._normalize_and_update(record_history=False)

    def _emit_cancel_once(self) -> None:
        if self._cancel_emitted:
            return
        self._cancel_emitted = True
        self.canceled.emit(self._original.copy())

    def _sync_sample_buffer(self) -> None:
        parts: list[str] = []
        if self._sampled_color is not None:
            parts.append(f"колір {self._sampled_color}")
        if self._sampled_opacity is not None:
            parts.append(f"непрозорість {self._sampled_opacity:.0f}%")
        self._sample_buffer.setText("Буфер Ctrl: " + ", ".join(parts) if parts else "")
        self._sample_buffer.setVisible(bool(parts))
        self._bar.set_sample_buffer(self._sampled_color, self._sampled_opacity)

    def clamped_window_pos(self, pos: QPoint) -> QPoint:
        parent_window = self.parentWidget()
        bounds = parent_window.window().geometry() if parent_window is not None else self.screen().availableGeometry()
        visible_margin = 64
        min_x = bounds.left() - self.width() + visible_margin
        max_x = bounds.right() - visible_margin
        min_y = bounds.top()
        max_y = bounds.bottom() - visible_margin
        return QPoint(
            max(min_x, min(max_x, pos.x())),
            max(min_y, min(max_y, pos.y())),
        )

    def _sync_active_midpoint(self) -> None:
        if self._active_midpoint is None:
            return
        if (
            self._find_midpoint(
                self._active_midpoint.kind,
                self._active_midpoint.left_stop_id,
                self._active_midpoint.right_stop_id,
            )
            is None
        ):
            self._active_midpoint = None

    def _add_shortcut(self, key: QKeySequence | QKeySequence.StandardKey, callback) -> None:
        shortcut = QShortcut(key, self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(callback)
