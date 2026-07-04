from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QGuiApplication,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizeGrip,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class GradientColorPickerDialog(QDialog):
    preview_changed = Signal(object)
    saved = Signal(object)
    canceled = Signal(object)
    _active_dialog: "GradientColorPickerDialog | None" = None

    def __init__(self, color: QColor, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GradientColorPickerDialog")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setMinimumSize(460, 360)
        self.resize(520, 390)

        self._original = QColor(color)
        self._current = QColor(color)
        self._updating = False
        self._saved = False
        self._history_locked = False
        self._history: list[QColor] = [QColor(color)]
        self._history_index = 0
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.timeout.connect(self._append_history_state)
        self._hue, self._saturation, self._value = self._hsv_from_color(color)
        self._sampling_installed = False
        self._cursor_overridden = False

        title = QLabel("Вибір кольору", self)
        title.setObjectName("GradientColorPickerTitle")
        close = QToolButton(self)
        close.setObjectName("GradientColorPickerCloseButton")
        close.setText("x")
        close.setFixedSize(28, 26)
        close.clicked.connect(self.reject)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(12, 6, 8, 6)
        title_row.addWidget(title, 1)
        title_row.addWidget(close)

        self._sv = SaturationValueSquare(self)
        self._sv.color_changed.connect(self._set_sv)
        self._hue_slider = HueSlider(self)
        self._hue_slider.hue_changed.connect(self._set_hue)

        self._old_preview = ColorSwatch(self)
        self._old_preview.set_color(self._original)
        self._new_preview = ColorSwatch(self)
        self._new_preview.set_color(self._current)

        self._format = QComboBox(self)
        self._format.addItems(["RGB", "HEX", "HSL"])

        self._stack = QStackedWidget(self)
        self._rgb_fields = self._make_rgb_fields()
        self._hex_fields = self._make_hex_fields()
        self._hsl_fields = self._make_hsl_fields()
        self._stack.addWidget(self._rgb_fields)
        self._stack.addWidget(self._hex_fields)
        self._stack.addWidget(self._hsl_fields)
        self._format.currentIndexChanged.connect(self._stack.setCurrentIndex)

        save = QPushButton("Зберегти", self)
        save.setObjectName("GradientColorPickerSaveButton")
        save.clicked.connect(self.accept)
        cancel = QPushButton("Скасувати", self)
        cancel.clicked.connect(self.reject)

        preview_layout = QGridLayout()
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setHorizontalSpacing(8)
        preview_layout.setVerticalSpacing(4)
        preview_layout.addWidget(QLabel("Було", self), 0, 0)
        preview_layout.addWidget(QLabel("Стало", self), 0, 1)
        preview_layout.addWidget(self._old_preview, 1, 0)
        preview_layout.addWidget(self._new_preview, 1, 1)

        controls = QVBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(10)
        controls.addLayout(preview_layout)
        controls.addWidget(self._format)
        controls.addWidget(self._stack)
        controls.addStretch(1)

        picker_row = QHBoxLayout()
        picker_row.setContentsMargins(14, 14, 14, 12)
        picker_row.setSpacing(12)
        picker_row.addWidget(self._sv, 1)
        picker_row.addWidget(self._hue_slider)
        picker_row.addLayout(controls, 0)

        footer = QHBoxLayout()
        footer.setContentsMargins(10, 6, 8, 8)
        footer.addStretch(1)
        footer.addWidget(cancel)
        footer.addWidget(save)
        footer.addWidget(QSizeGrip(self))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addLayout(title_row)
        root.addLayout(picker_row, 1)
        root.addLayout(footer)

        self._add_shortcut(QKeySequence.StandardKey.Undo, self._undo)
        self._add_shortcut(QKeySequence.StandardKey.Redo, self._redo)
        self._add_shortcut(QKeySequence("Ctrl+Shift+Z"), self._redo)
        self._add_shortcut(QKeySequence("Ctrl+Y"), self._redo)

        self._sync_widgets()

    @classmethod
    def active_dialog(cls) -> "GradientColorPickerDialog | None":
        dialog = cls._active_dialog
        if dialog is not None and dialog.isVisible():
            return dialog
        return None

    def accept(self) -> None:  # noqa: N802 - Qt override.
        self._saved = True
        self._flush_history()
        self.saved.emit(QColor(self._current))
        super().accept()

    def reject(self) -> None:  # noqa: N802 - Qt override.
        self.canceled.emit(QColor(self._original))
        super().reject()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().showEvent(event)
        GradientColorPickerDialog._active_dialog = self
        self._install_sampling_filter()

    def done(self, result: int) -> None:  # noqa: N802 - Qt override.
        self._remove_sampling_filter()
        if GradientColorPickerDialog._active_dialog is self:
            GradientColorPickerDialog._active_dialog = None
        super().done(result)

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802 - Qt override.
        del watched
        if event.type() not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
            return False

        global_pos = self._event_global_pos(event)
        if global_pos is None:
            return False
        if self._is_inside_dialog(global_pos):
            self._set_sampling_cursor(False)
            return False

        self._set_sampling_cursor(True)
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            color = self._sample_screen_color(global_pos)
            if color is not None:
                self._set_from_color(color)
                event.accept()
                return True
        return False

    def color(self) -> QColor:
        return QColor(self._current)

    def _install_sampling_filter(self) -> None:
        if self._sampling_installed:
            return
        app = QApplication.instance()
        if app is None:
            return
        app.installEventFilter(self)
        self._sampling_installed = True

    def _remove_sampling_filter(self) -> None:
        if self._sampling_installed:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._sampling_installed = False
        self._set_sampling_cursor(False)

    def _event_global_pos(self, event: QEvent) -> QPoint | None:
        if hasattr(event, "globalPosition"):
            return event.globalPosition().toPoint()
        if hasattr(event, "globalPos"):
            return event.globalPos()
        return None

    def _is_inside_dialog(self, global_pos: QPoint) -> bool:
        return self.frameGeometry().contains(global_pos)

    def _sample_screen_color(self, global_pos: QPoint) -> QColor | None:
        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        if screen is None:
            return None
        pixmap = screen.grabWindow(0, global_pos.x(), global_pos.y(), 1, 1)
        if pixmap.isNull():
            return None
        image = pixmap.toImage()
        if image.isNull():
            return None
        return QColor(image.pixel(0, 0))

    def _set_sampling_cursor(self, enabled: bool) -> None:
        if enabled == self._cursor_overridden:
            return
        if enabled:
            QApplication.setOverrideCursor(self._eyedropper_cursor())
            self._cursor_overridden = True
            return
        QApplication.restoreOverrideCursor()
        self._cursor_overridden = False

    def _eyedropper_cursor(self) -> QCursor:
        pixmap = QPixmap(24, 24)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#0d1116"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(7, 18), QPointF(18, 7))
        painter.setPen(QPen(QColor("#f4f7f9"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(7, 18), QPointF(18, 7))
        painter.setPen(QPen(QColor("#36c28f"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(14, 5), QPointF(20, 11))
        painter.setBrush(QColor("#36c28f"))
        painter.drawEllipse(QPointF(6, 19), 2.2, 2.2)
        painter.end()
        return QCursor(pixmap, 6, 19)

    def _make_rgb_fields(self) -> QWidget:
        widget = QWidget(self)
        layout = QGridLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._red = self._spin(0, 255)
        self._green = self._spin(0, 255)
        self._blue = self._spin(0, 255)
        for row, (label, spin) in enumerate((("R", self._red), ("G", self._green), ("B", self._blue))):
            layout.addWidget(QLabel(label, widget), row, 0)
            layout.addWidget(spin, row, 1)
            spin.valueChanged.connect(self._set_rgb_from_fields)
        return widget

    def _make_hex_fields(self) -> QWidget:
        widget = QWidget(self)
        layout = QGridLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        self._hex = QLineEdit(widget)
        self._hex.setMaxLength(7)
        self._hex.editingFinished.connect(self._set_hex_from_field)
        layout.addWidget(QLabel("HEX", widget), 0, 0)
        layout.addWidget(self._hex, 0, 1)
        return widget

    def _make_hsl_fields(self) -> QWidget:
        widget = QWidget(self)
        layout = QGridLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._hsl_hue = self._spin(0, 359)
        self._hsl_sat = self._spin(0, 100)
        self._hsl_light = self._spin(0, 100)
        for row, (label, spin) in enumerate((("H", self._hsl_hue), ("S", self._hsl_sat), ("L", self._hsl_light))):
            layout.addWidget(QLabel(label, widget), row, 0)
            layout.addWidget(spin, row, 1)
            spin.valueChanged.connect(self._set_hsl_from_fields)
        return widget

    def _spin(self, minimum: int, maximum: int) -> QSpinBox:
        spin = QSpinBox(self)
        spin.setRange(minimum, maximum)
        return spin

    def _set_hue(self, hue: float) -> None:
        self._hue = hue % 360.0
        self._commit_hsv()

    def _set_sv(self, saturation: float, value: float) -> None:
        self._saturation = max(0.0, min(1.0, saturation))
        self._value = max(0.0, min(1.0, value))
        self._commit_hsv()

    def _set_rgb_from_fields(self) -> None:
        if self._updating:
            return
        self._set_from_color(QColor(self._red.value(), self._green.value(), self._blue.value()))

    def _set_hex_from_field(self) -> None:
        if self._updating:
            return
        text = self._hex.text().strip()
        if text and not text.startswith("#"):
            text = "#" + text
        color = QColor(text)
        if color.isValid():
            self._set_hex_invalid(False)
            self._set_from_color(color)
        else:
            self._set_hex_invalid(True)

    def _set_hsl_from_fields(self) -> None:
        if self._updating:
            return
        color = QColor()
        color.setHsl(
            self._hsl_hue.value(),
            round(self._hsl_sat.value() * 2.55),
            round(self._hsl_light.value() * 2.55),
        )
        self._set_from_color(color)

    def _commit_hsv(self) -> None:
        color = QColor()
        color.setHsvF(self._hue / 360.0, self._saturation, self._value)
        self._set_from_color(color, sync_hsv=False)

    def _set_from_color(self, color: QColor, sync_hsv: bool = True) -> None:
        if not color.isValid():
            return
        self._current = QColor(color)
        if sync_hsv:
            self._hue, self._saturation, self._value = self._hsv_from_color(color)
        self._sync_widgets()
        self.preview_changed.emit(QColor(self._current))
        if not self._history_locked:
            self._history_timer.start(160)

    def _sync_widgets(self) -> None:
        self._updating = True
        self._sv.set_hsv(self._hue, self._saturation, self._value)
        self._hue_slider.set_hue(self._hue)
        self._new_preview.set_color(self._current)

        self._red.setValue(self._current.red())
        self._green.setValue(self._current.green())
        self._blue.setValue(self._current.blue())
        self._hex.setText(self._current.name(QColor.NameFormat.HexRgb))
        self._set_hex_invalid(False)

        hue, sat, light, _alpha = self._current.getHsl()
        self._hsl_hue.setValue(max(0, hue))
        self._hsl_sat.setValue(round(max(0, sat) / 255 * 100))
        self._hsl_light.setValue(round(max(0, light) / 255 * 100))
        self._updating = False

    def _hsv_from_color(self, color: QColor) -> tuple[float, float, float]:
        hue, saturation, value, _alpha = color.getHsvF()
        return ((0.0 if hue < 0 else hue * 360.0), max(0.0, saturation), max(0.0, value))

    def _set_hex_invalid(self, invalid: bool) -> None:
        self._hex.setProperty("invalid", invalid)
        self._hex.style().unpolish(self._hex)
        self._hex.style().polish(self._hex)

    def _append_history_state(self) -> None:
        if self._history_locked:
            return
        current = QColor(self._current)
        if self._history and self._history[self._history_index].name() == current.name():
            return
        self._history = self._history[: self._history_index + 1]
        self._history.append(current)
        self._history_index = len(self._history) - 1

    def _flush_history(self) -> None:
        if self._history_timer.isActive():
            self._history_timer.stop()
            self._append_history_state()

    def _undo(self) -> None:
        self._flush_history()
        if self._history_index <= 0:
            return
        self._history_index -= 1
        self._restore_history_color()

    def _redo(self) -> None:
        self._flush_history()
        if self._history_index >= len(self._history) - 1:
            return
        self._history_index += 1
        self._restore_history_color()

    def _restore_history_color(self) -> None:
        self._history_locked = True
        self._set_from_color(self._history[self._history_index])
        self._history_locked = False

    def _add_shortcut(self, key: QKeySequence | QKeySequence.StandardKey, callback) -> None:
        shortcut = QShortcut(key, self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(callback)


class SaturationValueSquare(QWidget):
    color_changed = Signal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SaturationValueSquare")
        self.setMinimumSize(230, 230)
        self.setMouseTracking(True)
        self._hue = 0.0
        self._saturation = 1.0
        self._value = 1.0

    def set_hsv(self, hue: float, saturation: float, value: float) -> None:
        self._hue = hue % 360.0
        self._saturation = max(0.0, min(1.0, saturation))
        self._value = max(0.0, min(1.0, value))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(8, 8, -8, -8)

        hue_color = QColor()
        hue_color.setHsvF(self._hue / 360.0, 1.0, 1.0)
        painter.fillRect(rect, hue_color)

        white = QLinearGradient(rect.topLeft(), rect.topRight())
        white.setColorAt(0.0, QColor(255, 255, 255))
        white.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(rect, white)

        black = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        black.setColorAt(0.0, QColor(0, 0, 0, 0))
        black.setColorAt(1.0, QColor(0, 0, 0))
        painter.fillRect(rect, black)

        x = rect.left() + self._saturation * rect.width()
        y = rect.top() + (1.0 - self._value) * rect.height()
        painter.setPen(QPen(QColor("#0d1116"), 3))
        painter.drawEllipse(QPointF(x, y), 6, 6)
        painter.setPen(QPen(QColor("#f4f7f9"), 1.5))
        painter.drawEllipse(QPointF(x, y), 6, 6)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._emit_from_position(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override.
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._emit_from_position(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def _emit_from_position(self, position: QPointF) -> None:
        rect = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        saturation = (position.x() - rect.left()) / max(1.0, rect.width())
        value = 1.0 - (position.y() - rect.top()) / max(1.0, rect.height())
        self.color_changed.emit(max(0.0, min(1.0, saturation)), max(0.0, min(1.0, value)))


class HueSlider(QSlider):
    hue_changed = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Vertical, parent)
        self.setObjectName("HueSlider")
        self.setFixedWidth(34)
        self.setRange(0, 359)
        self.setInvertedAppearance(True)
        self.valueChanged.connect(lambda value: self.hue_changed.emit(float(value)))

    def set_hue(self, hue: float) -> None:
        self.blockSignals(True)
        self.setValue(round(hue) % 360)
        self.blockSignals(False)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        rect = QRectF(self.rect()).adjusted(10, 8, -10, -8)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        for position, color in (
            (0.0, "#ff0000"),
            (1 / 6, "#ffff00"),
            (2 / 6, "#00ff00"),
            (3 / 6, "#00ffff"),
            (4 / 6, "#0000ff"),
            (5 / 6, "#ff00ff"),
            (1.0, "#ff0000"),
        ):
            gradient.setColorAt(position, QColor(color))
        painter.fillRect(rect, gradient)
        painter.setPen(QPen(QColor("#34404a"), 1))
        painter.drawRoundedRect(rect, 4, 4)
        y = rect.top() + rect.height() * self.value() / max(1, self.maximum())
        painter.setPen(QPen(QColor("#f4f7f9"), 2))
        painter.drawLine(rect.left() - 5, y, rect.right() + 5, y)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._set_from_position(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override.
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._set_from_position(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def _set_from_position(self, position: QPointF) -> None:
        rect = QRectF(self.rect()).adjusted(10, 8, -10, -8)
        value = round((position.y() - rect.top()) / max(1.0, rect.height()) * self.maximum())
        self.setValue(max(self.minimum(), min(self.maximum(), value)))


class ColorSwatch(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ColorSwatch")
        self.setFixedSize(76, 34)
        self._color = QColor("#ffffff")

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor("#34404a"), 1))
        painter.setBrush(self._color)
        painter.drawRoundedRect(rect, 5, 5)
        painter.end()
