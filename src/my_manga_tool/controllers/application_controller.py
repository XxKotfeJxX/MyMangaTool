from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Signal
from PySide6.QtGui import QColor

from ..models.document import DocumentModel
from ..models.brush import BrushPreset, BrushSettings
from ..models.layer import LayerTransform
from ..models.layer_style import LayerStyleKind
from ..models.save_options import SaveOptions
from ..models.selection import SelectionModel
from ..models.text import TextGeometry, TextLayoutPreferences, TextStyle
from ..models.tool import ToolDefinition
from .color_controller import ColorController
from .brush_controller import BrushController
from .document_controller import DocumentController
from .tool_controller import ToolController


class ApplicationController(QObject):
    document_loaded = Signal(object)
    document_closed = Signal()
    document_changed = Signal(object)
    layer_changed = Signal(object)
    layer_deleted = Signal(str)
    layer_order_changed = Signal()
    selection_changed = Signal(object)
    area_selection_changed = Signal(object)
    colors_changed = Signal(object, object)
    brush_changed = Signal(object, object, object)
    error = Signal(str)
    status_changed = Signal(str)
    saved = Signal(str)
    tool_changed = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._documents = DocumentController(self)
        self._colors = ColorController(self)
        self._brushes = BrushController(self)
        self._tools = ToolController(self)

        self._documents.document_loaded.connect(self.document_loaded)
        self._documents.document_closed.connect(self.document_closed)
        self._documents.document_changed.connect(self.document_changed)
        self._documents.layer_changed.connect(self.layer_changed)
        self._documents.layer_deleted.connect(self.layer_deleted)
        self._documents.layer_order_changed.connect(self.layer_order_changed)
        self._documents.selection_changed.connect(self.selection_changed)
        self._documents.area_selection_changed.connect(self.area_selection_changed)
        self._documents.loading_failed.connect(self.error)
        self._documents.saving_failed.connect(self.error)
        self._documents.status_changed.connect(self.status_changed)
        self._documents.saved.connect(self.saved)
        self._colors.colors_changed.connect(self.colors_changed)
        self._brushes.brush_changed.connect(self.brush_changed)
        self._tools.tool_changed.connect(self.tool_changed)

    @property
    def document(self) -> DocumentModel | None:
        return self._documents.document

    @property
    def tools(self) -> tuple[ToolDefinition, ...]:
        return self._tools.tools

    @property
    def active_tool(self) -> ToolDefinition:
        return self._tools.active_tool

    @property
    def primary_color(self) -> QColor:
        return self._colors.primary

    @property
    def secondary_color(self) -> QColor:
        return self._colors.secondary

    @property
    def brush_settings(self) -> BrushSettings:
        return self._brushes.settings

    @property
    def brush_presets(self) -> tuple[BrushPreset, ...]:
        return self._brushes.presets

    @property
    def recent_brushes(self) -> tuple[BrushPreset, ...]:
        return self._brushes.recent_presets

    @property
    def file_dialog_filter(self) -> str:
        return self._documents.file_dialog_filter

    def open_document(self, file_path: str | Path) -> None:
        self._documents.open_document(file_path)

    def close_document(self) -> None:
        self._documents.close_document()

    def select_tool(self, tool_id: str) -> None:
        self._tools.select_tool(tool_id)

    def select_layer(self, layer_id: str | None) -> None:
        self._documents.select_layer(layer_id)

    def set_area_selection(self, selection: SelectionModel | None) -> None:
        self._documents.set_area_selection(selection)

    def create_text_layer(
        self,
        text: str,
        box: QRectF,
        style: TextStyle | None = None,
        layout: TextLayoutPreferences | None = None,
        geometry: TextGeometry | None = None,
        rotation_degrees: float = 0.0,
    ) -> str | None:
        return self._documents.create_text_layer(text, box, style, layout, geometry, rotation_degrees)

    def update_text_layer(
        self,
        layer_id: str,
        text: str,
        box: QRectF,
        style: TextStyle,
        layout: TextLayoutPreferences,
        geometry: TextGeometry,
        rotation_degrees: float = 0.0,
    ) -> None:
        self._documents.update_text_layer(
            layer_id,
            text,
            box,
            style,
            layout,
            geometry,
            rotation_degrees,
        )

    def update_text_layer_style(
        self,
        layer_id: str,
        style: TextStyle,
        layout: TextLayoutPreferences,
        geometry: TextGeometry,
    ) -> None:
        self._documents.update_text_layer_style(layer_id, style, layout, geometry)

    def resize_canvas(self, crop_rect: QRectF) -> None:
        self._documents.resize_canvas(crop_rect)

    def crop_visible_layers_by_selection(
        self,
        selection: SelectionModel,
        keep_selection: bool = True,
    ) -> None:
        self._documents.crop_visible_layers_by_selection(selection, keep_selection)

    def apply_patch(self, selection: SelectionModel, donor_offset: QPointF) -> None:
        self._documents.apply_patch(selection, donor_offset)

    def clone_stamp_at(self, target: QPointF, source: QPointF, radius: int = 18) -> None:
        self._documents.clone_stamp_at(target, source, radius)

    def paint_brush_stroke(self, points: list[QPointF]) -> None:
        self._documents.paint_brush_stroke(points, self._colors.primary, self._brushes.settings)

    def erase_brush_stroke(self, points: list[QPointF]) -> None:
        self._documents.erase_brush_stroke(points, self._brushes.settings)

    def update_layer_transform(self, layer_id: str, transform: LayerTransform) -> None:
        self._documents.update_layer_transform(layer_id, transform)

    def toggle_layer_visibility(self, layer_id: str) -> None:
        self._documents.toggle_layer_visibility(layer_id)

    def delete_layer(self, layer_id: str) -> None:
        self._documents.delete_layer(layer_id)

    def create_empty_layer(self) -> None:
        self._documents.create_empty_layer()

    def ensure_default_layer_styles(self, layer_id: str) -> None:
        self._documents.ensure_default_layer_styles(layer_id)

    def add_layer_style(self, layer_id: str, kind: LayerStyleKind | str) -> None:
        self._documents.add_layer_style(layer_id, kind)

    def set_layer_style_kind_enabled(
        self,
        layer_id: str,
        kind: LayerStyleKind | str,
        enabled: bool,
    ) -> None:
        self._documents.set_layer_style_kind_enabled(layer_id, kind, enabled)

    def set_layer_style_enabled(self, layer_id: str, style_id: str, enabled: bool) -> None:
        self._documents.set_layer_style_enabled(layer_id, style_id, enabled)

    def update_layer_style_settings(
        self,
        layer_id: str,
        style_id: str,
        settings: dict[str, object],
    ) -> None:
        self._documents.update_layer_style_settings(layer_id, style_id, settings)

    def delete_layer_style(self, layer_id: str, style_id: str) -> None:
        self._documents.delete_layer_style(layer_id, style_id)

    def reorder_layer_style(self, layer_id: str, style_id: str, target_index: int) -> None:
        self._documents.reorder_layer_style(layer_id, style_id, target_index)

    def set_layer_styles_visible(self, layer_id: str, visible: bool) -> None:
        self._documents.set_layer_styles_visible(layer_id, visible)

    def set_layer_style_visible(self, layer_id: str, style_id: str, visible: bool) -> None:
        self._documents.set_layer_style_visible(layer_id, style_id, visible)

    def reorder_layer(self, layer_id: str, target_index: int) -> None:
        self._documents.reorder_layer(layer_id, target_index)

    def save_document(self) -> None:
        self._documents.save_document()

    def save_document_as(self, options: SaveOptions) -> None:
        self._documents.save_document_as(options)

    def set_primary_color(self, color: QColor) -> None:
        self._colors.set_primary(color)

    def set_secondary_color(self, color: QColor) -> None:
        self._colors.set_secondary(color)

    def swap_colors(self) -> None:
        self._colors.swap()

    def set_brush_size(self, size: int) -> None:
        self._brushes.set_size(size)

    def set_brush_hardness(self, hardness: int) -> None:
        self._brushes.set_hardness(hardness)

    def select_brush_preset(self, preset_id: str) -> None:
        self._brushes.select_preset(preset_id)

    def pick_primary_color(self, x: int, y: int) -> None:
        color = self._documents.sample_color_at(x, y)
        if color is not None:
            self._colors.set_primary(color)
