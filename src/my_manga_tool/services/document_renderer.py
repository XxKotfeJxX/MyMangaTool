from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil, cos, radians, sin

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QBitmap, QColor, QImage, QPainter, QPainterPath, QPainterPathStroker, QRegion

from ..models.document import DocumentModel
from ..models.gradient import gradient_from_settings
from ..models.glow import glow_padding
from ..models.layer import LayerModel
from ..models.layer_style import LayerStyle, LayerStyleKind
from .glow_renderer import GlowRenderer, composition_mode_for_blend
from .gradient_renderer import GradientRenderer
from .text_layer_vector_renderer import TextLayerVectorRenderer
from .text_engine import TextEngine


EXACT_STROKE_RADIUS = 16


@dataclass(frozen=True)
class LayerPaintPass:
    image: QImage
    composition_mode: QPainter.CompositionMode


@dataclass(frozen=True)
class LayerRender:
    image: QImage
    padding: int
    source_width: int
    source_height: int
    paint_passes: tuple[LayerPaintPass, ...] = ()

    def flattened_image(self) -> QImage:
        if not self.paint_passes:
            return self.image

        flattened = QImage(
            self.image.size(),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        flattened.fill(Qt.GlobalColor.transparent)
        painter = QPainter(flattened)
        for paint_pass in self.paint_passes:
            # A standalone thumbnail has no document backdrop. SourceOver
            # preserves the visible effect while live painting uses each
            # pass's real blend mode against the canvas.
            painter.drawImage(0, 0, paint_pass.image)
        painter.drawImage(0, 0, self.image)
        painter.end()
        return flattened


class DocumentRenderer:
    def __init__(self) -> None:
        self._text_engine = TextEngine()
        self._gradient_renderer = GradientRenderer()
        self._glow_renderer = GlowRenderer()
        self._text_vector_renderer = TextLayerVectorRenderer()

    def render_composite(self, document: DocumentModel) -> QImage:
        image = QImage(
            document.canvas_width,
            document.canvas_height,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(QColor("#ffffff"))

        painter = QPainter(image)
        self._configure_painter(painter)
        clipping_base = QImage()
        clipping_scope: tuple[str, ...] = ()
        clipping_base_active = False
        clipping_base_visible = False
        # Keep hidden layers in the sequence.  Visibility is part of clipping
        # stack semantics: a visible clipped layer must not become an ordinary
        # painted layer merely because its base is hidden.
        ordered_layers = list(reversed(document.layers))
        for index, layer in enumerate(ordered_layers):
            scope = tuple(group.id for group in layer.group_path)
            if (
                layer.clipping
                and clipping_base_active
                and scope == clipping_scope
            ):
                if not clipping_base_visible or not layer.effective_visible:
                    continue
                clipped_canvas = self._layer_canvas_for_clipping(document, layer)
                mask_painter = QPainter(clipped_canvas)
                mask_painter.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_DestinationIn
                )
                mask_painter.drawImage(0, 0, clipping_base)
                mask_painter.end()
                painter.save()
                painter.setCompositionMode(composition_mode_for_blend(layer.blend_mode))
                painter.drawImage(0, 0, clipped_canvas)
                painter.restore()
            else:
                if layer.effective_visible:
                    self.paint_layer(
                        painter,
                        layer,
                        opacity_multiplier=layer.ancestor_opacity,
                    )
                next_layer = (
                    ordered_layers[index + 1]
                    if index + 1 < len(ordered_layers)
                    else None
                )
                next_scope = (
                    tuple(group.id for group in next_layer.group_path)
                    if next_layer is not None
                    else ()
                )
                if (
                    next_layer is not None
                    and next_layer.clipping
                    and next_scope == scope
                ):
                    clipping_base_active = True
                    clipping_base_visible = layer.effective_visible
                    clipping_base = (
                        self._layer_canvas_for_clipping(
                            document,
                            layer,
                            include_styles=False,
                        )
                        if clipping_base_visible
                        else QImage()
                    )
                    clipping_scope = scope
                else:
                    clipping_base = QImage()
                    clipping_scope = ()
                    clipping_base_active = False
                    clipping_base_visible = False
        painter.end()
        return image

    def _layer_canvas_for_clipping(
        self,
        document: DocumentModel,
        layer: LayerModel,
        *,
        include_styles: bool = True,
    ) -> QImage:
        canvas = QImage(
            document.canvas_width,
            document.canvas_height,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        self._configure_painter(painter)
        # Blend modes require an existing backdrop. Render the isolated source
        # normally, then apply its real mode when it is composited above.
        isolated = replace(layer, blend_mode="normal")
        self.paint_layer(
            painter,
            isolated,
            include_styles=include_styles,
            opacity_multiplier=layer.ancestor_opacity,
        )
        painter.end()
        return canvas

    def render_layer_canvas(self, document: DocumentModel, layer: LayerModel) -> QImage:
        image = QImage(
            document.canvas_width,
            document.canvas_height,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)

        painter = QPainter(image)
        self._configure_painter(painter)
        self.paint_layer(painter, layer, include_styles=False)
        painter.end()
        return image

    def layer_render(self, layer: LayerModel, include_styles: bool = True) -> LayerRender:
        image = self._clipped_layer_image(layer, self._layer_image(layer))
        if image.isNull():
            return LayerRender(image, 0, 0, 0)

        if not include_styles:
            return LayerRender(
                self._image_with_opacity(image, layer.fill_opacity),
                0,
                image.width(),
                image.height(),
            )

        padding = self._style_padding(layer)
        styled_image, paint_passes = self._styled_layer_render(layer, image, padding)
        return LayerRender(
            styled_image,
            padding,
            image.width(),
            image.height(),
            paint_passes,
        )

    def layer_display_image(self, layer: LayerModel) -> QImage:
        return self.layer_render(layer).flattened_image()

    def layer_style_effects_render(self, layer: LayerModel) -> LayerRender:
        image = self._clipped_layer_image(layer, self._layer_image(layer))
        if image.isNull():
            return LayerRender(image, 0, 0, 0)

        padding = self._style_padding(layer)
        if not self._visible_enabled_styles(layer):
            empty = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            empty.fill(Qt.GlobalColor.transparent)
            return LayerRender(empty, 0, image.width(), image.height())

        return LayerRender(
            self._style_effects_image(layer, image, padding),
            padding,
            image.width(),
            image.height(),
        )

    def style_padding(self, layer: LayerModel) -> int:
        return self._style_padding(layer)

    def layer_draw_rect(self, layer: LayerModel, render: LayerRender | None = None) -> QRectF:
        render = render or self.layer_render(layer)
        transform = layer.transform
        width = max(0.01, abs(transform.width))
        height = max(0.01, abs(transform.height))
        source_width = max(1, render.source_width)
        source_height = max(1, render.source_height)
        pad_x = render.padding * width / source_width
        pad_y = render.padding * height / source_height
        return QRectF(
            -width / 2 - pad_x,
            -height / 2 - pad_y,
            width + pad_x * 2,
            height + pad_y * 2,
        )

    def layer_content_draw_rect(self, layer: LayerModel, render: LayerRender | None = None) -> QRectF:
        render = render or self.layer_render(layer)
        focus = self._source_focus_rect(layer, render)
        if focus is None:
            return self.layer_draw_rect(layer, LayerRender(render.image, 0, render.source_width, render.source_height))
        return self._source_rect_to_local_rect(layer, render, focus)

    def layer_content_bounds(self, layer: LayerModel, render: LayerRender | None = None) -> QRectF:
        render = render or self.layer_render(layer)
        local_rect = self.layer_content_draw_rect(layer, render)
        return self._transformed_local_rect_bounds(layer, local_rect)

    def layer_visual_bounds(self, layer: LayerModel, render: LayerRender | None = None) -> QRectF:
        if render is None:
            image = self._layer_image(layer)
            if image.isNull():
                return layer.bounds
            render = LayerRender(
                image,
                self._style_padding(layer),
                image.width(),
                image.height(),
            )

        if render.source_width <= 0 or render.source_height <= 0:
            return layer.bounds
        focus = self._source_focus_rect(layer, render)
        if focus is not None:
            width = max(0.01, abs(layer.transform.width))
            height = max(0.01, abs(layer.transform.height))
            pad_x = render.padding * width / max(1, render.source_width)
            pad_y = render.padding * height / max(1, render.source_height)
            local_rect = self._source_rect_to_local_rect(layer, render, focus).adjusted(
                -pad_x,
                -pad_y,
                pad_x,
                pad_y,
            )
        else:
            local_rect = self.layer_draw_rect(layer, render)
        return self._transformed_local_rect_bounds(layer, local_rect)

    def paint_layer(
        self,
        painter: QPainter,
        layer: LayerModel,
        include_styles: bool = True,
        opacity_multiplier: float = 1.0,
    ) -> None:
        if layer.kind == "text" and layer.text is not None and layer.clip_path is None:
            self._paint_text_layer_vector(
                painter,
                layer,
                include_styles,
                opacity_multiplier,
            )
            return

        render = self.layer_render(layer, include_styles)
        if render.image.isNull():
            return

        transform = layer.transform
        x_sign = -1 if transform.width < 0 else 1
        y_sign = -1 if transform.height < 0 else 1

        painter.save()
        painter.setOpacity(
            max(0.0, min(1.0, layer.opacity * opacity_multiplier))
        )
        layer_composition = composition_mode_for_blend(layer.blend_mode)
        painter.setCompositionMode(layer_composition)
        painter.translate(transform.center_x, transform.center_y)
        painter.rotate(transform.rotation_degrees)
        painter.scale(x_sign, y_sign)
        draw_rect = self.layer_draw_rect(layer, render)
        if render.paint_passes:
            for paint_pass in render.paint_passes:
                painter.setCompositionMode(paint_pass.composition_mode)
                painter.drawImage(draw_rect, paint_pass.image)
            painter.setCompositionMode(layer_composition)
            painter.drawImage(draw_rect, render.image)
        else:
            painter.drawImage(draw_rect, render.image)
        painter.restore()

    def _paint_text_layer_vector(
        self,
        painter: QPainter,
        layer: LayerModel,
        include_styles: bool,
        opacity_multiplier: float = 1.0,
    ) -> None:
        transform = layer.transform
        width = max(0.01, abs(transform.width))
        height = max(0.01, abs(transform.height))
        source_size = QSize(max(1, round(width)), max(1, round(height)))
        x_sign = -1 if transform.width < 0 else 1
        y_sign = -1 if transform.height < 0 else 1

        painter.save()
        painter.setOpacity(
            max(0.0, min(1.0, layer.opacity * opacity_multiplier))
        )
        painter.setCompositionMode(composition_mode_for_blend(layer.blend_mode))
        painter.translate(transform.center_x, transform.center_y)
        painter.rotate(transform.rotation_degrees)
        painter.scale(x_sign, y_sign)
        painter.translate(-width / 2, -height / 2)
        painter.scale(width / source_size.width(), height / source_size.height())
        self._text_vector_renderer.paint_layer(
            painter,
            layer,
            source_size,
            include_styles=include_styles,
        )
        painter.restore()

    def _configure_painter(self, painter: QPainter) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    def _layer_image(self, layer: LayerModel) -> QImage:
        if layer.kind == "text" and layer.text is not None:
            return self._text_engine.ensure_layer_cache(layer)
        return layer.image

    def _clipped_layer_image(self, layer: LayerModel, image: QImage) -> QImage:
        if image.isNull():
            return image

        clipped = image.copy()
        if layer.clip_path is not None and not layer.clip_path.isEmpty():
            painter = QPainter(clipped)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.fillPath(layer.clip_path, QColor(0, 0, 0, 255))
            painter.end()

        mask = layer.mask
        if mask is not None and not mask.disabled:
            mask_image = mask.preview_image()
            if not mask_image.isNull():
                if mask_image.size() != clipped.size():
                    mask_image = mask_image.scaled(
                        clipped.size(),
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                painter = QPainter(clipped)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                painter.drawImage(0, 0, mask_image)
                painter.end()
        return clipped

    def _source_focus_rect(self, layer: LayerModel, render: LayerRender) -> QRectF | None:
        if layer.clip_path is None or layer.clip_path.isEmpty():
            return None
        source_rect = QRectF(0, 0, max(1, render.source_width), max(1, render.source_height))
        focus = layer.clip_path.boundingRect().intersected(source_rect)
        return focus.normalized() if not focus.isEmpty() else None

    def _source_rect_to_local_rect(self, layer: LayerModel, render: LayerRender, source_rect: QRectF) -> QRectF:
        transform = layer.transform
        source_width = max(1, render.source_width)
        source_height = max(1, render.source_height)
        width = max(0.01, abs(transform.width))
        height = max(0.01, abs(transform.height))
        x_scale = width / source_width
        y_scale = height / source_height
        return QRectF(
            -width / 2 + source_rect.left() * x_scale,
            -height / 2 + source_rect.top() * y_scale,
            source_rect.width() * x_scale,
            source_rect.height() * y_scale,
        )

    def _styled_layer_render(
        self,
        layer: LayerModel,
        image: QImage,
        padding: int,
    ) -> tuple[QImage, tuple[LayerPaintPass, ...]]:
        if not layer.styles.visible or not layer.styles.has_styles:
            return self._image_with_opacity(image, layer.fill_opacity), ()

        effect_base = self._expanded_image(image, padding)
        foreground = self._expanded_image(
            self._image_with_opacity(image, layer.fill_opacity),
            padding,
        )
        self._paint_style_effects(
            foreground,
            effect_base,
            layer,
            padding,
            blend_with_base=True,
            include_outer_glow=False,
        )

        external_passes: list[LayerPaintPass] = []
        for style in reversed(self._visible_enabled_styles(layer)):
            if style.kind != LayerStyleKind.OUTER_GLOW:
                continue
            effect = self._style_effect_image(effect_base, style, layer, padding)
            if effect is None or effect.isNull():
                continue
            external_passes.append(
                LayerPaintPass(
                    effect,
                    composition_mode_for_blend(
                        str(style.settings.get("blend_mode", "normal"))
                    ),
                )
            )

        if not external_passes:
            return foreground, ()

        # Keep only the live passes. A flattened duplicate is created lazily
        # by LayerRender.flattened_image() for thumbnails/drag ghosts.
        return foreground, tuple(external_passes)

    def _image_with_opacity(self, image: QImage, opacity: float) -> QImage:
        normalized = max(0.0, min(1.0, float(opacity)))
        if normalized >= 0.999999:
            return image.copy()
        result = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        painter.setOpacity(normalized)
        painter.drawImage(0, 0, image)
        painter.end()
        return result

    def _style_effects_image(self, layer: LayerModel, image: QImage, padding: int) -> QImage:
        base = self._expanded_image(image, padding)
        effects = QImage(base.size(), QImage.Format.Format_ARGB32_Premultiplied)
        effects.fill(Qt.GlobalColor.transparent)
        self._paint_style_effects(effects, base, layer, padding, blend_with_base=False)
        return effects

    def _paint_style_effects(
        self,
        target: QImage,
        base: QImage,
        layer: LayerModel,
        padding: int,
        blend_with_base: bool,
        include_outer_glow: bool = True,
    ) -> None:
        styles = self._visible_enabled_styles(layer)
        if not styles:
            return

        painter = QPainter(target)
        self._configure_painter(painter)
        for style in reversed(styles):
            if style.kind == LayerStyleKind.OUTER_GLOW and not include_outer_glow:
                continue
            if style.kind in (LayerStyleKind.COLOR_OVERLAY, LayerStyleKind.GRADIENT_OVERLAY):
                if blend_with_base:
                    self._paint_overlay_style_effect(painter, base, style)
                else:
                    self._paint_overlay_effect_image(painter, base, style)
                continue
            effect = self._style_effect_image(base, style, layer, padding)
            if effect is not None and not effect.isNull():
                painter.save()
                if style.kind == LayerStyleKind.OUTER_GLOW and blend_with_base:
                    # Outer Glow is part of the backdrop for this layer. Using
                    # DestinationOver preserves semitransparent source pixels
                    # and keeps the glow out of the opaque content.
                    painter.setCompositionMode(
                        QPainter.CompositionMode.CompositionMode_DestinationOver
                    )
                elif style.kind in (LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW):
                    painter.setCompositionMode(
                        composition_mode_for_blend(
                            str(style.settings.get("blend_mode", "normal"))
                        )
                    )
                painter.drawImage(0, 0, effect)
                painter.restore()
        painter.end()

    def _paint_overlay_style_effect(self, painter: QPainter, base: QImage, style: LayerStyle) -> None:
        opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
        if opacity <= 0:
            return

        fill = self._overlay_fill(base, style)
        if fill is None:
            return

        painter.save()
        painter.setClipRegion(QRegion(QBitmap.fromImage(base.createAlphaMask())))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        painter.setOpacity(opacity)
        painter.fillRect(base.rect(), fill)
        painter.restore()

    def _paint_overlay_effect_image(self, painter: QPainter, base: QImage, style: LayerStyle) -> None:
        opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
        if opacity <= 0:
            return

        effect = self._overlay_fill_effect_image(base, style)
        if effect.isNull():
            return

        painter.save()
        painter.setOpacity(opacity)
        painter.drawImage(0, 0, effect)
        painter.restore()

    def _style_effect_image(
        self,
        base: QImage,
        style: LayerStyle,
        layer: LayerModel,
        padding: int,
    ) -> QImage | None:
        if style.kind == LayerStyleKind.COLOR_OVERLAY:
            return self._overlay_fill_effect_image(base, style)
        if style.kind == LayerStyleKind.GRADIENT_OVERLAY:
            return self._overlay_fill_effect_image(base, style)
        if style.kind == LayerStyleKind.STROKE:
            if layer.kind == "text" and layer.text is not None and layer.clip_path is None:
                return self._text_stroke_effect_image(layer, base, style, padding)
            return self._stroke_effect_image(base, style)
        if style.kind in (LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW):
            return self._glow_effect_image(base, style, layer)
        return None

    def _glow_effect_image(
        self,
        base: QImage,
        style: LayerStyle,
        layer: LayerModel,
    ) -> QImage:
        source_mask = self._alpha_mask_image(base)
        return self._glow_renderer.render(
            source_mask,
            style,
            seed=f"{layer.id}:{style.id}",
        )

    def _visible_enabled_styles(self, layer: LayerModel) -> list[LayerStyle]:
        if not layer.styles.visible:
            return []
        return [style for style in layer.styles.styles if style.enabled and style.visible]

    def _expanded_image(self, image: QImage, padding: int) -> QImage:
        if padding <= 0:
            return image.copy()

        expanded = QImage(
            image.width() + padding * 2,
            image.height() + padding * 2,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        expanded.fill(Qt.GlobalColor.transparent)
        painter = QPainter(expanded)
        painter.drawImage(padding, padding, image)
        painter.end()
        return expanded

    def _style_padding(self, layer: LayerModel) -> int:
        if not layer.styles.visible or not layer.styles.has_styles:
            return 0

        padding = 0
        for style in layer.styles.styles:
            if not style.enabled or not style.visible:
                continue
            if style.kind == LayerStyleKind.OUTER_GLOW:
                try:
                    opacity = float(style.settings.get("opacity", 75))
                except (TypeError, ValueError):
                    opacity = 75.0
                if opacity > 0:
                    padding = max(padding, ceil(glow_padding(style.settings)))
                continue
            if style.kind != LayerStyleKind.STROKE:
                continue
            size = max(0, min(500, int(style.settings.get("size", 3))))
            opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
            if size <= 0 or opacity <= 0:
                continue
            position = str(style.settings.get("position", "outside"))
            if position == "outside":
                padding = max(padding, size)
            elif position == "center":
                padding = max(padding, ceil(size / 2))
        return padding

    def _transformed_local_rect_bounds(self, layer: LayerModel, local_rect: QRectF) -> QRectF:
        transform = layer.transform
        angle = radians(transform.rotation_degrees)
        angle_cos = cos(angle)
        angle_sin = sin(angle)
        corners = (
            local_rect.topLeft(),
            local_rect.topRight(),
            local_rect.bottomRight(),
            local_rect.bottomLeft(),
        )
        points = [
            QPointF(
                transform.center_x + point.x() * angle_cos - point.y() * angle_sin,
                transform.center_y + point.x() * angle_sin + point.y() * angle_cos,
            )
            for point in corners
        ]
        min_x = min(point.x() for point in points)
        max_x = max(point.x() for point in points)
        min_y = min(point.y() for point in points)
        max_y = max(point.y() for point in points)
        return QRectF(QPointF(min_x, min_y), QPointF(max_x, max_y)).normalized()

    def _stroke_effect_image(self, image: QImage, style: LayerStyle) -> QImage:
        size = max(0, min(500, int(style.settings.get("size", 3))))
        opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
        if size <= 0 or opacity <= 0:
            effect = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            effect.fill(Qt.GlobalColor.transparent)
            return effect

        position = str(style.settings.get("position", "outside"))
        source_mask = self._alpha_mask_image(image)
        content_bounds = self._alpha_bounds(source_mask)
        if content_bounds is None:
            effect = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            effect.fill(Qt.GlobalColor.transparent)
            return effect

        operation_bounds = self._stroke_operation_bounds(content_bounds, size, position, source_mask.rect())
        source_region = source_mask.copy(operation_bounds)
        if source_region.isNull():
            effect = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            effect.fill(Qt.GlobalColor.transparent)
            return effect

        if position == "outside":
            stroke_mask = self._dilated_alpha_image(source_region, size)
            painter = QPainter(stroke_mask)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(0, 0, source_region)
        elif position == "center":
            outside_size, inside_size = self._center_stroke_sizes(size)
            stroke_mask = self._dilated_alpha_image(source_region, outside_size)
            eroded = self._eroded_alpha_image(source_region, inside_size)
            painter = QPainter(stroke_mask)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(0, 0, eroded)
        elif position == "inside":
            stroke_mask = source_region.copy()
            eroded = self._eroded_alpha_image(source_region, size)
            painter = QPainter(stroke_mask)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(0, 0, eroded)
        else:
            stroke_mask = self._dilated_alpha_image(source_region, size)
            painter = QPainter(stroke_mask)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(0, 0, source_region)
        painter.end()

        style_bounds = self._stroke_style_bounds(content_bounds, size, position, operation_bounds)
        local_style_bounds = style_bounds.translated(-operation_bounds.left(), -operation_bounds.top())
        stroke_region = self._filled_alpha_mask(stroke_mask, style, local_style_bounds)
        stroke = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
        stroke.fill(Qt.GlobalColor.transparent)
        painter = QPainter(stroke)
        painter.drawImage(operation_bounds.topLeft(), stroke_region)
        painter.end()

        result = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        self._configure_painter(painter)
        painter.setOpacity(opacity)
        painter.drawImage(0, 0, stroke)
        painter.end()
        return result

    def _text_stroke_effect_image(
        self,
        layer: LayerModel,
        image: QImage,
        style: LayerStyle,
        padding: int,
    ) -> QImage:
        size = max(0, min(500, int(style.settings.get("size", 3))))
        opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
        if size <= 0 or opacity <= 0 or layer.text is None:
            effect = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            effect.fill(Qt.GlobalColor.transparent)
            return effect

        source_size = QSize(
            max(1, image.width() - padding * 2),
            max(1, image.height() - padding * 2),
        )
        text_path = self._text_engine.render_path(layer.text, source_size)
        if text_path.isEmpty():
            effect = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            effect.fill(Qt.GlobalColor.transparent)
            return effect
        text_path.translate(padding, padding)

        position = str(style.settings.get("position", "outside"))
        stroke_path = self._text_stroke_outline_path(text_path, size, position)
        if stroke_path.isEmpty():
            effect = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
            effect.fill(Qt.GlobalColor.transparent)
            return effect

        mask = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
        mask.fill(Qt.GlobalColor.transparent)
        painter = QPainter(mask)
        self._configure_painter(painter)
        painter.fillPath(stroke_path, QColor("#ffffff"))
        if position == "outside":
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.fillPath(text_path, QColor("#ffffff"))
        elif position == "inside":
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.fillPath(text_path, QColor("#ffffff"))
        painter.end()

        style_bounds = stroke_path.boundingRect().intersected(QRectF(image.rect())).adjusted(-0.5, -0.5, 0.5, 0.5)
        stroke = self._filled_alpha_mask(mask, style, style_bounds)
        result = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
        result.fill(Qt.GlobalColor.transparent)
        painter = QPainter(result)
        painter.setOpacity(opacity)
        painter.drawImage(0, 0, stroke)
        painter.end()
        return result

    def _text_stroke_outline_path(self, text_path: QPainterPath, size: int, position: str) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)

        if position == "center":
            stroker.setWidth(float(size))
            return stroker.createStroke(text_path)

        stroker.setWidth(float(size * 2))
        return stroker.createStroke(text_path)

    def _alpha_mask_image(self, image: QImage) -> QImage:
        mask = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
        mask.fill(Qt.GlobalColor.transparent)
        painter = QPainter(mask)
        painter.fillRect(mask.rect(), QColor("#ffffff"))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, image)
        painter.end()
        return mask

    def _dilated_alpha_image(self, source_mask: QImage, size: int) -> QImage:
        if size > EXACT_STROKE_RADIUS:
            return self._scaled_stroke_operation(source_mask, size, self._dilated_alpha_image)

        stroke = QImage(source_mask.size(), QImage.Format.Format_ARGB32_Premultiplied)
        stroke.fill(Qt.GlobalColor.transparent)
        painter = QPainter(stroke)
        self._configure_painter(painter)
        for dx, dy in self._stroke_offsets(size):
            painter.drawImage(dx, dy, source_mask)
        painter.end()
        return stroke

    def _eroded_alpha_image(self, source_mask: QImage, size: int) -> QImage:
        if size > EXACT_STROKE_RADIUS:
            return self._scaled_stroke_operation(source_mask, size, self._eroded_alpha_image)

        eroded = source_mask.copy()
        painter = QPainter(eroded)
        self._configure_painter(painter)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        for dx, dy in self._stroke_offsets(size):
            painter.drawImage(dx, dy, source_mask)
        painter.end()
        return eroded

    def _scaled_stroke_operation(self, source_mask: QImage, size: int, operation) -> QImage:
        scale = max(2, ceil(size / EXACT_STROKE_RADIUS))
        small_width = max(1, ceil(source_mask.width() / scale))
        small_height = max(1, ceil(source_mask.height() / scale))
        small_radius = max(1, ceil(size / scale))
        small = source_mask.scaled(
            small_width,
            small_height,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        processed = operation(small, small_radius)
        return processed.scaled(
            source_mask.width(),
            source_mask.height(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    @staticmethod
    @lru_cache(maxsize=64)
    def _stroke_offsets(size: int) -> tuple[tuple[int, int], ...]:
        return tuple(
            (dx, dy)
            for dx in range(-size, size + 1)
            for dy in range(-size, size + 1)
            if dx * dx + dy * dy <= size * size
        )

    def _filled_alpha_mask(self, mask: QImage, style: LayerStyle, gradient_rect: QRectF) -> QImage:
        filled = QImage(mask.size(), QImage.Format.Format_ARGB32_Premultiplied)
        filled.fill(Qt.GlobalColor.transparent)

        painter = QPainter(filled)
        fill_type = str(style.settings.get("fill_type", "solid"))
        if fill_type == "gradient":
            painter.fillRect(
                filled.rect(),
                self._gradient_renderer.brush_for_rect(
                    gradient_from_settings(style.settings),
                    gradient_rect,
                ),
            )
        else:
            painter.fillRect(filled.rect(), QColor(str(style.settings.get("color", "#36c28f"))))

        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, mask)
        painter.end()
        return filled

    def _overlay_fill_effect_image(self, image: QImage, style: LayerStyle) -> QImage:
        effect = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
        effect.fill(Qt.GlobalColor.transparent)

        mask = self._alpha_mask_image(image)
        fill = self._overlay_fill(image, style, mask)
        if fill is None:
            return effect

        painter = QPainter(effect)
        painter.fillRect(effect.rect(), fill)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, mask)
        painter.end()
        return effect

    def _overlay_fill(self, image: QImage, style: LayerStyle, mask: QImage | None = None):
        if style.kind == LayerStyleKind.GRADIENT_OVERLAY:
            source_mask = mask or self._alpha_mask_image(image)
            content_bounds = self._alpha_bounds(source_mask)
            if content_bounds is None:
                return None
            return self._gradient_renderer.brush_for_rect(
                gradient_from_settings(style.settings),
                QRectF(content_bounds).adjusted(-0.5, -0.5, 0.5, 0.5),
            )

        color = QColor(str(style.settings.get("color", "#36c28f")))
        if not color.isValid():
            color = QColor("#36c28f")
        return color

    def _stroke_style_bounds(self, content_bounds: QRect, size: int, position: str, limit: QRect) -> QRectF:
        if position == "inside":
            bounds = QRect(content_bounds)
        elif position == "center":
            outside_size, _inside_size = self._center_stroke_sizes(size)
            bounds = content_bounds.adjusted(-outside_size, -outside_size, outside_size, outside_size)
        else:
            bounds = content_bounds.adjusted(-size, -size, size, size)
        return QRectF(bounds.intersected(limit)).adjusted(-0.5, -0.5, 0.5, 0.5)

    def _stroke_operation_bounds(self, content_bounds: QRect, size: int, position: str, limit: QRect) -> QRect:
        if position == "inside":
            bounds = QRect(content_bounds)
        elif position == "center":
            outside_size, _inside_size = self._center_stroke_sizes(size)
            bounds = content_bounds.adjusted(-outside_size, -outside_size, outside_size, outside_size)
        else:
            bounds = content_bounds.adjusted(-size, -size, size, size)
        return bounds.intersected(limit)

    def _center_stroke_sizes(self, size: int) -> tuple[int, int]:
        outside_size = ceil(size / 2)
        inside_size = max(0, size - outside_size)
        return outside_size, inside_size

    def _alpha_bounds(self, image: QImage) -> QRect | None:
        if image.isNull():
            return None

        source = image
        if source.format() != QImage.Format.Format_ARGB32_Premultiplied:
            source = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

        width = source.width()
        height = source.height()
        bytes_per_line = source.bytesPerLine()
        bits = source.constBits()

        min_x = width
        min_y = height
        max_x = -1
        max_y = -1

        for y in range(height):
            row_offset = y * bytes_per_line
            alpha = bytes(bits[row_offset + 3 : row_offset + width * 4 : 4])
            trimmed_left = alpha.lstrip(b"\x00")
            if not trimmed_left:
                continue
            first_x = width - len(trimmed_left)
            last_x = len(alpha.rstrip(b"\x00")) - 1
            if first_x >= 0 and last_x >= first_x:
                min_x = min(min_x, first_x)
                max_x = max(max_x, last_x)
                min_y = min(min_y, y)
                max_y = y

        if max_x < 0 or max_y < 0:
            return None
        return QRect(QPoint(min_x, min_y), QPoint(max_x, max_y)).normalized()
