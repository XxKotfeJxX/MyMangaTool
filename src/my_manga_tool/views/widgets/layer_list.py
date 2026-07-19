from __future__ import annotations

from PySide6.QtCore import QByteArray, QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPen
from PySide6.QtWidgets import QListWidget, QToolButton, QWidget


LAYER_MIME_TYPE = "application/x-mymangatool-layer-id"


class LayerListWidget(QListWidget):
    layer_reorder_requested = Signal(str, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QListWidget.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._drop_row_index: int | None = None
        self._drag_press_position: QPoint | None = None

    def startDrag(self, supported_actions: Qt.DropAction) -> None:  # noqa: N802 - Qt override.
        item = self.currentItem()
        if item is None:
            return

        layer_id = item.data(Qt.ItemDataRole.UserRole)
        if not layer_id:
            return

        mime_data = QMimeData()
        mime_data.setData(LAYER_MIME_TYPE, QByteArray(str(layer_id).encode("utf-8")))

        drag = QDrag(self)
        drag.setMimeData(mime_data)

        row = self.itemWidget(item)
        if row is not None:
            pixmap = row.drag_pixmap() if hasattr(row, "drag_pixmap") else row.grab()
            drag.setPixmap(pixmap)
            drag.setHotSpot(self._drag_hot_spot(row, pixmap))

        del supported_actions
        self._drop_row_index = None
        drag.exec(Qt.DropAction.MoveAction)
        self._drag_press_position = None
        self._clear_drop_indicator()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_press_position = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_press_position = None

    def _drag_hot_spot(self, row: QWidget, pixmap) -> QPoint:
        logical_size = pixmap.deviceIndependentSize()
        fallback = QPoint(
            round(logical_size.width() / 2.0),
            round(logical_size.height() / 2.0),
        )
        position = (
            row.mapFrom(self.viewport(), self._drag_press_position)
            if self._drag_press_position is not None
            else fallback
        )
        return QPoint(
            max(0, min(position.x(), max(0, int(logical_size.width()) - 1))),
            max(0, min(position.y(), max(0, int(logical_size.height()) - 1))),
        )

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.mimeData().hasFormat(LAYER_MIME_TYPE):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.mimeData().hasFormat(LAYER_MIME_TYPE):
            self._set_drop_indicator(self._drop_row(event.position().toPoint()))
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.mimeData().hasFormat(LAYER_MIME_TYPE):
            layer_id = bytes(event.mimeData().data(LAYER_MIME_TYPE)).decode("utf-8")
            self.layer_reorder_requested.emit(layer_id, self._drop_row(event.position().toPoint()))
            self._clear_drop_indicator()
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._clear_drop_indicator()
        super().dragLeaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().paintEvent(event)
        if self._drop_row_index is None:
            return

        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#36c28f"), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        y = self._drop_indicator_y(self._drop_row_index)
        painter.drawLine(10, y, self.viewport().width() - 10, y)
        painter.setBrush(QColor("#36c28f"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(4, y - 3, 6, 6)
        painter.end()

    def _drop_row(self, position) -> int:
        item = self.itemAt(position)
        if item is None:
            return self.count()

        row = self.row(item)
        rect = self.visualItemRect(item)
        if position.y() > rect.center().y():
            return row + 1
        return row

    def _drop_indicator_y(self, row: int) -> int:
        if self.count() == 0:
            return 4
        if row <= 0:
            return self.visualItemRect(self.item(0)).top()
        if row >= self.count():
            return self.visualItemRect(self.item(self.count() - 1)).bottom()
        return self.visualItemRect(self.item(row)).top()

    def _set_drop_indicator(self, row: int) -> None:
        if self._drop_row_index == row:
            return
        self._drop_row_index = row
        self.viewport().update()

    def _clear_drop_indicator(self) -> None:
        if self._drop_row_index is None:
            return
        self._drop_row_index = None
        self.viewport().update()


class LayerTrashButton(QToolButton):
    layer_dropped = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._click_enabled = True
        self.setAcceptDrops(True)

    def set_click_enabled(self, enabled: bool) -> None:
        self._click_enabled = enabled
        self.setProperty("clickEnabled", enabled)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if not self._click_enabled:
            event.ignore()
            return
        super().mousePressEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.mimeData().hasFormat(LAYER_MIME_TYPE):
            self.setProperty("dropActive", True)
            self.style().unpolish(self)
            self.style().polish(self)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._clear_drop_state()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.mimeData().hasFormat(LAYER_MIME_TYPE):
            layer_id = bytes(event.mimeData().data(LAYER_MIME_TYPE)).decode("utf-8")
            self._clear_drop_state()
            self.layer_dropped.emit(layer_id)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def _clear_drop_state(self) -> None:
        self.setProperty("dropActive", False)
        self.style().unpolish(self)
        self.style().polish(self)
