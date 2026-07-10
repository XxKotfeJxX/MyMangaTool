from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPen, QPicture
from PySide6.QtWidgets import QGraphicsTextItem, QStyle, QStyleOptionGraphicsItem, QWidget

from ..models.layer_style import LayerStyle, LayerStyleKind
from ..models.text import TextAntiAliasMode
from ..services.text_layer_vector_renderer import TextLayerVectorRenderer


class TextEditorItem(QGraphicsTextItem):
    commit_requested = Signal()
    cancel_requested = Signal()
    HANDLE_SIZE = 7.0
    ROTATE_DISTANCE = 28.0
    EDGE_HIT_PADDING = 8.0

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._frame_rect = QRectF()
        self._overflow = False
        self._style_effects: list[LayerStyle] = []
        self._anti_alias = TextAntiAliasMode.SMOOTH
        self._vector_fill_color = QColor("#000000")
        self._vector_renderer = TextLayerVectorRenderer()
        self._path_cache_key: tuple[object, ...] | None = None
        self._path_cache = QPainterPath()
        self._preview_cache_key: tuple[object, ...] | None = None
        self._preview_cache = QPicture()
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(2800)

    def set_frame_rect(self, rect: QRectF, overflow: bool = False) -> None:
        self.prepareGeometryChange()
        self._frame_rect = QRectF(rect)
        self._overflow = overflow
        self._invalidate_vector_cache()
        self.update()

    def frame_rect(self) -> QRectF:
        return QRectF(self._frame_rect)

    def set_vector_style_effects(
        self,
        styles: list[LayerStyle],
        anti_alias: TextAntiAliasMode,
        fill_color: QColor,
    ) -> None:
        self.prepareGeometryChange()
        self._style_effects = list(styles)
        self._anti_alias = anti_alias
        self._vector_fill_color = QColor(fill_color)
        self._preview_cache_key = None
        self.update()

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        text_option = QStyleOptionGraphicsItem(option)
        text_option.state &= ~QStyle.StateFlag.State_HasFocus
        painter.save()
        if not self._frame_rect.isNull():
            painter.setClipRect(self._frame_rect)
        super().paint(painter, text_option, widget)
        painter.restore()

        self._paint_vector_style_effects(painter)

        if self._frame_rect.isNull():
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#ff5c6a" if self._overflow else "#36c28f"), 1.4)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._frame_rect)

        handle_color = QColor("#ff5c6a" if self._overflow else "#f4fffb")
        painter.setPen(QPen(QColor("#14241f"), 1.0))
        painter.setBrush(handle_color)
        for handle in self._handle_rects(self._frame_rect):
            painter.drawRoundedRect(handle, 1.5, 1.5)

        rotate_center = self.rotate_handle_center()
        top_center = QPointF(self._frame_rect.center().x(), self._frame_rect.top())
        painter.setPen(QPen(QColor("#36c28f"), 1.2))
        painter.drawLine(top_center, rotate_center)
        painter.setBrush(QColor("#111a18"))
        painter.drawEllipse(rotate_center, 8.0, 8.0)
        painter.setPen(QPen(QColor("#36c28f"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(self._rotate_arrow_path(rotate_center))
        painter.restore()

    def _paint_vector_style_effects(self, painter: QPainter) -> None:
        if not self._style_effects or self._frame_rect.isNull():
            return

        text_path = self._text_path()
        if text_path.isEmpty():
            return

        painter.drawPicture(QPointF(0, 0), self._vector_preview_picture(text_path))

    def _text_path(self) -> QPainterPath:
        key = self._text_path_key()
        if self._path_cache_key == key:
            return QPainterPath(self._path_cache)

        path = QPainterPath()
        font = self.font()
        layout = self.document().documentLayout()
        block = self.document().begin()

        while block.isValid():
            block_rect = layout.blockBoundingRect(block)
            block_text = block.text()
            text_layout = block.layout()
            for index in range(text_layout.lineCount()):
                line = text_layout.lineAt(index)
                line_rect = line.naturalTextRect().translated(block_rect.topLeft())
                if not line_rect.intersects(self._frame_rect):
                    continue
                text = block_text[line.textStart() : line.textStart() + line.textLength()]
                if not text:
                    continue
                baseline = block_rect.topLeft() + line.position() + QPointF(0, line.ascent())
                path.addText(baseline, font, text)
            block = block.next()

        path.setFillRule(Qt.FillRule.WindingFill)
        self._path_cache_key = key
        self._path_cache = QPainterPath(path)
        self._preview_cache_key = None
        return QPainterPath(path)

    def _vector_preview_picture(self, text_path: QPainterPath) -> QPicture:
        key = self._vector_preview_key()
        if self._preview_cache_key == key:
            return self._preview_cache

        picture = QPicture()
        picture_painter = QPainter(picture)
        self._vector_renderer.paint_path(
            picture_painter,
            text_path,
            self._frame_rect,
            self._vector_fill_color,
            self._style_effects,
            self._anti_alias,
            effects_only=False,
        )
        picture_painter.end()

        self._preview_cache_key = key
        self._preview_cache = picture
        return self._preview_cache

    def _text_path_key(self) -> tuple[object, ...]:
        return (
            self.document().revision(),
            self.toPlainText(),
            self.textWidth(),
            self.font().toString(),
            self._frame_rect.x(),
            self._frame_rect.y(),
            self._frame_rect.width(),
            self._frame_rect.height(),
        )

    def _vector_preview_key(self) -> tuple[object, ...]:
        return (
            self._text_path_key(),
            self._vector_fill_color.name(QColor.NameFormat.HexArgb),
            self._anti_alias.value,
            self._style_signature(),
        )

    def _style_signature(self) -> tuple[object, ...]:
        return tuple(
            (
                style.id,
                style.kind.value,
                style.enabled,
                style.visible,
                tuple(sorted((str(key), repr(value)) for key, value in style.settings.items())),
            )
            for style in self._style_effects
        )

    def _invalidate_vector_cache(self) -> None:
        self._path_cache_key = None
        self._preview_cache_key = None

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt override.
        style_padding = self._style_padding()
        return (
            super()
            .boundingRect()
            .united(self._frame_rect)
            .adjusted(
                -10 - style_padding,
                -self.ROTATE_DISTANCE - 10 - style_padding,
                10 + style_padding,
                10 + style_padding,
            )
        )

    def handle_at(self, local_pos: QPointF) -> str | None:
        names = ("nw", "ne", "se", "sw", "n", "e", "s", "w")
        for name, rect in zip(names, self._handle_rects(self._frame_rect), strict=True):
            if rect.adjusted(-6, -6, 6, 6).contains(local_pos):
                return name
        if self.rotate_handle_rect().contains(local_pos):
            return "rotate"
        return None

    def frame_edge_contains(self, local_pos: QPointF) -> bool:
        if self._frame_rect.isNull():
            return False
        outer = self._frame_rect.adjusted(
            -self.EDGE_HIT_PADDING,
            -self.EDGE_HIT_PADDING,
            self.EDGE_HIT_PADDING,
            self.EDGE_HIT_PADDING,
        )
        inner = self._frame_rect.adjusted(
            self.EDGE_HIT_PADDING,
            self.EDGE_HIT_PADDING,
            -self.EDGE_HIT_PADDING,
            -self.EDGE_HIT_PADDING,
        )
        return outer.contains(local_pos) and not inner.contains(local_pos)

    def frame_contains(self, local_pos: QPointF) -> bool:
        return self._frame_rect.contains(local_pos)

    def text_contains(self, local_pos: QPointF) -> bool:
        layout = self.document().documentLayout()
        block = self.document().begin()
        while block.isValid():
            block_rect = layout.blockBoundingRect(block)
            text_layout = block.layout()
            for index in range(text_layout.lineCount()):
                line = text_layout.lineAt(index)
                line_rect = line.naturalTextRect().translated(block_rect.topLeft())
                if line_rect.adjusted(-3, -3, 3, 3).intersected(self._frame_rect).contains(local_pos):
                    return True
            block = block.next()
        return False

    def rotate_handle_center(self) -> QPointF:
        return QPointF(self._frame_rect.center().x(), self._frame_rect.top() - self.ROTATE_DISTANCE)

    def rotate_handle_rect(self) -> QRectF:
        center = self.rotate_handle_center()
        return QRectF(center.x() - 11, center.y() - 11, 22, 22)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override.
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_requested.emit()
            event.accept()
            return

        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.commit_requested.emit()
            event.accept()
            return

        super().keyPressEvent(event)

    def _handle_rects(self, rect: QRectF) -> tuple[QRectF, ...]:
        size = self.HANDLE_SIZE
        half = size / 2
        corner_points = (
            rect.topLeft(),
            rect.topRight(),
            rect.bottomRight(),
            rect.bottomLeft(),
        )
        mid_points = (
            rect.topLeft() + (rect.topRight() - rect.topLeft()) / 2,
            rect.topRight() + (rect.bottomRight() - rect.topRight()) / 2,
            rect.bottomLeft() + (rect.bottomRight() - rect.bottomLeft()) / 2,
            rect.topLeft() + (rect.bottomLeft() - rect.topLeft()) / 2,
        )
        all_points = corner_points + mid_points
        return tuple(QRectF(point.x() - half, point.y() - half, size, size) for point in all_points)

    def _style_padding(self) -> float:
        padding = 0.0
        for style in self._style_effects:
            if not style.enabled or not style.visible:
                continue
            if style.kind != LayerStyleKind.STROKE:
                continue
            try:
                size = float(style.settings.get("size", 0))
            except (TypeError, ValueError):
                size = 0.0
            position = str(style.settings.get("position", "outside"))
            if position == "outside":
                padding = max(padding, size * 2.0)
            elif position == "center":
                padding = max(padding, size)
        return padding

    def _rotate_arrow_path(self, center: QPointF) -> QPainterPath:
        path = QPainterPath()
        path.arcMoveTo(QRectF(center.x() - 5, center.y() - 5, 10, 10), 35)
        path.arcTo(QRectF(center.x() - 5, center.y() - 5, 10, 10), 35, 245)
        path.moveTo(center.x() + 4.6, center.y() - 4.2)
        path.lineTo(center.x() + 7.2, center.y() - 4.1)
        path.lineTo(center.x() + 5.8, center.y() - 1.7)
        return path
