from __future__ import annotations

from math import cos, radians, sin

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

from ..models.layer import LayerModel
from ..services.document_renderer import DocumentRenderer, LayerRender
from ..services.text_layer_vector_renderer import TextLayerVectorRenderer


HANDLE_SIZE = 10.0
ROTATE_DISTANCE = 34.0


class LayerGraphicsItem(QGraphicsItem):
    def __init__(self, layer: LayerModel, canvas_rect: QRectF) -> None:
        super().__init__()
        self.layer = layer
        self._canvas_rect = QRectF(canvas_rect)
        self._selected = False
        self._renderer = DocumentRenderer()
        self._text_vector_renderer = TextLayerVectorRenderer()
        self._render: LayerRender | None = None
        self._visual_bounds_cache = QRectF()
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.sync_from_model()

    @property
    def layer_id(self) -> str:
        return self.layer.id

    def set_selected(self, selected: bool) -> None:
        if self._selected == selected:
            return
        self._selected = selected
        self.update()

    def sync_from_model(self) -> None:
        self.prepareGeometryChange()
        self._render = self._display_render()
        self._visual_bounds_cache = self._renderer.layer_visual_bounds(self.layer, self._render)
        bounds = self._visual_bounds()
        self.setPos(bounds.topLeft())
        self.setVisible(self.layer.visible)
        self.update()

    def set_canvas_rect(self, canvas_rect: QRectF) -> None:
        self._canvas_rect = QRectF(canvas_rect)
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt override.
        bounds = self._visual_bounds()
        return QRectF(
            -HANDLE_SIZE,
            -ROTATE_DISTANCE - HANDLE_SIZE,
            bounds.width() + HANDLE_SIZE * 2,
            bounds.height() + ROTATE_DISTANCE + HANDLE_SIZE * 2,
        )

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        bounds = self._visual_bounds()
        transform = self.layer.transform
        local_center = QPointF(transform.center_x - bounds.left(), transform.center_y - bounds.top())
        x_sign = -1 if transform.width < 0 else 1
        y_sign = -1 if transform.height < 0 else 1
        render = self._render
        if render is None:
            render = self._renderer.layer_render(self.layer)
            self._render = render
        if render.image.isNull():
            return

        if self._uses_vector_text():
            self._paint_vector_text_layer(painter, bounds, render, effects_only=False)
        else:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setClipRect(self._canvas_rect.translated(-bounds.left(), -bounds.top()))
            painter.setOpacity(max(0.0, min(1.0, self.layer.opacity)))
            painter.translate(local_center)
            painter.rotate(transform.rotation_degrees)
            painter.scale(x_sign, y_sign)
            painter.drawImage(self._renderer.layer_draw_rect(self.layer, render), render.image)
            painter.restore()

        if self._selected:
            self._paint_selection(painter, self._selection_rect())

    def _display_render(self) -> LayerRender:
        if not self._uses_vector_text():
            return self._renderer.layer_render(self.layer)

        base = self._renderer.layer_render(self.layer, include_styles=False)
        return LayerRender(
            base.image,
            self._renderer.style_padding(self.layer),
            base.source_width,
            base.source_height,
        )

    def _uses_vector_text(self) -> bool:
        return self.layer.kind == "text" and self.layer.text is not None and self.layer.clip_path is None

    def _paint_vector_text_layer(
        self,
        painter: QPainter,
        bounds: QRectF,
        render: LayerRender,
        *,
        effects_only: bool,
    ) -> None:
        transform = self.layer.transform
        width = max(0.01, abs(transform.width))
        height = max(0.01, abs(transform.height))
        source_width = max(1, render.source_width)
        source_height = max(1, render.source_height)
        local_center = QPointF(transform.center_x - bounds.left(), transform.center_y - bounds.top())
        x_sign = -1 if transform.width < 0 else 1
        y_sign = -1 if transform.height < 0 else 1

        painter.save()
        painter.setClipRect(self._canvas_rect.translated(-bounds.left(), -bounds.top()))
        painter.setOpacity(max(0.0, min(1.0, self.layer.opacity)))
        painter.translate(local_center)
        painter.rotate(transform.rotation_degrees)
        painter.scale(x_sign, y_sign)
        painter.translate(-width / 2, -height / 2)
        painter.scale(width / source_width, height / source_height)
        self._text_vector_renderer.paint_layer(
            painter,
            self.layer,
            QSize(source_width, source_height),
            effects_only=effects_only,
        )
        painter.restore()

    def _visual_bounds(self) -> QRectF:
        if self._visual_bounds_cache.isNull():
            self._visual_bounds_cache = self._renderer.layer_visual_bounds(self.layer, self._render)
        return self._visual_bounds_cache

    def _selection_rect(self) -> QRectF:
        visual_bounds = self._visual_bounds()
        layer_bounds = self._renderer.layer_content_bounds(self.layer, self._render)
        return QRectF(
            layer_bounds.left() - visual_bounds.left(),
            layer_bounds.top() - visual_bounds.top(),
            layer_bounds.width(),
            layer_bounds.height(),
        )

    def contains_element(self, scene_pos: QPointF) -> bool:
        if not self.layer.visible:
            return False
        if not self._canvas_rect.contains(scene_pos):
            return False
        if self.layer.clip_path is not None and not self.layer.clip_path.isEmpty():
            return self.layer.clip_path.contains(self._scene_to_source_pos(scene_pos))

        transform = self.layer.transform
        dx = scene_pos.x() - transform.center_x
        dy = scene_pos.y() - transform.center_y
        angle = radians(-transform.rotation_degrees)
        local_x = dx * cos(angle) - dy * sin(angle)
        local_y = dx * sin(angle) + dy * cos(angle)
        return (
            abs(local_x) <= max(0.01, abs(transform.width)) / 2
            and abs(local_y) <= max(0.01, abs(transform.height)) / 2
        )

    def _scene_to_source_pos(self, scene_pos: QPointF) -> QPointF:
        transform = self.layer.transform
        dx = scene_pos.x() - transform.center_x
        dy = scene_pos.y() - transform.center_y
        angle = radians(-transform.rotation_degrees)
        local_x = dx * cos(angle) - dy * sin(angle)
        local_y = dx * sin(angle) + dy * cos(angle)
        source_width = max(1.0, float(self.layer.image.width()))
        source_height = max(1.0, float(self.layer.image.height()))
        width = transform.width if abs(transform.width) > 0.01 else 0.01
        height = transform.height if abs(transform.height) > 0.01 else 0.01
        return QPointF(
            (local_x / width + 0.5) * source_width,
            (local_y / height + 0.5) * source_height,
        )

    def handle_at(self, scene_pos: QPointF) -> str | None:
        if not self._selected or not self.layer.visible:
            return None

        local_pos = self.mapFromScene(scene_pos)
        selection_rect = self._selection_rect()
        for name, rect in self._handle_rects(selection_rect).items():
            if rect.contains(local_pos):
                return name

        rotate_center = self._rotate_handle_center(selection_rect)
        if (local_pos - rotate_center).manhattanLength() <= HANDLE_SIZE * 1.8:
            return "rotate"

        return None

    def _paint_selection(self, painter: QPainter, selection_rect: QRectF) -> None:
        green = QColor("#36c28f")
        dark = QColor("#0d201a")

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(green, 1.8, Qt.PenStyle.SolidLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(selection_rect)

        painter.setPen(QPen(QColor("#14241f"), 1.2))
        painter.setBrush(QColor("#f7fffb"))
        for rect in self._handle_rects(selection_rect).values():
            painter.drawRoundedRect(rect, 2, 2)

        rotate_center = self._rotate_handle_center(selection_rect)
        top_center = QPointF(selection_rect.center().x(), selection_rect.top())
        painter.setPen(QPen(green, 1.4))
        painter.drawLine(top_center, rotate_center)
        painter.setBrush(dark)
        painter.drawEllipse(rotate_center, 9.0, 9.0)
        painter.setPen(QPen(green, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(self._rotate_arrow_path(rotate_center))
        painter.restore()

    def _handle_rects(self, bounds: QRectF) -> dict[str, QRectF]:
        half = HANDLE_SIZE / 2
        points = {
            "nw": bounds.topLeft(),
            "n": QPointF(bounds.center().x(), bounds.top()),
            "ne": bounds.topRight(),
            "e": QPointF(bounds.right(), bounds.center().y()),
            "se": bounds.bottomRight(),
            "s": QPointF(bounds.center().x(), bounds.bottom()),
            "sw": bounds.bottomLeft(),
            "w": QPointF(bounds.left(), bounds.center().y()),
        }
        return {
            name: QRectF(point.x() - half, point.y() - half, HANDLE_SIZE, HANDLE_SIZE)
            for name, point in points.items()
        }

    def _rotate_handle_center(self, bounds: QRectF) -> QPointF:
        return QPointF(bounds.center().x(), bounds.top() - ROTATE_DISTANCE)

    def _rotate_arrow_path(self, center: QPointF) -> QPainterPath:
        path = QPainterPath()
        path.arcMoveTo(QRectF(center.x() - 5, center.y() - 5, 10, 10), 30)
        path.arcTo(QRectF(center.x() - 5, center.y() - 5, 10, 10), 30, 250)
        path.moveTo(center.x() + 4.5, center.y() - 4.5)
        path.lineTo(center.x() + 7.5, center.y() - 4.2)
        path.lineTo(center.x() + 6.0, center.y() - 1.5)
        return path


class LayerStyleEffectsItem(QGraphicsItem):
    def __init__(self, canvas_rect: QRectF) -> None:
        super().__init__()
        self.layer: LayerModel | None = None
        self._canvas_rect = QRectF(canvas_rect)
        self._renderer = DocumentRenderer()
        self._text_vector_renderer = TextLayerVectorRenderer()
        self._render: LayerRender | None = None
        self._visual_bounds_cache = QRectF()
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def set_layer(self, layer: LayerModel | None) -> None:
        self.prepareGeometryChange()
        self.layer = layer
        if layer is None:
            self._render = None
            self._visual_bounds_cache = QRectF()
            self.setVisible(False)
            return

        self._render = self._display_render(layer)
        self._visual_bounds_cache = self._renderer.layer_visual_bounds(layer, self._render)
        self.setPos(self._visual_bounds_cache.topLeft())
        has_visible_styles = layer.styles.visible and any(
            style.enabled and style.visible for style in layer.styles.styles
        )
        self.setVisible(layer.visible and has_visible_styles and not self._render.image.isNull())
        self.update()

    def set_canvas_rect(self, canvas_rect: QRectF) -> None:
        self._canvas_rect = QRectF(canvas_rect)
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt override.
        bounds = self._visual_bounds_cache
        return QRectF(0, 0, bounds.width(), bounds.height())

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        del option, widget
        if self.layer is None or self._render is None or self._render.image.isNull():
            return

        bounds = self._visual_bounds_cache
        transform = self.layer.transform
        local_center = QPointF(transform.center_x - bounds.left(), transform.center_y - bounds.top())
        x_sign = -1 if transform.width < 0 else 1
        y_sign = -1 if transform.height < 0 else 1

        if self._uses_vector_text(self.layer):
            self._paint_vector_text_effects(painter, bounds, self._render)
        else:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setClipRect(self._canvas_rect.translated(-bounds.left(), -bounds.top()))
            painter.setOpacity(max(0.0, min(1.0, self.layer.opacity)))
            painter.translate(local_center)
            painter.rotate(transform.rotation_degrees)
            painter.scale(x_sign, y_sign)
            painter.drawImage(self._renderer.layer_draw_rect(self.layer, self._render), self._render.image)
            painter.restore()

    def _display_render(self, layer: LayerModel) -> LayerRender:
        if not self._uses_vector_text(layer):
            return self._renderer.layer_style_effects_render(layer)

        base = self._renderer.layer_render(layer, include_styles=False)
        return LayerRender(
            base.image,
            self._renderer.style_padding(layer),
            base.source_width,
            base.source_height,
        )

    def _uses_vector_text(self, layer: LayerModel) -> bool:
        return layer.kind == "text" and layer.text is not None and layer.clip_path is None

    def _paint_vector_text_effects(self, painter: QPainter, bounds: QRectF, render: LayerRender) -> None:
        if self.layer is None:
            return

        transform = self.layer.transform
        width = max(0.01, abs(transform.width))
        height = max(0.01, abs(transform.height))
        source_width = max(1, render.source_width)
        source_height = max(1, render.source_height)
        local_center = QPointF(transform.center_x - bounds.left(), transform.center_y - bounds.top())
        x_sign = -1 if transform.width < 0 else 1
        y_sign = -1 if transform.height < 0 else 1

        painter.save()
        painter.setClipRect(self._canvas_rect.translated(-bounds.left(), -bounds.top()))
        painter.setOpacity(max(0.0, min(1.0, self.layer.opacity)))
        painter.translate(local_center)
        painter.rotate(transform.rotation_degrees)
        painter.scale(x_sign, y_sign)
        painter.translate(-width / 2, -height / 2)
        painter.scale(width / source_width, height / source_height)
        self._text_vector_renderer.paint_layer(
            painter,
            self.layer,
            QSize(source_width, source_height),
            effects_only=True,
        )
        painter.restore()
