from __future__ import annotations

from math import ceil, floor, hypot, sqrt

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPolygonF,
)

from ..models.gradient import gradient_from_settings
from ..models.glow import effective_glow_size, glow_padding
from ..models.layer import LayerModel
from ..models.layer_style import LayerStyle, LayerStyleKind
from ..models.text import TextAntiAliasMode
from .glow_renderer import GlowRenderer, composition_mode_for_blend
from .gradient_renderer import GradientRenderer
from .text_engine import TextEngine


OUTSIDE_STROKE_CACHE_LIMIT = 3
RASTER_OUTSIDE_STROKE_THRESHOLD = 5.0
WIDE_OUTSIDE_STROKE_SEAM_THRESHOLD = 30.0
LARGE_OUTSIDE_STROKE_THRESHOLD = 64.0
LARGE_OUTSIDE_STROKE_CACHE_LIMIT = 3
LARGE_OUTSIDE_STROKE_CACHE_BYTES = 32 * 1024 * 1024
LARGE_OUTSIDE_STROKE_MAX_PIXELS = 4_000_000
SMALL_OUTSIDE_STROKE_SEAM_COVER_WIDTH = 2.0
LARGE_OUTSIDE_STROKE_SEAM_COVER_WIDTH = 3.0


class TextLayerVectorRenderer:
    def __init__(self) -> None:
        self._text_engine = TextEngine()
        self._gradient_renderer = GradientRenderer()
        self._glow_renderer = GlowRenderer()
        self._outside_stroke_cache: list[tuple[QPainterPath, float, QPainterPath]] = []
        self._outside_segment_cache: list[tuple[QPainterPath, tuple[QPainterPath, ...]]] = []
        self._outside_polygon_cache: list[tuple[QPainterPath, tuple[QPolygonF, ...]]] = []
        self._large_outside_stroke_cache: list[
            tuple[
                QPainterPath,
                float,
                tuple[object, ...],
                bool,
                float,
                float,
                tuple[float, float, float, float],
                QRectF,
                QImage,
            ]
        ] = []
        self._glow_cache: list[
            tuple[
                QPainterPath,
                tuple[object, ...],
                bool,
                float,
                tuple[float, float, float, float],
                QRectF,
                QImage,
            ]
        ] = []
        self._interactive_transform = False
        self._interactive_device_scale: float | None = None

    def set_interactive_transform(self, active: bool) -> None:
        """Freeze expensive raster-effect resolution during a geometry gesture.

        Glyph paths and fills remain vector. Only already-raster effects such as
        wide strokes and glows keep the device scale captured on the first
        interactive frame, so moving, rotating, or resizing does not rebuild
        the same multi-megapixel buffer for every mouse event. The normal exact
        scale is restored as soon as the gesture finishes.
        """

        active = bool(active)
        if self._interactive_transform == active:
            return
        self._interactive_transform = active
        self._interactive_device_scale = None

    def paint_layer(
        self,
        painter: QPainter,
        layer: LayerModel,
        source_size: QSize,
        *,
        include_styles: bool = True,
        effects_only: bool = False,
        raster_clip_bounds: QRectF | None = None,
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
            fill_opacity=layer.fill_opacity,
            raster_clip_bounds=raster_clip_bounds,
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
        fill_opacity: float = 1.0,
        raster_clip_bounds: QRectF | None = None,
    ) -> None:
        painter.save()
        self._configure_painter(painter, anti_alias)
        seam_cover_width = self._outside_seam_cover_width(styles)
        if effects_only:
            for style in reversed(styles):
                if style.kind in (LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW):
                    self._paint_glow(
                        painter,
                        text_path,
                        style,
                        raster_clip_bounds,
                    )
                elif style.kind == LayerStyleKind.STROKE:
                    self._paint_stroke(
                        painter,
                        text_path,
                        style,
                        raster_clip_bounds,
                    )
            painter.restore()
            return

        normalized_fill_opacity = max(0.0, min(1.0, float(fill_opacity)))
        flatten_overlays = (
            normalized_fill_opacity >= 0.999999
            and self._can_flatten_overlays(styles)
        )
        rendered_fill = (
            self._flattened_overlay_fill(fill_color, text_path.boundingRect(), styles)
            if flatten_overlays
            else QColor(fill_color)
        )

        for style in reversed(styles):
            if style.kind == LayerStyleKind.OUTER_GLOW:
                self._paint_glow(
                    painter,
                    text_path,
                    style,
                    raster_clip_bounds,
                )
            elif self._is_outside_stroke(style):
                self._paint_stroke(
                    painter,
                    text_path,
                    style,
                    raster_clip_bounds,
                )

        painter.save()
        painter.setOpacity(painter.opacity() * normalized_fill_opacity)
        self._paint_text_fill(
            painter,
            text_path,
            source_rect,
            rendered_fill,
            seam_cover_width=seam_cover_width,
        )
        painter.restore()

        for style in reversed(styles):
            if self._is_outside_stroke(style):
                continue
            if style.kind == LayerStyleKind.STROKE:
                self._paint_stroke(
                    painter,
                    text_path,
                    style,
                    raster_clip_bounds,
                )
            elif style.kind == LayerStyleKind.INNER_GLOW:
                self._paint_glow(
                    painter,
                    text_path,
                    style,
                    raster_clip_bounds,
                )
            elif style.kind == LayerStyleKind.OUTER_GLOW:
                continue
            elif style.kind == LayerStyleKind.COLOR_OVERLAY:
                if flatten_overlays:
                    continue
                self._paint_overlay(
                    painter,
                    text_path,
                    source_rect,
                    style,
                    seam_cover_width=seam_cover_width,
                )
            elif style.kind == LayerStyleKind.GRADIENT_OVERLAY:
                if flatten_overlays:
                    continue
                self._paint_overlay(
                    painter,
                    text_path,
                    source_rect,
                    style,
                    seam_cover_width=seam_cover_width,
                )
        painter.restore()

    def _paint_text_fill(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        source_rect: QRectF,
        fill,
        *,
        seam_cover_width: float = 0.0,
    ) -> None:
        del source_rect
        painter.save()
        self._paint_path_fill(
            painter,
            text_path,
            fill,
            seam_cover_width=seam_cover_width,
        )
        painter.restore()

    def _paint_stroke(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        style: LayerStyle,
        raster_clip_bounds: QRectF | None = None,
    ) -> None:
        size = max(0, min(500, int(style.settings.get("size", 3))))
        opacity = self._style_opacity(style)
        if size <= 0 or opacity <= 0:
            return

        position = str(style.settings.get("position", "outside"))
        if position not in ("center", "inside") and size >= RASTER_OUTSIDE_STROKE_THRESHOLD:
            self._paint_large_outside_stroke(
                painter,
                text_path,
                float(size),
                style,
                opacity,
                raster_clip_bounds,
            )
            return

        stroke_path = self._stroke_outline_path(text_path, float(size), position)
        if stroke_path.isEmpty():
            return

        painter.save()
        painter.setOpacity(painter.opacity() * opacity)
        painter.fillPath(stroke_path, self._style_fill(style, stroke_path.boundingRect()))
        painter.restore()

    def _paint_overlay(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        source_rect: QRectF,
        style: LayerStyle,
        *,
        seam_cover_width: float = 0.0,
    ) -> None:
        opacity = self._style_opacity(style)
        if opacity <= 0:
            return

        del source_rect
        fill_rect = text_path.boundingRect()
        if fill_rect.isEmpty():
            return

        painter.save()
        painter.setOpacity(painter.opacity() * opacity)
        self._paint_path_fill(
            painter,
            text_path,
            self._style_fill(style, fill_rect),
            seam_cover_width=seam_cover_width,
        )
        painter.restore()

    def _paint_path_fill(
        self,
        painter: QPainter,
        path: QPainterPath,
        fill,
        *,
        seam_cover_width: float = 0.0,
    ) -> None:
        # Independently antialiased outside-stroke and text edges can leave a
        # one-pixel translucent seam even when both use the same color. A tiny
        # cosmetic overlap keeps the transition closed at every zoom level.
        brush = QBrush(fill)
        if seam_cover_width > 0:
            pen = QPen(brush, seam_cover_width)
            pen.setCosmetic(True)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.strokePath(path, pen)
        painter.fillPath(path, brush)

    def _outside_seam_cover_width(self, styles: list[LayerStyle]) -> float:
        largest = 0.0
        for style in styles:
            if not self._is_outside_stroke(style):
                continue
            try:
                largest = max(largest, float(style.settings.get("size", 0)))
            except (TypeError, ValueError):
                continue
        if largest >= WIDE_OUTSIDE_STROKE_SEAM_THRESHOLD:
            return LARGE_OUTSIDE_STROKE_SEAM_COVER_WIDTH
        if largest > 0:
            return SMALL_OUTSIDE_STROKE_SEAM_COVER_WIDTH
        return 0.0

    def _can_flatten_overlays(self, styles: list[LayerStyle]) -> bool:
        has_overlay = False
        gradient_count = 0
        for style in styles:
            if style.kind == LayerStyleKind.COLOR_OVERLAY:
                has_overlay = True
                if str(style.settings.get("blend_mode", "normal")) != "normal":
                    return False
            elif style.kind == LayerStyleKind.GRADIENT_OVERLAY:
                has_overlay = True
                if str(style.settings.get("blend_mode", "normal")) != "normal":
                    return False
                gradient_count += 1
                if gradient_count > 1:
                    return False
            elif style.kind == LayerStyleKind.INNER_GLOW:
                return False
            elif style.kind == LayerStyleKind.STROKE and not self._is_outside_stroke(style):
                # Preserve ordering when an inside/center stroke can be above
                # or below the overlay in the style stack.
                return False
        return has_overlay

    def _flattened_overlay_fill(
        self,
        base_color: QColor,
        fill_rect: QRectF,
        styles: list[LayerStyle],
    ):
        result = QColor(base_color)
        for style in reversed(styles):
            opacity = self._style_opacity(style)
            if opacity <= 0:
                continue

            if style.kind == LayerStyleKind.COLOR_OVERLAY:
                overlay = self._style_color(style)
                if isinstance(result, QColor):
                    result = self._blend_overlay_color(result, overlay, opacity)
                else:
                    for position, color in result.stops():
                        result.setColorAt(
                            position,
                            self._blend_overlay_color(color, overlay, opacity),
                        )
                continue

            if style.kind == LayerStyleKind.GRADIENT_OVERLAY:
                # _can_flatten_overlays permits at most one gradient, so the
                # accumulated fill is still solid here. Blend each sampled
                # stop with that solid base and keep the gradient geometry.
                gradient = self._gradient_renderer.brush_for_rect(
                    gradient_from_settings(style.settings),
                    fill_rect,
                )
                for position, color in gradient.stops():
                    gradient.setColorAt(
                        position,
                        self._blend_overlay_color(result, color, opacity),
                    )
                result = gradient
        return result

    def _blend_overlay_color(
        self,
        base: QColor,
        overlay: QColor,
        opacity: float,
    ) -> QColor:
        amount = opacity * overlay.alphaF()
        if amount <= 0:
            return QColor(base)
        inverse = 1.0 - amount
        return QColor.fromRgbF(
            base.redF() * inverse + overlay.redF() * amount,
            base.greenF() * inverse + overlay.greenF() * amount,
            base.blueF() * inverse + overlay.blueF() * amount,
            base.alphaF(),
        )

    def _paint_large_outside_stroke(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        radius: float,
        style: LayerStyle,
        opacity: float,
        raster_clip_bounds: QRectF | None = None,
    ) -> None:
        full_bounds = text_path.boundingRect().adjusted(
            -radius - 2.0,
            -radius - 2.0,
            radius + 2.0,
            radius + 2.0,
        )
        render_bounds = self._raster_render_bounds(
            painter,
            full_bounds,
            raster_clip_bounds,
        )
        if render_bounds.isEmpty():
            return

        antialias = painter.testRenderHint(QPainter.RenderHint.Antialiasing)
        output_scale, stroke_scale = self._raster_scales(painter, render_bounds, radius)
        render_bounds = self._aligned_raster_bounds(render_bounds, output_scale)
        bounds_key = (
            round(render_bounds.x(), 4),
            round(render_bounds.y(), 4),
            round(render_bounds.width(), 4),
            round(render_bounds.height(), 4),
        )
        style_key = self._stroke_fill_signature(style)

        image = QImage()
        for index, entry in enumerate(self._large_outside_stroke_cache):
            (
                source,
                cached_radius,
                cached_style,
                cached_antialias,
                cached_output_scale,
                cached_stroke_scale,
                cached_bounds_key,
                cached_bounds,
                cached_image,
            ) = entry
            if (
                cached_radius == radius
                and cached_style == style_key
                and cached_antialias == antialias
                and cached_output_scale == output_scale
                and cached_stroke_scale == stroke_scale
                and cached_bounds_key == bounds_key
                and source == text_path
            ):
                cached_entry = self._large_outside_stroke_cache.pop(index)
                self._large_outside_stroke_cache.append(cached_entry)
                render_bounds = QRectF(cached_bounds)
                image = cached_image
                break

        if image.isNull():
            image = self._large_outside_stroke_image(
                text_path,
                radius,
                style,
                full_bounds,
                render_bounds,
                output_scale,
                stroke_scale,
                antialias,
            )
            if image.isNull():
                return
            self._large_outside_stroke_cache.append(
                (
                    QPainterPath(text_path),
                    radius,
                    style_key,
                    antialias,
                    output_scale,
                    stroke_scale,
                    bounds_key,
                    QRectF(render_bounds),
                    image,
                )
            )
            self._trim_large_stroke_cache()

        painter.save()
        painter.setOpacity(painter.opacity() * opacity)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(render_bounds, image)
        painter.restore()

    def _paint_glow(
        self,
        painter: QPainter,
        text_path: QPainterPath,
        style: LayerStyle,
        raster_clip_bounds: QRectF | None = None,
    ) -> None:
        size = effective_glow_size(style.settings)
        if size <= 0:
            return
        try:
            opacity = float(style.settings.get("opacity", 75))
        except (TypeError, ValueError):
            opacity = 75.0
        if opacity <= 0:
            return

        outer = style.kind == LayerStyleKind.OUTER_GLOW
        external_padding = glow_padding(style.settings) if outer else 0.0
        support = size + 2.0
        effect_bounds = text_path.boundingRect().adjusted(
            -external_padding,
            -external_padding,
            external_padding,
            external_padding,
        )
        visible_effect_bounds = self._raster_render_bounds(
            painter,
            effect_bounds,
            raster_clip_bounds,
        )
        if visible_effect_bounds.isEmpty():
            return
        # Keep enough source context around the visible destination. Cropping
        # directly to the viewport loses off-canvas glyphs whose Outer Glow is
        # still visible and creates false Inner edges at the crop boundary.
        render_bounds = visible_effect_bounds.adjusted(
            -support,
            -support,
            support,
            support,
        ).intersected(effect_bounds)

        antialias = painter.testRenderHint(QPainter.RenderHint.Antialiasing)
        output_scale, _unused = self._raster_scales(painter, render_bounds, size)
        render_bounds = self._aligned_raster_bounds(render_bounds, output_scale)
        bounds_key = (
            round(render_bounds.x(), 4),
            round(render_bounds.y(), 4),
            round(render_bounds.width(), 4),
            round(render_bounds.height(), 4),
        )
        style_key = self._generic_style_signature(style)

        image = QImage()
        for index, entry in enumerate(self._glow_cache):
            (
                source,
                cached_style,
                cached_antialias,
                cached_scale,
                cached_bounds_key,
                cached_bounds,
                cached_image,
            ) = entry
            if (
                source == text_path
                and cached_style == style_key
                and cached_antialias == antialias
                and cached_scale == output_scale
                and cached_bounds_key == bounds_key
            ):
                cached_entry = self._glow_cache.pop(index)
                self._glow_cache.append(cached_entry)
                render_bounds = QRectF(cached_bounds)
                image = cached_image
                break

        if image.isNull():
            mask = QImage(
                max(1, round(render_bounds.width() * output_scale)),
                max(1, round(render_bounds.height() * output_scale)),
                QImage.Format.Format_ARGB32_Premultiplied,
            )
            mask.fill(Qt.GlobalColor.transparent)
            mask_painter = QPainter(mask)
            mask_painter.setRenderHint(QPainter.RenderHint.Antialiasing, antialias)
            mask_painter.scale(output_scale, output_scale)
            mask_painter.translate(-render_bounds.left(), -render_bounds.top())
            mask_painter.fillPath(text_path, QColor("#ffffff"))
            mask_painter.end()
            image = self._glow_renderer.render(
                mask,
                style,
                output_scale=output_scale,
                seed=style.id,
            )
            self._glow_cache.append(
                (
                    QPainterPath(text_path),
                    style_key,
                    antialias,
                    output_scale,
                    bounds_key,
                    QRectF(render_bounds),
                    image,
                )
            )
            self._trim_glow_cache()

        painter.save()
        painter.setCompositionMode(
            composition_mode_for_blend(str(style.settings.get("blend_mode", "normal")))
        )
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(render_bounds, image)
        painter.restore()

    def _generic_style_signature(self, style: LayerStyle) -> tuple[object, ...]:
        return (
            style.id,
            style.kind.value,
            tuple(sorted((str(key), repr(value)) for key, value in style.settings.items())),
        )

    def _trim_glow_cache(self) -> None:
        while len(self._glow_cache) > LARGE_OUTSIDE_STROKE_CACHE_LIMIT:
            self._glow_cache.pop(0)
        while (
            len(self._glow_cache) > 1
            and sum(entry[-1].sizeInBytes() for entry in self._glow_cache)
            > LARGE_OUTSIDE_STROKE_CACHE_BYTES
        ):
            self._glow_cache.pop(0)

    def _large_outside_stroke_image(
        self,
        text_path: QPainterPath,
        radius: float,
        style: LayerStyle,
        full_bounds: QRectF,
        render_bounds: QRectF,
        output_scale: float,
        stroke_scale: float,
        antialias: bool,
    ) -> QImage:
        output_width = max(1, round(render_bounds.width() * output_scale))
        output_height = max(1, round(render_bounds.height() * output_scale))
        stroke_width = max(1, round(render_bounds.width() * stroke_scale))
        stroke_height = max(1, round(render_bounds.height() * stroke_scale))
        stroke_mask = QImage(
            stroke_width,
            stroke_height,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        stroke_mask.fill(Qt.GlobalColor.transparent)

        picture_painter = QPainter(stroke_mask)
        picture_painter.setRenderHint(QPainter.RenderHint.Antialiasing, antialias)
        picture_painter.scale(stroke_scale, stroke_scale)
        picture_painter.translate(-render_bounds.left(), -render_bounds.top())

        mask_pen = QPen(QColor("#ffffff"), radius * 2.0)
        mask_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        mask_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        picture_painter.setPen(mask_pen)
        picture_painter.setBrush(Qt.BrushStyle.NoBrush)
        # Start from the filled glyph silhouette. Very wide pens can fold over
        # compact contours (dots/diacritics) and leave false holes in their
        # center; unioning the source fill closes those folds. The source glyph
        # is removed again at output resolution below, so the result remains a
        # strict outside stroke and counters stay open.
        picture_painter.fillPath(text_path, QColor("#ffffff"))
        if radius < LARGE_OUTSIDE_STROKE_THRESHOLD:
            # The 30-63 px route stays at full output resolution and preserves
            # the original Bezier geometry. Raster-unioning individual segments
            # prevents wide closed-contour strokes from folding into i-like
            # orbit holes, while round caps reproduce the original round joins.
            for segment in self._outside_stroke_segments(text_path):
                if not segment.boundingRect().adjusted(
                    -radius,
                    -radius,
                    radius,
                    radius,
                ).intersects(render_bounds):
                    continue
                picture_painter.strokePath(segment, mask_pen)
        else:
            for polygon in self._outside_stroke_polygons(text_path):
                if not polygon.boundingRect().adjusted(
                    -radius,
                    -radius,
                    radius,
                    radius,
                ).intersects(render_bounds):
                    continue
                # Raster-union each closed contour. This avoids the self-overlap
                # holes QPainterPathStroker creates around i-like dots at large radii.
                picture_painter.drawPolygon(polygon)
        picture_painter.end()

        if stroke_mask.size() == QSize(output_width, output_height):
            image = stroke_mask
        else:
            image = stroke_mask.scaled(
                output_width,
                output_height,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

        # Clear and colorize at output resolution. The expensive wide contour
        # is built at reduced resolution, while the glyph boundary stays sharp.
        picture_painter = QPainter(image)
        picture_painter.setRenderHint(QPainter.RenderHint.Antialiasing, antialias)
        picture_painter.scale(output_scale, output_scale)
        picture_painter.translate(-render_bounds.left(), -render_bounds.top())
        picture_painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationOut
        )
        picture_painter.fillPath(text_path, QColor("#ffffff"))
        if radius >= LARGE_OUTSIDE_STROKE_THRESHOLD:
            erase_guard = QPen(
                QColor("#ffffff"),
                LARGE_OUTSIDE_STROKE_SEAM_COVER_WIDTH / 2.0,
            )
            erase_guard.setCosmetic(True)
            erase_guard.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            erase_guard.setCapStyle(Qt.PenCapStyle.RoundCap)
            # Only the reduced-resolution wide-contour route needs this extra
            # cleanup. Applying it to exact-resolution 30-63 px strokes opens
            # a subpixel gap at some zoom/phase pairs.
            picture_painter.strokePath(text_path, erase_guard)

        picture_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        picture_painter.fillRect(full_bounds, QBrush(self._style_fill(style, full_bounds)))
        picture_painter.end()
        return image

    def _outside_stroke_polygons(self, text_path: QPainterPath) -> tuple[QPolygonF, ...]:
        for index, (source, cached_polygons) in enumerate(self._outside_polygon_cache):
            if source == text_path:
                entry = self._outside_polygon_cache.pop(index)
                self._outside_polygon_cache.append(entry)
                return cached_polygons

        result = tuple(
            QPolygonF(polygon)
            for polygon in text_path.toSubpathPolygons()
            if len(polygon) >= 2
        )
        self._outside_polygon_cache.append((QPainterPath(text_path), result))
        if len(self._outside_polygon_cache) > OUTSIDE_STROKE_CACHE_LIMIT:
            self._outside_polygon_cache.pop(0)
        return result

    def _outside_stroke_segments(self, text_path: QPainterPath) -> tuple[QPainterPath, ...]:
        for index, (source, cached_segments) in enumerate(self._outside_segment_cache):
            if source == text_path:
                entry = self._outside_segment_cache.pop(index)
                self._outside_segment_cache.append(entry)
                return cached_segments

        segments: list[QPainterPath] = []
        current_position: tuple[float, float] | None = None

        index = 0
        while index < text_path.elementCount():
            element = text_path.elementAt(index)
            if element.isMoveTo():
                current_position = (element.x, element.y)
                index += 1
                continue

            if current_position is None:
                index += 1
                continue

            if element.isLineTo():
                segment = QPainterPath()
                segment.moveTo(*current_position)
                segment.lineTo(element.x, element.y)
                segments.append(segment)
                current_position = (element.x, element.y)
                index += 1
                continue

            if element.isCurveTo() and index + 2 < text_path.elementCount():
                control_2 = text_path.elementAt(index + 1)
                curve_end = text_path.elementAt(index + 2)
                segment = QPainterPath()
                segment.moveTo(*current_position)
                segment.cubicTo(
                    element.x,
                    element.y,
                    control_2.x,
                    control_2.y,
                    curve_end.x,
                    curve_end.y,
                )
                segments.append(segment)
                current_position = (curve_end.x, curve_end.y)
                index += 3
                continue

            index += 1

        result = tuple(segments)
        self._outside_segment_cache.append((QPainterPath(text_path), result))
        if len(self._outside_segment_cache) > OUTSIDE_STROKE_CACHE_LIMIT:
            self._outside_segment_cache.pop(0)
        return result

    def _visible_painter_bounds(self, painter: QPainter, bounds: QRectF) -> QRectF:
        visible = QRectF(bounds)
        if painter.hasClipping():
            visible = visible.intersected(painter.clipBoundingRect())

        device = painter.device()
        if device is not None:
            inverse, invertible = painter.deviceTransform().inverted()
            if invertible:
                device_bounds = inverse.mapRect(
                    QRectF(0, 0, max(1, device.width()), max(1, device.height()))
                )
                visible = visible.intersected(device_bounds)
        return visible

    def _raster_render_bounds(
        self,
        painter: QPainter,
        bounds: QRectF,
        stable_clip_bounds: QRectF | None,
    ) -> QRectF:
        if stable_clip_bounds is not None and not stable_clip_bounds.isEmpty():
            # QGraphicsView's exposed clip moves whenever the user scrolls.
            # Using it as the raster-cache boundary rebuilds wide strokes and
            # glows on a different pixel grid every frame. A canvas-derived
            # logical clip stays stable across pan operations; QPainter still
            # clips the actual draw to the viewport, while _raster_scales()
            # enforces the same bounded memory budget for the cached image.
            return QRectF(bounds).intersected(stable_clip_bounds)
        return self._visible_painter_bounds(painter, bounds)

    def _raster_scales(
        self,
        painter: QPainter,
        bounds: QRectF,
        radius: float,
    ) -> tuple[float, float]:
        transform = painter.deviceTransform()
        scale_x = hypot(transform.m11(), transform.m12())
        scale_y = hypot(transform.m21(), transform.m22())
        device_scale = max(0.25, min(4.0, max(scale_x, scale_y)))
        if self._interactive_transform:
            if self._interactive_device_scale is None:
                self._interactive_device_scale = device_scale
            else:
                device_scale = self._interactive_device_scale
        area = max(1.0, bounds.width() * bounds.height())
        output_scale = min(device_scale, sqrt(LARGE_OUTSIDE_STROKE_MAX_PIXELS / area))
        output_scale = max(0.25, output_scale)

        if radius < LARGE_OUTSIDE_STROKE_THRESHOLD:
            return output_scale, output_scale

        # A large radius does not need full output resolution to keep its outer
        # curve smooth. Downsample only the expensive wide-contour pass; the
        # glyph exclusion is applied later at output resolution.
        detail_scale = max(
            0.5,
            output_scale * 0.5,
            output_scale * LARGE_OUTSIDE_STROKE_THRESHOLD / max(radius, 1.0),
        )
        stroke_scale = min(output_scale, detail_scale)
        stroke_scale = max(0.25, floor(stroke_scale * 4.0) / 4.0)
        return output_scale, stroke_scale

    def _aligned_raster_bounds(self, bounds: QRectF, scale: float) -> QRectF:
        left = floor(bounds.left() * scale) / scale
        top = floor(bounds.top() * scale) / scale
        right = ceil(bounds.right() * scale) / scale
        bottom = ceil(bounds.bottom() * scale) / scale
        return QRectF(left, top, max(1.0 / scale, right - left), max(1.0 / scale, bottom - top))

    def _stroke_fill_signature(self, style: LayerStyle) -> tuple[object, ...]:
        return (
            style.kind.value,
            tuple(
                sorted(
                    (str(key), repr(value))
                    for key, value in style.settings.items()
                    if str(key) != "opacity"
                )
            ),
        )

    def _trim_large_stroke_cache(self) -> None:
        while len(self._large_outside_stroke_cache) > LARGE_OUTSIDE_STROKE_CACHE_LIMIT:
            self._large_outside_stroke_cache.pop(0)
        while (
            len(self._large_outside_stroke_cache) > 1
            and sum(entry[-1].sizeInBytes() for entry in self._large_outside_stroke_cache)
            > LARGE_OUTSIDE_STROKE_CACHE_BYTES
        ):
            self._large_outside_stroke_cache.pop(0)

    def _stroke_outline_path(
        self,
        text_path: QPainterPath,
        size: float,
        position: str,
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

        if position != "inside":
            return self._outside_stroke_path(text_path, size)

        stroker.setWidth(size * 2.0)
        outline = stroker.createStroke(text_path)
        outline.setFillRule(Qt.FillRule.WindingFill)
        stroke = outline.intersected(text_path)
        stroke.setFillRule(Qt.FillRule.WindingFill)
        return stroke

    def _outside_stroke_path(self, text_path: QPainterPath, radius: float) -> QPainterPath:
        for index, (source, cached_radius, cached_path) in enumerate(self._outside_stroke_cache):
            if cached_radius == radius and source == text_path:
                entry = self._outside_stroke_cache.pop(index)
                self._outside_stroke_cache.append(entry)
                return QPainterPath(cached_path)

        stroker = QPainterPathStroker()
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setCurveThreshold(0.05)

        stroker.setWidth(radius * 2.0)
        stroke = stroker.createStroke(text_path)
        stroke.setFillRule(Qt.FillRule.WindingFill)

        # Keep Qt's canonical OddEvenFill on subtraction results. Forcing
        # WindingFill here turns the removed glyph interior back into a filled
        # contour and makes the outside stroke visible inside transparent text.
        outside_stroke = stroke.subtracted(text_path)

        self._outside_stroke_cache.append(
            (QPainterPath(text_path), radius, QPainterPath(outside_stroke))
        )
        if len(self._outside_stroke_cache) > OUTSIDE_STROKE_CACHE_LIMIT:
            self._outside_stroke_cache.pop(0)
        return outside_stroke

    def _style_fill(self, style: LayerStyle, rect: QRectF):
        if (
            style.kind == LayerStyleKind.GRADIENT_OVERLAY
            or str(style.settings.get("fill_type", "solid")) == "gradient"
        ):
            return self._gradient_renderer.brush_for_rect(gradient_from_settings(style.settings), rect)

        return self._style_color(style)

    def _style_color(self, style: LayerStyle) -> QColor:
        color = QColor(str(style.settings.get("color", "#36c28f")))
        return color if color.isValid() else QColor("#36c28f")

    def _style_opacity(self, style: LayerStyle) -> float:
        try:
            value = float(style.settings.get("opacity", 100))
        except (TypeError, ValueError):
            value = 100.0
        return max(0.0, min(1.0, value / 100.0))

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
