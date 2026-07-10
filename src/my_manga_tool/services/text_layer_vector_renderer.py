from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker

from ..models.gradient import gradient_from_settings
from ..models.layer import LayerModel
from ..models.layer_style import LayerStyle, LayerStyleKind
from ..models.text import TextAntiAliasMode
from .gradient_renderer import GradientRenderer
from .text_engine import TextEngine


class TextLayerVectorRenderer:
    def __init__(self) -> None:
        self._text_engine = TextEngine()
        self._gradient_renderer = GradientRenderer()

    def paint_layer(
        self,
        painter: QPainter,
        layer: LayerModel,
        source_size: QSize,
        *,
        include_styles: bool = True,
        effects_only: bool = False,
    ) -> None:
        if layer.text is None:
            return

        text_path = self._text_engine.render_path(layer.text, source_size)
        if text_path.isEmpty():
            return

        source_rect = QRectF(0, 0, max(1, source_size.width()), max(1, source_size.height()))
        styles = self._visible_enabled_styles(layer) if include_styles else []
        self.paint_path(
            painter,
            text_path,
            source_rect,
            layer.text.style.color,
            styles,
            layer.text.style.anti_alias,
            effects_only=effects_only,
        )

    def paint_path(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        source_rect: QRectF,
        fill_color: QColor,
        styles: list[LayerStyle],
        anti_alias: TextAntiAliasMode,
        *,
        effects_only: bool = False,
    ) -> None:
        painter.save()
        self._configure_painter(painter, anti_alias)
        if effects_only:
            for style in reversed(styles):
                if style.kind == LayerStyleKind.STROKE:
                    self._paint_stroke(painter, text_path, style, under_text=True)
            painter.restore()
            return

        for style in reversed(styles):
            if self._is_outside_stroke(style):
                self._paint_stroke(painter, text_path, style, under_text=True)

        self._paint_text_fill(painter, text_path, source_rect, fill_color)

        for style in reversed(styles):
            if self._is_outside_stroke(style):
                continue
            if style.kind == LayerStyleKind.STROKE:
                self._paint_stroke(painter, text_path, style)
            elif style.kind in (
                LayerStyleKind.COLOR_OVERLAY,
                LayerStyleKind.GRADIENT_OVERLAY,
            ):
                self._paint_overlay(painter, text_path, source_rect, style)
        painter.restore()

    def _paint_text_fill(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        source_rect: QRectF,
        color: QColor,
    ) -> None:
        painter.save()
        painter.setClipRect(source_rect)
        painter.fillPath(text_path, QColor(color))
        painter.restore()

    def _paint_stroke(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        style: LayerStyle,
        *,
        under_text: bool = False,
    ) -> None:
        size = max(0, min(500, int(style.settings.get("size", 3))))
        opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
        if size <= 0 or opacity <= 0:
            return

        position = str(style.settings.get("position", "outside"))
        stroke_path = self._stroke_outline_path(text_path, float(size), position, under_text=under_text)
        if stroke_path.isEmpty():
            return

        painter.save()
        painter.setOpacity(opacity)
        painter.fillPath(stroke_path, self._style_fill(style, stroke_path.boundingRect()))
        painter.restore()

    def _paint_overlay(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        source_rect: QRectF,
        style: LayerStyle,
    ) -> None:
        opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
        if opacity <= 0:
            return

        fill_rect = text_path.boundingRect().intersected(source_rect)
        if fill_rect.isEmpty():
            return

        painter.save()
        painter.setClipRect(source_rect)
        painter.setClipPath(text_path, Qt.ClipOperation.IntersectClip)
        painter.setOpacity(opacity)
        painter.fillRect(fill_rect, self._style_fill(style, fill_rect))
        painter.restore()

    def _stroke_outline_path(
        self,
        text_path: QPainterPath,
        size: float,
        position: str,
        *,
        under_text: bool = False,
    ) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setCurveThreshold(0.05)

        if position == "center":
            stroker.setWidth(size)
            stroke = stroker.createStroke(text_path)
            stroke.setFillRule(Qt.FillRule.WindingFill)
            return stroke

        stroker.setWidth(size * 2.0)
        outline = stroker.createStroke(text_path)
        outline.setFillRule(Qt.FillRule.WindingFill)
        if under_text:
            return outline
        if position == "inside":
            stroke = outline.intersected(text_path)
            stroke.setFillRule(Qt.FillRule.WindingFill)
            return stroke
        stroke = outline.subtracted(text_path)
        stroke.setFillRule(Qt.FillRule.WindingFill)
        return stroke

    def _style_fill(self, style: LayerStyle, rect: QRectF):
        if style.kind == LayerStyleKind.GRADIENT_OVERLAY or str(style.settings.get("fill_type", "solid")) == "gradient":
            return self._gradient_renderer.brush_for_rect(gradient_from_settings(style.settings), rect)

        color = QColor(str(style.settings.get("color", "#36c28f")))
        return color if color.isValid() else QColor("#36c28f")

    def _visible_enabled_styles(self, layer: LayerModel) -> list[LayerStyle]:
        if not layer.styles.visible:
            return []
        return [style for style in layer.styles.styles if style.enabled and style.visible]

    def _is_outside_stroke(self, style: LayerStyle) -> bool:
        return style.kind == LayerStyleKind.STROKE and str(style.settings.get("position", "outside")) == "outside"

    def _configure_painter(self, painter: QPainter, anti_alias: TextAntiAliasMode) -> None:
        enabled = anti_alias != TextAntiAliasMode.SHARP
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, enabled)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, enabled)
