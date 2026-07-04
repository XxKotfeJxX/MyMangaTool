from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QPushButton, QSlider, QStyle, QWidget

from ...models.gradient import GradientValue
from ...services.gradient_renderer import GradientRenderer


@dataclass(frozen=True)
class ActiveStop:
    kind: str
    stop_id: str


@dataclass(frozen=True)
class ActiveMidpoint:
    kind: str
    left_stop_id: str
    right_stop_id: str


def paint_checkerboard(painter: QPainter, rect: QRectF, cell_size: int = 8) -> None:
    left = int(rect.left())
    top = int(rect.top())
    right = int(rect.right()) + 1
    bottom = int(rect.bottom()) + 1
    for y in range(top, bottom, cell_size):
        for x in range(left, right, cell_size):
            even = ((x - left) // cell_size + (y - top) // cell_size) % 2 == 0
            painter.fillRect(
                x,
                y,
                min(cell_size, right - x),
                min(cell_size, bottom - y),
                QColor("#d8dde2" if even else "#8f98a2"),
            )


class GradientPreviewButton(QPushButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GradientPreviewButton")
        self.setMinimumHeight(32)
        self.setText("")
        self._gradient = GradientValue.default()
        self._renderer = GradientRenderer()

    def set_gradient(self, gradient: GradientValue) -> None:
        self._gradient = gradient.copy()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(9, 8, -9, -8)
        path = QPainterPath()
        path.addRoundedRect(rect, 4, 4)
        painter.save()
        painter.setClipPath(path)
        paint_checkerboard(painter, rect, 6)
        painter.fillRect(rect, self._renderer.brush_for_rect(self._gradient, rect))
        painter.restore()
        painter.setPen(QPen(QColor("#44505c"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 4, 4)
        painter.end()


class GradientLargePreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GradientLargePreview")
        self.setMinimumHeight(92)
        self._gradient = GradientValue.default()
        self._renderer = GradientRenderer()

    def set_gradient(self, gradient: GradientValue) -> None:
        self._gradient = gradient.copy()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(12, 12, -12, -12)
        path = QPainterPath()
        path.addRoundedRect(rect, 7, 7)
        painter.save()
        painter.setClipPath(path)
        paint_checkerboard(painter, rect)
        painter.fillRect(rect, self._renderer.brush_for_rect(self._gradient, rect))
        painter.restore()
        painter.setPen(QPen(QColor("#34404a"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 7, 7)
        painter.end()


class GradientStopBar(QWidget):
    stop_selected = Signal(str, str)
    stop_activated = Signal(str, str)
    stop_added = Signal(str, float)
    stop_moved = Signal(str, str, float)
    midpoint_selected = Signal(str, str, str)
    midpoint_moved = Signal(str, str, str, float)
    sample_requested = Signal(float, bool, bool)
    drag_started = Signal()
    drag_finished = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("GradientStopBar")
        self.setMinimumHeight(92)
        self.setMouseTracking(True)
        self._gradient = GradientValue.default()
        self._active = ActiveStop("color", self._gradient.color_stops[0].id)
        self._active_midpoint: ActiveMidpoint | None = None
        self._renderer = GradientRenderer()
        self._dragging: ActiveStop | None = None
        self._dragging_midpoint: ActiveMidpoint | None = None
        self._press_x = 0.0
        self._press_moved = False
        self._cursor_pos: QPointF | None = None
        self._ctrl_sampling = False
        self._sample_color: str | None = None
        self._sample_opacity: float | None = None

    def set_gradient(self, gradient: GradientValue) -> None:
        self._gradient = gradient.copy()
        self.update()

    def set_active(self, active: ActiveStop) -> None:
        self._active = active
        self.update()

    def set_active_midpoint(self, midpoint: ActiveMidpoint | None) -> None:
        self._active_midpoint = midpoint
        self.update()

    def set_sample_buffer(self, color: str | None, opacity: float | None) -> None:
        self._sample_color = color
        self._sample_opacity = opacity
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        position = event.position()
        self._cursor_pos = QPointF(position)
        self._ctrl_sampling = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if event.button() == Qt.MouseButton.RightButton:
            self._show_stop_menu(position)
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            hit = self._hit_stop(position)
            if hit is not None:
                stop = self._stop_for_hit(hit)
                if stop is not None:
                    self.sample_requested.emit(stop.position, hit.kind == "color", hit.kind == "opacity")
            else:
                self.sample_requested.emit(self._position_from_x(position.x()), True, True)
            event.accept()
            return

        midpoint_hit = self._hit_midpoint(position)
        if midpoint_hit is not None:
            self._dragging_midpoint = midpoint_hit
            self._active_midpoint = midpoint_hit
            self._press_x = position.x()
            self._press_moved = False
            self.midpoint_selected.emit(
                midpoint_hit.kind,
                midpoint_hit.left_stop_id,
                midpoint_hit.right_stop_id,
            )
            self.drag_started.emit()
            event.accept()
            return

        hit = self._hit_stop(position)
        if hit is not None:
            self._dragging = hit
            self._press_x = position.x()
            self._press_moved = False
            self.drag_started.emit()
            self.stop_selected.emit(hit.kind, hit.stop_id)
            event.accept()
            return

        bar = self._bar_rect()
        if position.y() < bar.top():
            self.stop_added.emit("opacity", self._position_from_x(position.x()))
        elif position.y() > bar.bottom():
            self.stop_added.emit("color", self._position_from_x(position.x()))
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._cursor_pos = QPointF(event.position())
        self._ctrl_sampling = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if self._dragging is not None:
            if not self._press_moved and abs(event.position().x() - self._press_x) <= 3:
                event.accept()
                return
            self._press_moved = True
            self.stop_moved.emit(
                self._dragging.kind,
                self._dragging.stop_id,
                self._position_from_x(event.position().x()),
            )
            event.accept()
            return
        if self._dragging_midpoint is not None:
            if not self._press_moved and abs(event.position().x() - self._press_x) <= 3:
                event.accept()
                return
            self._press_moved = True
            self.midpoint_moved.emit(
                self._dragging_midpoint.kind,
                self._dragging_midpoint.left_stop_id,
                self._dragging_midpoint.right_stop_id,
                self._midpoint_position_from_x(self._dragging_midpoint, event.position().x()),
            )
            event.accept()
            return
        super().mouseMoveEvent(event)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._ctrl_sampling = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if self._dragging is not None:
            activated = self._dragging
            was_click = not self._press_moved
            self._dragging = None
            self.drag_finished.emit()
            if was_click:
                self.stop_activated.emit(activated.kind, activated.stop_id)
            event.accept()
            return
        if self._dragging_midpoint is not None:
            self._dragging_midpoint = None
            self.drag_finished.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._cursor_pos = None
        self._ctrl_sampling = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bar = self._bar_rect()
        path = QPainterPath()
        path.addRoundedRect(bar, 5, 5)
        painter.save()
        painter.setClipPath(path)
        paint_checkerboard(painter, bar)
        painter.fillRect(bar, self._renderer.brush_for_rect(self._gradient, bar))
        painter.restore()
        painter.setPen(QPen(QColor("#44505c"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(bar, 5, 5)

        for midpoint in self._visible_midpoints():
            self._paint_midpoint(painter, midpoint)
        for stop in self._gradient.opacity_stops:
            shade = round(255 * (1.0 - max(0.0, min(100.0, stop.opacity)) / 100.0))
            self._paint_stop(painter, "opacity", stop.id, stop.position, QColor(shade, shade, shade), bar.top() - 8)
        for stop in self._gradient.color_stops:
            self._paint_stop(painter, "color", stop.id, stop.position, QColor(stop.color), bar.bottom() + 8)
        self._paint_sample_badge(painter)
        painter.end()

    def _paint_stop(
        self,
        painter: QPainter,
        kind: str,
        stop_id: str,
        position: float,
        color: QColor,
        y: float,
    ) -> None:
        x = self._x_from_position(position)
        selected = self._active.kind == kind and self._active.stop_id == stop_id
        path = QPainterPath()
        if kind == "opacity":
            path.moveTo(x, y)
            path.lineTo(x - 6, y - 10)
            path.lineTo(x + 6, y - 10)
        else:
            path.moveTo(x, y)
            path.lineTo(x - 6, y + 10)
            path.lineTo(x + 6, y + 10)
        path.closeSubpath()
        painter.setPen(QPen(QColor("#36c28f" if selected else "#11151a"), 2 if selected else 1))
        painter.setBrush(color)
        painter.drawPath(path)

    def _paint_midpoint(self, painter: QPainter, midpoint: ActiveMidpoint) -> None:
        x = self._x_from_midpoint(midpoint)
        if x is None:
            return
        bar = self._bar_rect()
        y = bar.top() - 5 if midpoint.kind == "opacity" else bar.bottom() + 5
        path = QPainterPath()
        path.moveTo(x, y - 5)
        path.lineTo(x + 5, y)
        path.lineTo(x, y + 5)
        path.lineTo(x - 5, y)
        path.closeSubpath()
        selected = (
            self._active_midpoint is not None
            and self._active_midpoint.kind == midpoint.kind
            and self._active_midpoint.left_stop_id == midpoint.left_stop_id
            and self._active_midpoint.right_stop_id == midpoint.right_stop_id
        )
        painter.setPen(QPen(QColor("#36c28f" if selected else "#0d1116"), 2 if selected else 1))
        painter.setBrush(QColor("#d7dde3"))
        painter.drawPath(path)

    def _paint_sample_badge(self, painter: QPainter) -> None:
        if self._cursor_pos is None or (
            not self._ctrl_sampling and self._sample_color is None and self._sample_opacity is None
        ):
            return
        label_parts: list[str] = []
        if self._sample_color is not None:
            label_parts.append(self._sample_color)
        if self._sample_opacity is not None:
            label_parts.append(f"{self._sample_opacity:.0f}%")
        text = " / ".join(label_parts) if label_parts else "Ctrl sample"
        metrics = painter.fontMetrics()
        width = max(54, metrics.horizontalAdvance(text) + 34)
        height = 24
        x = min(max(6.0, self._cursor_pos.x() + 14.0), max(6.0, self.width() - width - 6.0))
        y = min(max(6.0, self._cursor_pos.y() - height - 10.0), max(6.0, self.height() - height - 6.0))
        rect = QRectF(x, y, width, height)
        painter.setPen(QPen(QColor("#34404a"), 1))
        painter.setBrush(QColor("#151b22"))
        painter.drawRoundedRect(rect, 6, 6)
        swatch = QRectF(rect.left() + 6, rect.top() + 5, 14, 14)
        if self._sample_color is not None:
            painter.setBrush(QColor(self._sample_color))
        elif self._sample_opacity is not None:
            shade = round(255 * (1.0 - max(0.0, min(100.0, self._sample_opacity or 0.0)) / 100.0))
            painter.setBrush(QColor(shade, shade, shade))
        else:
            painter.setBrush(QColor("#36c28f"))
        painter.setPen(QPen(QColor("#0d1116"), 1))
        painter.drawRoundedRect(swatch, 3, 3)
        painter.setPen(QColor("#d9e1e8"))
        painter.drawText(
            QRectF(rect.left() + 25, rect.top(), rect.width() - 30, rect.height()),
            Qt.AlignmentFlag.AlignVCenter,
            text,
        )

    def _show_stop_menu(self, position) -> None:
        hits = self._hits_at(position)
        if not hits:
            return
        menu = QMenu(self)
        for index, hit in enumerate(hits, start=1):
            stop = self._stop_for_hit(hit)
            if hit.kind == "color" and stop is not None:
                icon_color = QColor(stop.color)
                label = f"#{index}  Колір  {stop.position:.1f}%  {stop.color}"
            elif stop is not None:
                shade = round(255 * (1.0 - max(0.0, min(100.0, stop.opacity)) / 100.0))
                icon_color = QColor(shade, shade, shade)
                label = f"#{index}  Непрозорість  {stop.position:.1f}%  {stop.opacity:.0f}%"
            else:
                icon_color = QColor("#d7dde3")
                label = "Колір" if hit.kind == "color" else "Непрозорість"
            action = menu.addAction(self._swatch_icon(icon_color), label)
            action.triggered.connect(lambda _checked=False, item=hit: self.stop_selected.emit(item.kind, item.stop_id))
        menu.exec(self.mapToGlobal(position.toPoint()))

    def _swatch_icon(self, color: QColor) -> QIcon:
        pixmap = QPixmap(18, 18)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#11161b"), 1))
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(1, 1, 16, 16), 4, 4)
        painter.end()
        return QIcon(pixmap)

    def _hit_stop(self, position) -> ActiveStop | None:
        hits = self._hits_at(position)
        return hits[0] if hits else None

    def _hits_at(self, position) -> list[ActiveStop]:
        hits: list[ActiveStop] = []
        bar = self._bar_rect()
        for stop in self._gradient.opacity_stops:
            rect = QRectF(self._x_from_position(stop.position) - 9, bar.top() - 22, 18, 18)
            if rect.contains(position):
                hits.append(ActiveStop("opacity", stop.id))
        for stop in self._gradient.color_stops:
            rect = QRectF(self._x_from_position(stop.position) - 9, bar.bottom() + 4, 18, 18)
            if rect.contains(position):
                hits.append(ActiveStop("color", stop.id))
        return hits

    def _hit_midpoint(self, position) -> ActiveMidpoint | None:
        for midpoint in self._visible_midpoints():
            x = self._x_from_midpoint(midpoint)
            if x is None:
                continue
            y = self._bar_rect().top() - 5 if midpoint.kind == "opacity" else self._bar_rect().bottom() + 5
            if QRectF(x - 8, y - 8, 16, 16).contains(position):
                return midpoint
        return None

    def _visible_midpoints(self) -> list[ActiveMidpoint]:
        stops = self._gradient.color_stops if self._active.kind == "color" else self._gradient.opacity_stops
        midpoints = self._gradient.color_midpoints if self._active.kind == "color" else self._gradient.opacity_midpoints
        visible: list[ActiveMidpoint] = []
        for midpoint in midpoints:
            if self._active.stop_id in {midpoint.left_stop_id, midpoint.right_stop_id}:
                if any(stop.id == midpoint.left_stop_id for stop in stops) and any(
                    stop.id == midpoint.right_stop_id for stop in stops
                ):
                    visible.append(
                        ActiveMidpoint(self._active.kind, midpoint.left_stop_id, midpoint.right_stop_id)
                    )
        return visible

    def _stop_for_hit(self, hit: ActiveStop):
        stops = self._gradient.color_stops if hit.kind == "color" else self._gradient.opacity_stops
        return next((stop for stop in stops if stop.id == hit.stop_id), None)

    def _bar_rect(self) -> QRectF:
        return QRectF(16, 34, max(24, self.width() - 32), 24)

    def _x_from_position(self, position: float) -> float:
        bar = self._bar_rect()
        return bar.left() + bar.width() * max(0.0, min(100.0, position)) / 100.0

    def _position_from_x(self, x: float) -> float:
        bar = self._bar_rect()
        return max(0.0, min(100.0, (x - bar.left()) / max(1.0, bar.width()) * 100.0))

    def _x_from_midpoint(self, midpoint: ActiveMidpoint) -> float | None:
        stops = self._gradient.color_stops if midpoint.kind == "color" else self._gradient.opacity_stops
        left = next((stop for stop in stops if stop.id == midpoint.left_stop_id), None)
        right = next((stop for stop in stops if stop.id == midpoint.right_stop_id), None)
        source = self._gradient.color_midpoints if midpoint.kind == "color" else self._gradient.opacity_midpoints
        value = next(
            (
                item.position
                for item in source
                if item.left_stop_id == midpoint.left_stop_id and item.right_stop_id == midpoint.right_stop_id
            ),
            None,
        )
        if left is None or right is None or value is None:
            return None
        left_x = self._x_from_position(left.position)
        right_x = self._x_from_position(right.position)
        return left_x + (right_x - left_x) * value / 100.0

    def _midpoint_position_from_x(self, midpoint: ActiveMidpoint, x: float) -> float:
        stops = self._gradient.color_stops if midpoint.kind == "color" else self._gradient.opacity_stops
        left = next((stop for stop in stops if stop.id == midpoint.left_stop_id), None)
        right = next((stop for stop in stops if stop.id == midpoint.right_stop_id), None)
        if left is None or right is None:
            return 50.0
        left_x = self._x_from_position(left.position)
        right_x = self._x_from_position(right.position)
        span = right_x - left_x
        if abs(span) < 0.0001:
            return 50.0
        return max(1.0, min(99.0, (x - left_x) / span * 100.0))


class JumpSlider(QSlider):
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.sliderPressed.emit()
            self.setSliderDown(True)
            self._set_value_from_position(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._set_value_from_position(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._set_value_from_position(event.position())
            self.setSliderDown(False)
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _set_value_from_position(self, position) -> None:
        span = max(1, self.width())
        value = QStyle.sliderValueFromPosition(
            self.minimum(),
            self.maximum(),
            round(position.x()),
            span,
            self.invertedAppearance(),
        )
        self.setValue(value)
