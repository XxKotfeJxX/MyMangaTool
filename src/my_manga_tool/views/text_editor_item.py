from __future__ import annotations

from math import ceil, hypot, sqrt

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import QGraphicsTextItem, QStyle, QStyleOptionGraphicsItem, QWidget

from ..models.layer_style import LayerStyle, LayerStyleKind
from ..models.glow import glow_padding
from ..models.text import TextAntiAliasMode
from ..services.text_layer_vector_renderer import TextLayerVectorRenderer


TEXT_PREVIEW_MAX_PIXELS = 4_000_000


class TextEditorItem(QGraphicsTextItem):
    commit_requested = Signal()
    cancel_requested = Signal()
    HANDLE_SIZE = 7.0
    ROTATE_DISTANCE = 28.0
    EDGE_HIT_PADDING = 8.0

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._frame_rect = QRectF()
        self._canvas_scene_rect = QRectF()
        self._overflow = False
        self._style_effects: list[LayerStyle] = []
        self._anti_alias = TextAntiAliasMode.SMOOTH
        self._vector_fill_color = QColor("#000000")
        self._vector_renderer = TextLayerVectorRenderer()
        self._appearance_key: tuple[str, int] | None = None
        self._external_text_path: QPainterPath | None = None
        self._external_path_revision = 0
        self._path_cache_key: tuple[object, ...] | None = None
        self._path_cache = QPainterPath()
        self._preview_cache_key: tuple[object, ...] | None = None
        self._preview_cache = QImage()
        self._preview_cache_rect = QRectF()
        self._interactive_transform = False
        self._interactive_device_scale: float | None = None
        self._interactive_transform_mode = ""
        self._interactive_snapshot = QImage()
        self._interactive_snapshot_rect = QRectF()
        self._interactive_snapshot_frame = QRectF()
        self.document().contentsChanged.connect(self._invalidate_vector_cache)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFlag(QGraphicsTextItem.GraphicsItemFlag.ItemIsFocusable, True)
        self.setAcceptHoverEvents(True)
        self.setZValue(2800)

    def setFont(self, font) -> None:  # noqa: N802 - Qt override.
        super().setFont(font)
        self._appearance_key = None
        self._invalidate_vector_cache()

    def set_text_appearance(self, font: QFont, color: QColor) -> None:
        """Apply one text style to both existing glyphs and future input."""

        key = (font.toString(), color.rgba())
        if self._appearance_key == key:
            return

        self.setFont(font)
        self.setDefaultTextColor(color)

        char_format = QTextCharFormat()
        char_format.setFont(font)
        char_format.setForeground(color)

        document_cursor = QTextCursor(self.document())
        document_cursor.select(QTextCursor.SelectionType.Document)
        document_cursor.mergeCharFormat(char_format)

        active_cursor = self.textCursor()
        active_cursor.mergeCharFormat(char_format)
        self.setTextCursor(active_cursor)
        self._appearance_key = key
        self._invalidate_vector_cache()
        self.update()

    def setPlainText(self, text: str) -> None:  # noqa: N802 - Qt override.
        super().setPlainText(text)
        self._appearance_key = None
        self._invalidate_vector_cache()

    def setTextWidth(self, width: float) -> None:  # noqa: N802 - Qt override.
        super().setTextWidth(width)
        self._invalidate_vector_cache()

    def set_frame_rect(self, rect: QRectF, overflow: bool = False) -> None:
        self.prepareGeometryChange()
        self._frame_rect = QRectF(rect)
        self._overflow = overflow
        self._invalidate_vector_cache()
        self.update()

    def frame_rect(self) -> QRectF:
        return QRectF(self._frame_rect)

    def set_canvas_rect(self, rect: QRectF) -> None:
        if self._canvas_scene_rect == rect:
            return
        self.prepareGeometryChange()
        self._canvas_scene_rect = QRectF(rect)
        self._preview_cache_key = None
        self.update()

    def set_vector_style_effects(
        self,
        styles: list[LayerStyle],
        anti_alias: TextAntiAliasMode,
        fill_color: QColor,
        text_path: QPainterPath | None = None,
    ) -> None:
        self.prepareGeometryChange()
        self._style_effects = list(styles)
        self._anti_alias = anti_alias
        self._vector_fill_color = QColor(fill_color)
        self._external_text_path = QPainterPath(text_path) if text_path is not None else None
        self._external_path_revision += 1
        self._path_cache_key = None
        self._preview_cache_key = None
        self.update()

    def begin_interactive_transform(self, mode: str = "move") -> None:
        if self._interactive_transform:
            return
        self._interactive_transform = True
        self._interactive_transform_mode = str(mode)
        self._interactive_device_scale = None
        self._interactive_snapshot = QImage()
        self._interactive_snapshot_rect = QRectF()
        self._interactive_snapshot_frame = QRectF(self._frame_rect)
        if self._interactive_transform_mode == "resize" and not self._preview_cache.isNull():
            full_bounds = self._frame_rect.adjusted(
                -self._style_padding(),
                -self._style_padding(),
                self._style_padding(),
                self._style_padding(),
            )
            if self._preview_cache_rect.contains(full_bounds):
                self._interactive_snapshot = self._preview_cache
                self._interactive_snapshot_rect = QRectF(self._preview_cache_rect)
        self._preview_cache_key = None
        self._vector_renderer.set_interactive_transform(True)
        self.update()

    def end_interactive_transform(self) -> None:
        if not self._interactive_transform:
            return
        self._interactive_transform = False
        self._interactive_device_scale = None
        self._interactive_transform_mode = ""
        self._interactive_snapshot = QImage()
        self._interactive_snapshot_rect = QRectF()
        self._interactive_snapshot_frame = QRectF()
        self._preview_cache_key = None
        self._vector_renderer.set_interactive_transform(False)
        self.update()

    def is_interactive_resize(self) -> bool:
        return self._interactive_transform and self._interactive_transform_mode == "resize"

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        if self._style_effects or self._external_text_path is not None:
            painter.save()
            self._clip_content_to_canvas(painter)
            self._paint_vector_style_effects(painter)
            self._paint_text_selection(painter)
            self._paint_text_caret(painter)
            painter.restore()
        else:
            text_option = QStyleOptionGraphicsItem(option)
            text_option.state &= ~QStyle.StateFlag.State_HasFocus
            painter.save()
            if not self._frame_rect.isNull():
                painter.setClipRect(self._frame_rect)
            self._clip_content_to_canvas(painter)
            super().paint(painter, text_option, widget)
            painter.restore()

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
        if self._frame_rect.isNull():
            return

        if self.is_interactive_resize() and not self._interactive_snapshot.isNull():
            painter.drawImage(
                self._interactive_snapshot_target_rect(),
                self._interactive_snapshot,
            )
            return

        text_path = self._text_path()
        if text_path.isEmpty():
            return

        image = self._vector_preview_image(painter, text_path)
        if image.isNull():
            return
        painter.drawImage(self._preview_cache_rect, image)
        if self.is_interactive_resize() and self._interactive_snapshot.isNull():
            self._interactive_snapshot = image
            self._interactive_snapshot_rect = QRectF(self._preview_cache_rect)
            self._interactive_snapshot_frame = QRectF(self._frame_rect)

    def _interactive_snapshot_target_rect(self) -> QRectF:
        source_frame = self._interactive_snapshot_frame
        if source_frame.isEmpty():
            return QRectF(self._interactive_snapshot_rect)
        scale_x = self._frame_rect.width() / max(0.01, source_frame.width())
        scale_y = self._frame_rect.height() / max(0.01, source_frame.height())
        return QRectF(
            self._frame_rect.left()
            + (self._interactive_snapshot_rect.left() - source_frame.left()) * scale_x,
            self._frame_rect.top()
            + (self._interactive_snapshot_rect.top() - source_frame.top()) * scale_y,
            self._interactive_snapshot_rect.width() * scale_x,
            self._interactive_snapshot_rect.height() * scale_y,
        )

    def _text_path(self) -> QPainterPath:
        if self._external_text_path is not None:
            return QPainterPath(self._external_text_path)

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

    def _vector_preview_image(self, painter: QPainter, text_path: QPainterPath) -> QImage:
        bounds = self._vector_preview_bounds()
        if bounds.isEmpty():
            return QImage()

        scale = self._device_scale(painter, bounds)
        key = self._vector_preview_key(scale, bounds)
        if self._preview_cache_key == key:
            return self._preview_cache

        image = QImage(
            max(1, ceil(bounds.width() * scale)),
            max(1, ceil(bounds.height() * scale)),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)

        picture_painter = QPainter(image)
        picture_painter.scale(scale, scale)
        picture_painter.translate(-bounds.left(), -bounds.top())
        # During a transform the reusable preview must contain the complete
        # styled text. The outer paint() call still clips it to the canvas at
        # its current position, so nothing can leak outside while movement no
        # longer exposes a region that was absent from the cached image.
        if not self._interactive_transform:
            self._clip_content_to_canvas(picture_painter)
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
        self._preview_cache = image
        self._preview_cache_rect = QRectF(bounds)
        return self._preview_cache

    def _text_path_key(self) -> tuple[object, ...]:
        return (
            self._external_path_revision,
            self.document().revision(),
            self.toPlainText(),
            self.textWidth(),
            self.font().toString(),
            self._frame_rect.x(),
            self._frame_rect.y(),
            self._frame_rect.width(),
            self._frame_rect.height(),
        )

    def _vector_preview_key(self, scale: float, bounds: QRectF) -> tuple[object, ...]:
        return (
            self._text_path_key(),
            scale,
            bounds.x(),
            bounds.y(),
            bounds.width(),
            bounds.height(),
            self._vector_fill_color.name(QColor.NameFormat.HexArgb),
            self._anti_alias.value,
            self._style_signature(),
            (
                ("interactive",)
                if self._interactive_transform
                else self._canvas_transform_signature()
            ),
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

    def _vector_preview_bounds(self) -> QRectF:
        padding = self._style_padding()
        bounds = self._frame_rect.adjusted(-padding, -padding, padding, padding)
        if self._interactive_transform:
            return bounds
        canvas_clip = self._canvas_clip_path()
        if not canvas_clip.isEmpty():
            bounds = bounds.intersected(canvas_clip.boundingRect())
        return bounds

    def _canvas_clip_path(self) -> QPainterPath:
        if self._canvas_scene_rect.isNull() or self._canvas_scene_rect.isEmpty():
            return QPainterPath()
        scene_path = QPainterPath()
        scene_path.addRect(self._canvas_scene_rect)
        return self.mapFromScene(scene_path)

    def _clip_content_to_canvas(self, painter: QPainter) -> None:
        canvas_clip = self._canvas_clip_path()
        if not canvas_clip.isEmpty():
            painter.setClipPath(canvas_clip, Qt.ClipOperation.IntersectClip)

    def _canvas_transform_signature(self) -> tuple[float, ...]:
        transform = self.sceneTransform()
        return (
            round(self._canvas_scene_rect.x(), 4),
            round(self._canvas_scene_rect.y(), 4),
            round(self._canvas_scene_rect.width(), 4),
            round(self._canvas_scene_rect.height(), 4),
            round(transform.m11(), 6),
            round(transform.m12(), 6),
            round(transform.m21(), 6),
            round(transform.m22(), 6),
            round(transform.dx(), 4),
            round(transform.dy(), 4),
        )

    def _device_scale(self, painter: QPainter, bounds: QRectF) -> float:
        # deviceTransform includes both canvas zoom and the screen DPR. Keep
        # the physical-pixel scale exact within the quality/memory caps so Qt
        # never stretches a 125% cache over a 133% view (or a DPR-1 cache on
        # HiDPI).
        transform = painter.deviceTransform()
        scale_x = hypot(transform.m11(), transform.m12())
        scale_y = hypot(transform.m21(), transform.m22())
        scale = max(0.5, min(3.0, max(scale_x, scale_y)))
        if self._interactive_transform:
            if self._interactive_device_scale is None:
                self._interactive_device_scale = scale
            else:
                scale = self._interactive_device_scale
        area = max(1.0, bounds.width() * bounds.height())
        scale = min(scale, sqrt(TEXT_PREVIEW_MAX_PIXELS / area))
        return max(0.0625, scale)

    def _paint_text_caret(self, painter: QPainter) -> None:
        if not self.hasFocus() or self.textCursor().hasSelection():
            return
        rect = self._cursor_rect(self.textCursor().position())
        if rect.isNull():
            return
        painter.save()
        painter.setClipRect(self._frame_rect)
        painter.setPen(QPen(QColor("#f4fffb"), 1.2))
        painter.drawLine(rect.topLeft(), rect.bottomLeft())
        painter.restore()

    def _paint_text_selection(self, painter: QPainter) -> None:
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return

        start = min(cursor.selectionStart(), cursor.selectionEnd())
        end = max(cursor.selectionStart(), cursor.selectionEnd())
        painter.save()
        painter.setClipRect(self._frame_rect)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(54, 194, 143, 70))
        for rect in self._selection_rects(start, end):
            painter.drawRect(rect)
        painter.restore()

    def _selection_rects(self, start: int, end: int) -> list[QRectF]:
        rects: list[QRectF] = []
        layout = self.document().documentLayout()
        block = self.document().begin()
        while block.isValid():
            block_start = block.position()
            block_end = block_start + block.length()
            if block_end < start:
                block = block.next()
                continue
            if block_start > end:
                break

            block_rect = layout.blockBoundingRect(block)
            text_layout = block.layout()
            for index in range(text_layout.lineCount()):
                line = text_layout.lineAt(index)
                line_start = block_start + line.textStart()
                line_end = line_start + line.textLength()
                if line_end < start or line_start > end:
                    continue
                left_pos = max(start, line_start) - block_start
                right_pos = min(end, line_end) - block_start
                left_x = self._cursor_x(line, left_pos)
                right_x = self._cursor_x(line, right_pos)
                top_left = block_rect.topLeft() + line.position()
                rects.append(
                    QRectF(
                        top_left.x() + min(left_x, right_x),
                        top_left.y(),
                        abs(right_x - left_x),
                        line.height(),
                    ).intersected(self._frame_rect)
                )
            block = block.next()
        return [rect for rect in rects if not rect.isEmpty()]

    def _cursor_rect(self, position: int) -> QRectF:
        layout = self.document().documentLayout()
        block = self.document().findBlock(position)
        if not block.isValid():
            return QRectF()

        block_position = block.position()
        relative_position = max(0, position - block_position)
        text_layout = block.layout()
        if text_layout.lineCount() == 0:
            return QRectF()

        line = text_layout.lineForTextPosition(relative_position)
        x = self._cursor_x(line, relative_position)
        block_rect = layout.blockBoundingRect(block)
        top_left = block_rect.topLeft() + line.position()
        return QRectF(top_left.x() + x, top_left.y(), 1.0, line.height()).intersected(self._frame_rect)

    def _cursor_x(self, line, relative_position: int) -> float:
        value = line.cursorToX(relative_position)
        if isinstance(value, tuple):
            return float(value[0])
        return float(value)

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt override.
        controls = (
            super()
            .boundingRect()
            .united(self._frame_rect)
            .adjusted(
                -10,
                -self.ROTATE_DISTANCE - 10,
                10,
                10,
            )
        )
        preview = self._vector_preview_bounds()
        return controls.united(preview) if not preview.isEmpty() else controls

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
                top_left = block_rect.topLeft() + line.position()
                line_rect = QRectF(
                    self._frame_rect.left(),
                    top_left.y(),
                    self._frame_rect.width(),
                    line.height(),
                )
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
            if style.kind == LayerStyleKind.OUTER_GLOW:
                padding = max(padding, glow_padding(style.settings))
                continue
            if style.kind != LayerStyleKind.STROKE:
                continue
            try:
                size = float(style.settings.get("size", 0))
            except (TypeError, ValueError):
                size = 0.0
            position = str(style.settings.get("position", "outside"))
            if position == "outside":
                padding = max(padding, size + 2.0)
            elif position == "center":
                padding = max(padding, size / 2.0 + 2.0)
        return padding

    def _rotate_arrow_path(self, center: QPointF) -> QPainterPath:
        path = QPainterPath()
        path.arcMoveTo(QRectF(center.x() - 5, center.y() - 5, 10, 10), 35)
        path.arcTo(QRectF(center.x() - 5, center.y() - 5, 10, 10), 35, 245)
        path.moveTo(center.x() + 4.6, center.y() - 4.2)
        path.lineTo(center.x() + 7.2, center.y() - 4.1)
        path.lineTo(center.x() + 5.8, center.y() - 1.7)
        return path
