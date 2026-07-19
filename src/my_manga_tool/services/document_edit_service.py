from __future__ import annotations

from dataclasses import replace
from math import ceil, cos, floor, hypot, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QRadialGradient

from ..config.brushes import brush_preset_by_id
from ..models.brush import BrushPreset, BrushSettings
from ..models.document import DocumentModel
from ..models.glow import default_glow_settings
from ..models.gradient import GradientValue
from ..models.layer import LayerModel, LayerTransform
from ..models.layer_style import LayerStyle, LayerStyleKind, STYLE_LABELS
from ..models.selection import SelectionModel
from ..models.text import TextGeometry, TextLayoutPreferences, TextStyle
from .document_renderer import DocumentRenderer
from .text_engine import TextEngine


DEFAULT_LAYER_STYLE_KINDS: tuple[LayerStyleKind, ...] = tuple(STYLE_LABELS.keys())


class DocumentEditService:
    def __init__(self) -> None:
        self._renderer = DocumentRenderer()
        self._text_engine = TextEngine()

    def create_text_layer(
        self,
        document: DocumentModel,
        text: str,
        box: QRectF,
        style: TextStyle | None = None,
        layout: TextLayoutPreferences | None = None,
        geometry: TextGeometry | None = None,
        rotation_degrees: float = 0.0,
    ) -> LayerModel:
        layer = self._text_engine.create_text_layer(
            text,
            box,
            style=style,
            layout=layout,
            geometry=geometry,
            name=self._text_layer_name(text),
        )
        layer.transform.rotation_degrees = rotation_degrees
        document.layers.insert(0, layer)
        document.selected_layer_id = layer.id
        return layer

    def update_text_layer(
        self,
        document: DocumentModel,
        layer_id: str,
        text: str,
        box: QRectF,
        style: TextStyle,
        layout: TextLayoutPreferences,
        geometry: TextGeometry,
        rotation_degrees: float = 0.0,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None or layer.text is None:
            return None

        width = max(1.0, box.width())
        height = max(1.0, box.height())
        layer.text.content.replace(text)
        layer.name = self._text_layer_name(text)
        layer.text.style = style.copy()
        layer.text.layout = layout.copy()
        layer.text.geometry = geometry.copy()
        layer.text.geometry.box = QRectF(0, 0, width, height)
        layer.text.invalidate_cache()
        layer.transform = LayerTransform(
            center_x=box.left() + width / 2,
            center_y=box.top() + height / 2,
            width=width,
            height=height,
            rotation_degrees=rotation_degrees,
        )
        self._text_engine.ensure_layer_cache(layer)
        return layer

    def update_text_layer_style(
        self,
        document: DocumentModel,
        layer_id: str,
        style: TextStyle,
        layout: TextLayoutPreferences,
        geometry: TextGeometry,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None or layer.text is None:
            return None

        layer.text.style = style.copy()
        layer.text.layout = layout.copy()
        box = QRectF(layer.text.geometry.box)
        layer.text.geometry = geometry.copy()
        layer.text.geometry.box = box
        layer.text.invalidate_cache()
        self._text_engine.ensure_layer_cache(layer)
        return layer

    def delete_layer(self, document: DocumentModel, layer_id: str) -> LayerModel | None:
        layer_index = next(
            (index for index, layer in enumerate(document.layers) if layer.id == layer_id),
            None,
        )
        if layer_index is None:
            return None

        layer = document.layers.pop(layer_index)
        if document.selected_layer_id == layer_id:
            if document.layers:
                next_index = min(layer_index, len(document.layers) - 1)
                document.selected_layer_id = document.layers[next_index].id
            else:
                document.selected_layer_id = None
        return layer

    def create_empty_layer(self, document: DocumentModel) -> LayerModel:
        if document.selection is not None and not document.selection.path.isEmpty():
            layer = self._create_selection_shaped_layer(document)
            document.layers.insert(0, layer)
            document.selected_layer_id = layer.id
            return layer

        image = QImage(
            max(1, document.canvas_width),
            max(1, document.canvas_height),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        layer = LayerModel.from_image(self._new_layer_name(document), image)
        document.layers.insert(0, layer)
        document.selected_layer_id = layer.id
        return layer

    def ensure_default_layer_styles(self, document: DocumentModel, layer_id: str) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None:
            return None

        changed = False
        for kind in DEFAULT_LAYER_STYLE_KINDS:
            if layer.styles.by_kind(kind):
                continue
            layer.styles.styles.append(
                LayerStyle(kind=kind, enabled=False, settings=self._default_layer_style_settings(kind))
            )
            changed = True
        return layer if changed else layer

    def add_layer_style(
        self,
        document: DocumentModel,
        layer_id: str,
        kind: LayerStyleKind,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None or not layer.styles.can_add(kind):
            return None

        style = LayerStyle(kind=kind, enabled=True, settings=self._default_layer_style_settings(kind))
        layer.styles.styles.insert(self._style_insert_index(layer, kind), style)
        return layer

    def set_layer_style_kind_enabled(
        self,
        document: DocumentModel,
        layer_id: str,
        kind: LayerStyleKind,
        enabled: bool,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None:
            return None

        styles = layer.styles.by_kind(kind)
        if enabled and not styles:
            layer = self.add_layer_style(document, layer_id, kind)
            if layer is not None:
                created = layer.styles.by_kind(kind)
                if created:
                    created[-1].enabled = True
            return layer

        for style in styles:
            style.enabled = enabled
        return layer

    def set_layer_style_enabled(
        self,
        document: DocumentModel,
        layer_id: str,
        style_id: str,
        enabled: bool,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        style = layer.styles.by_id(style_id) if layer is not None else None
        if layer is None or style is None:
            return None

        style.enabled = enabled
        return layer

    def update_layer_style_settings(
        self,
        document: DocumentModel,
        layer_id: str,
        style_id: str,
        settings: dict[str, object],
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        style = layer.styles.by_id(style_id) if layer is not None else None
        if layer is None or style is None:
            return None

        style.settings.update(settings)
        style.enabled = True
        style.visible = True
        return layer

    def delete_layer_style(
        self,
        document: DocumentModel,
        layer_id: str,
        style_id: str,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None:
            return None

        before = len(layer.styles.styles)
        layer.styles.styles = [style for style in layer.styles.styles if style.id != style_id]
        return layer if len(layer.styles.styles) != before else None

    def reorder_layer_style(
        self,
        document: DocumentModel,
        layer_id: str,
        style_id: str,
        target_index: int,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None:
            return None

        source_index = next(
            (index for index, style in enumerate(layer.styles.styles) if style.id == style_id),
            None,
        )
        if source_index is None:
            return None

        style = layer.styles.styles.pop(source_index)
        if source_index < target_index:
            target_index -= 1
        target_index = max(0, min(target_index, len(layer.styles.styles)))
        layer.styles.styles.insert(target_index, style)
        return layer

    def set_layer_styles_visible(
        self,
        document: DocumentModel,
        layer_id: str,
        visible: bool,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        if layer is None:
            return None

        layer.styles.visible = visible
        return layer

    def set_layer_style_visible(
        self,
        document: DocumentModel,
        layer_id: str,
        style_id: str,
        visible: bool,
    ) -> LayerModel | None:
        layer = document.layer_by_id(layer_id)
        style = layer.styles.by_id(style_id) if layer is not None else None
        if layer is None or style is None:
            return None

        style.visible = visible
        return layer

    def reorder_layer(
        self,
        document: DocumentModel,
        layer_id: str,
        target_index: int,
    ) -> LayerModel | None:
        source_index = next(
            (index for index, layer in enumerate(document.layers) if layer.id == layer_id),
            None,
        )
        if source_index is None:
            return None

        layer = document.layers.pop(source_index)
        if source_index < target_index:
            target_index -= 1
        target_index = max(0, min(target_index, len(document.layers)))
        document.layers.insert(target_index, layer)
        return layer

    def _text_layer_name(self, text: str) -> str:
        normalized = " ".join(text.split())
        if not normalized:
            return "Текст"
        limit = 10
        if len(normalized) <= limit:
            return normalized
        return f"{normalized[:limit]}..."

    def _new_layer_name(self, document: DocumentModel) -> str:
        base_name = "Новий шар"
        existing = {layer.name for layer in document.layers}
        if base_name not in existing:
            return base_name

        index = 2
        while f"{base_name} {index}" in existing:
            index += 1
        return f"{base_name} {index}"

    def _default_layer_style_settings(self, kind: LayerStyleKind) -> dict[str, object]:
        if kind == LayerStyleKind.STROKE:
            return {
                "opacity": 100,
                "fill_type": "solid",
                "position": "outside",
                "color": "#36c28f",
                "size": 3,
                "gradient": GradientValue.default().to_dict(),
            }
        if kind == LayerStyleKind.COLOR_OVERLAY:
            return {"opacity": 100, "color": "#36c28f", "blend_mode": "normal"}
        if kind == LayerStyleKind.GRADIENT_OVERLAY:
            return {"opacity": 100, "gradient": GradientValue.default().to_dict(), "blend_mode": "normal"}
        if kind in {LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW}:
            return default_glow_settings(kind)
        if kind == LayerStyleKind.DROP_SHADOW:
            return {"opacity": 75, "color": "#000000", "distance": 12, "size": 12, "angle": 135}
        return {"opacity": 100}

    def _style_insert_index(self, layer: LayerModel, kind: LayerStyleKind) -> int:
        same_kind_indexes = [
            index for index, style in enumerate(layer.styles.styles)
            if style.kind == kind
        ]
        if same_kind_indexes:
            return same_kind_indexes[-1] + 1

        try:
            kind_order = DEFAULT_LAYER_STYLE_KINDS.index(kind)
        except ValueError:
            return len(layer.styles.styles)

        later_kinds = set(DEFAULT_LAYER_STYLE_KINDS[kind_order + 1 :])
        for index, style in enumerate(layer.styles.styles):
            if style.kind in later_kinds:
                return index
        return len(layer.styles.styles)

    def _create_selection_shaped_layer(self, document: DocumentModel) -> LayerModel:
        selection = document.selection
        image = QImage(
            max(1, document.canvas_width),
            max(1, document.canvas_height),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        clip_path = QPainterPath(selection.path) if selection is not None else None
        return LayerModel.from_image(self._new_layer_name(document), image, clip_path=clip_path)

    def resize_canvas(self, document: DocumentModel, crop_rect: QRectF) -> None:
        rect = crop_rect.normalized()
        left = floor(rect.left())
        top = floor(rect.top())
        right = ceil(rect.right())
        bottom = ceil(rect.bottom())
        width = max(1, right - left)
        height = max(1, bottom - top)

        for layer in document.layers:
            layer.transform.center_x -= left
            layer.transform.center_y -= top
            if layer.clip_path is not None:
                layer.clip_path.translate(-left, -top)

        document.canvas_width = width
        document.canvas_height = height
        if document.selection is not None:
            document.selection = document.selection.moved(-left, -top)

    def crop_visible_layers_by_selection(
        self,
        document: DocumentModel,
        selection: SelectionModel,
        keep_selection: bool,
    ) -> list[LayerModel]:
        changed_layers: list[LayerModel] = []
        for layer in document.layers:
            if not layer.visible:
                continue

            layer_canvas = self._renderer.render_layer_canvas(document, layer)
            if keep_selection:
                edited = self._image_inside_selection(document, layer_canvas, selection.path)
            else:
                edited = self._image_outside_selection(layer_canvas, selection.path)
            self._replace_layer_with_canvas_image(document, layer, edited)
            changed_layers.append(layer)
        return changed_layers

    def patch_selected_layer(
        self,
        document: DocumentModel,
        selection: SelectionModel,
        donor_offset: QPointF,
    ) -> LayerModel | None:
        layer = self._editable_layer(document)
        if layer is None:
            return None

        canvas = self._renderer.render_layer_canvas(document, layer)
        target_rect = selection.path.boundingRect().toAlignedRect()
        if target_rect.isEmpty():
            return None

        source_rect = QRectF(target_rect).translated(donor_offset)
        snapshot = canvas.copy()
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipPath(selection.path)
        self._apply_layer_clip(painter, layer)
        painter.setOpacity(0.92)
        painter.drawImage(QRectF(target_rect), snapshot, source_rect)
        painter.end()

        self._replace_layer_with_canvas_image(document, layer, canvas)
        return layer

    def clone_stamp_at(
        self,
        document: DocumentModel,
        target: QPointF,
        source: QPointF,
        radius: int = 18,
    ) -> LayerModel | None:
        layer = self._editable_layer(document)
        if layer is None:
            return None

        canvas = self._renderer.render_layer_canvas(document, layer)
        snapshot = canvas.copy()
        target_rect = QRectF(
            target.x() - radius,
            target.y() - radius,
            radius * 2,
            radius * 2,
        )
        source_rect = QRectF(
            source.x() - radius,
            source.y() - radius,
            radius * 2,
            radius * 2,
        )

        clip = QPainterPath()
        clip.addEllipse(target_rect)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipPath(clip)
        self._apply_layer_clip(painter, layer)
        painter.drawImage(target_rect, snapshot, source_rect)
        painter.end()

        self._replace_layer_with_canvas_image(document, layer, canvas)
        return layer

    def paint_brush_stroke(
        self,
        document: DocumentModel,
        points: list[QPointF],
        color: QColor,
        brush_settings: BrushSettings,
    ) -> LayerModel | None:
        if not points or brush_settings.size <= 0 or not color.isValid():
            return None

        layer = self._editable_layer(document)
        if layer is None:
            return None

        preset = brush_preset_by_id(brush_settings.preset_id)
        canvas = self._renderer.render_layer_canvas(document, layer)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipRect(QRectF(0, 0, document.canvas_width, document.canvas_height))
        self._apply_layer_clip(painter, layer)

        spacing = max(1.0, brush_settings.size * preset.spacing)
        for index, point in enumerate(self._stroke_points(points, spacing)):
            self._paint_brush_dab(painter, point, color, brush_settings, preset, index)

        painter.end()
        self._replace_layer_with_canvas_image(document, layer, canvas)
        return layer

    def erase_brush_stroke(
        self,
        document: DocumentModel,
        points: list[QPointF],
        brush_settings: BrushSettings,
    ) -> LayerModel | None:
        if not points or brush_settings.size <= 0:
            return None

        layer = self._selected_visible_layer(document)
        if layer is None:
            return None

        preset = replace(brush_preset_by_id(brush_settings.preset_id), opacity=1.0)
        canvas = self._renderer.render_layer_canvas(document, layer)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipRect(QRectF(0, 0, document.canvas_width, document.canvas_height))
        self._apply_layer_clip(painter, layer)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)

        spacing = max(1.0, brush_settings.size * preset.spacing)
        erase_color = QColor(0, 0, 0, 255)
        for index, point in enumerate(self._stroke_points(points, spacing)):
            self._paint_brush_dab(painter, point, erase_color, brush_settings, preset, index)

        painter.end()
        self._replace_layer_with_canvas_image(document, layer, canvas)
        return layer

    def _image_inside_selection(
        self,
        document: DocumentModel,
        image: QImage,
        path: QPainterPath,
    ) -> QImage:
        result = QImage(
            document.canvas_width,
            document.canvas_height,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        result.fill(Qt.GlobalColor.transparent)

        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipPath(path)
        painter.drawImage(0, 0, image)
        painter.end()
        return result

    def _image_outside_selection(self, image: QImage, path: QPainterPath) -> QImage:
        result = image.copy()
        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        painter.fillPath(path, QColor(0, 0, 0, 255))
        painter.end()
        return result

    def _replace_layer_with_canvas_image(
        self,
        document: DocumentModel,
        layer: LayerModel,
        image: QImage,
    ) -> None:
        layer.image = image.copy()
        layer.transform = LayerTransform(
            center_x=document.canvas_width / 2,
            center_y=document.canvas_height / 2,
            width=float(document.canvas_width),
            height=float(document.canvas_height),
        )

    def _apply_layer_clip(self, painter: QPainter, layer: LayerModel) -> None:
        if layer.clip_path is not None and not layer.clip_path.isEmpty():
            painter.setClipPath(layer.clip_path, Qt.ClipOperation.IntersectClip)

    def _editable_layer(self, document: DocumentModel) -> LayerModel | None:
        selected = document.selected_layer
        if selected is not None and selected.visible:
            return selected
        return next((layer for layer in document.layers if layer.visible), None)

    def _selected_visible_layer(self, document: DocumentModel) -> LayerModel | None:
        selected = document.selected_layer
        if selected is None or not selected.visible:
            return None
        return selected

    def _stroke_points(self, points: list[QPointF], spacing: float) -> list[QPointF]:
        if len(points) == 1:
            return [QPointF(points[0])]

        sampled: list[QPointF] = []
        for start, end in zip(points, points[1:], strict=False):
            dx = end.x() - start.x()
            dy = end.y() - start.y()
            distance = hypot(dx, dy)
            steps = max(1, int(distance / spacing))
            for step in range(steps + 1):
                if sampled and step == 0:
                    continue
                t = step / steps
                sampled.append(QPointF(start.x() + dx * t, start.y() + dy * t))
        return sampled

    def _paint_brush_dab(
        self,
        painter: QPainter,
        center: QPointF,
        color: QColor,
        settings: BrushSettings,
        preset: BrushPreset,
        stamp_index: int,
    ) -> None:
        radius = max(0.5, settings.size / 2)
        tip = preset.tip

        if tip in {"grass", "leaves"}:
            self._paint_scatter_dab(painter, center, radius, color, preset, stamp_index)
            return
        if tip == "bristle":
            self._paint_bristle_dab(painter, center, radius, color, settings, preset, stamp_index)
            return
        if tip in {"pencil", "charcoal", "pastel"}:
            self._paint_dry_dab(painter, center, radius, color, settings, preset, stamp_index)
            return

        self._paint_round_dab(painter, center, radius, color, settings, preset)

    def _paint_round_dab(
        self,
        painter: QPainter,
        center: QPointF,
        radius: float,
        color: QColor,
        settings: BrushSettings,
        preset: BrushPreset,
    ) -> None:
        hardness = max(0.0, min(1.0, settings.hardness / 100))
        if preset.tip in {"soft_round", "airbrush", "watercolor"}:
            hardness = min(hardness, 0.35 if preset.tip != "watercolor" else 0.18)

        painter.save()
        painter.setOpacity(preset.opacity)
        painter.setPen(Qt.PenStyle.NoPen)
        if hardness >= 0.98:
            painter.setBrush(QColor(color))
        else:
            transparent = QColor(color)
            transparent.setAlpha(0)
            gradient = QRadialGradient(center, radius)
            gradient.setColorAt(0.0, QColor(color))
            gradient.setColorAt(max(0.01, hardness), QColor(color))
            gradient.setColorAt(1.0, transparent)
            painter.setBrush(gradient)
        painter.drawEllipse(center, radius, radius)
        painter.restore()

    def _paint_dry_dab(
        self,
        painter: QPainter,
        center: QPointF,
        radius: float,
        color: QColor,
        settings: BrushSettings,
        preset: BrushPreset,
        stamp_index: int,
    ) -> None:
        self._paint_round_dab(painter, center, radius, color, settings, preset)
        painter.save()
        painter.setOpacity(min(1.0, preset.opacity + 0.08))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        count = 5 if preset.tip == "pencil" else 10
        for index in range(count):
            angle = (stamp_index * 0.73 + index * 2.39) % (pi * 2)
            spread = radius * (0.15 + ((index * 17 + stamp_index * 11) % 100) / 125)
            point = QPointF(center.x() + cos(angle) * spread, center.y() + sin(angle) * spread)
            width = max(1.0, radius * (0.16 if preset.tip == "pencil" else 0.24))
            height = max(0.8, radius * (0.08 if preset.tip == "pastel" else 0.16))
            painter.drawEllipse(point, width, height)
        painter.restore()

    def _paint_bristle_dab(
        self,
        painter: QPainter,
        center: QPointF,
        radius: float,
        color: QColor,
        settings: BrushSettings,
        preset: BrushPreset,
        stamp_index: int,
    ) -> None:
        self._paint_round_dab(painter, center, radius, color, settings, preset)
        painter.save()
        painter.setOpacity(0.32)
        pen_color = QColor(color)
        painter.setPen(pen_color)
        for index in range(6):
            offset = -radius * 0.55 + radius * 1.1 * (index / 5)
            wobble = sin(stamp_index + index) * radius * 0.12
            painter.drawLine(
                QPointF(center.x() - radius * 0.72, center.y() + offset),
                QPointF(center.x() + radius * 0.72, center.y() + offset + wobble),
            )
        painter.restore()

    def _paint_scatter_dab(
        self,
        painter: QPainter,
        center: QPointF,
        radius: float,
        color: QColor,
        preset: BrushPreset,
        stamp_index: int,
    ) -> None:
        painter.save()
        painter.setOpacity(preset.opacity)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        count = 7 if preset.tip == "grass" else 6
        for index in range(count):
            angle = (stamp_index * 1.11 + index * 2.04) % (pi * 2)
            spread = radius * (0.2 + ((index * 31 + stamp_index * 13) % 100) / 115)
            point = QPointF(center.x() + cos(angle) * spread, center.y() + sin(angle) * spread)
            if preset.tip == "grass":
                painter.drawRect(QRectF(point.x() - 1.0, point.y() - radius * 0.28, 2.0, radius * 0.55))
            else:
                painter.drawEllipse(point, max(1.2, radius * 0.18), max(1.0, radius * 0.12))
        painter.restore()
