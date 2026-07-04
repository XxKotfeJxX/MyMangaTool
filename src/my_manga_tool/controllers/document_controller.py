from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Signal
from PySide6.QtGui import QColor

from ..models.brush import BrushSettings
from ..models.document import DocumentModel
from ..models.layer import LayerTransform
from ..models.layer_style import LayerStyleKind, STYLE_LABELS
from ..models.save_options import SaveOptions
from ..models.selection import SelectionModel
from ..models.text import TextGeometry, TextLayoutPreferences, TextStyle
from ..services.document_edit_service import DocumentEditService
from ..services.document_renderer import DocumentRenderer
from ..services.document_saver import DocumentSaver
from ..services.exceptions import DocumentSaveError, ImageLoadError
from ..services.image_loader import ImageLoader


class DocumentController(QObject):
    document_loaded = Signal(object)
    document_closed = Signal()
    document_changed = Signal(object)
    layer_changed = Signal(object)
    layer_deleted = Signal(str)
    layer_order_changed = Signal()
    selection_changed = Signal(object)
    area_selection_changed = Signal(object)
    loading_failed = Signal(str)
    saving_failed = Signal(str)
    status_changed = Signal(str)
    saved = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._image_loader = ImageLoader()
        self._edit_service = DocumentEditService()
        self._document_renderer = DocumentRenderer()
        self._document_saver = DocumentSaver()
        self._document: DocumentModel | None = None

    @property
    def document(self) -> DocumentModel | None:
        return self._document

    @property
    def file_dialog_filter(self) -> str:
        return self._image_loader.file_dialog_filter()

    def open_document(self, file_path: str | Path) -> None:
        path = Path(file_path)
        self.status_changed.emit(f"Відкриваю {path.name}...")

        try:
            document = self._image_loader.load(path)
        except ImageLoadError as exc:
            self.loading_failed.emit(str(exc))
            self.status_changed.emit("Готово")
            return

        self._document = document
        self.document_loaded.emit(document)
        self.selection_changed.emit(document.selected_layer_id)
        self.area_selection_changed.emit(document.selection)
        self.status_changed.emit(f"Відкрито {document.title}")

    def close_document(self) -> None:
        self._document = None
        self.document_closed.emit()
        self.area_selection_changed.emit(None)
        self.status_changed.emit("Документ не відкрито")

    def select_layer(self, layer_id: str | None) -> None:
        if self._document is None:
            return

        if layer_id is not None and self._document.layer_by_id(layer_id) is None:
            return

        self._document.selected_layer_id = layer_id
        self.selection_changed.emit(layer_id)

    def set_area_selection(self, selection: SelectionModel | None) -> None:
        if self._document is None:
            return

        self._document.selection = selection
        self.area_selection_changed.emit(selection)
        self.document_changed.emit(self._document)

    def create_text_layer(
        self,
        text: str,
        box: QRectF,
        style: TextStyle | None = None,
        layout: TextLayoutPreferences | None = None,
        geometry: TextGeometry | None = None,
        rotation_degrees: float = 0.0,
    ) -> str | None:
        if self._document is None:
            return None

        layer = self._edit_service.create_text_layer(
            self._document,
            text,
            box,
            style,
            layout,
            geometry,
            rotation_degrees,
        )
        self.layer_changed.emit(layer)
        self.selection_changed.emit(layer.id)
        self.layer_order_changed.emit()
        self.document_changed.emit(self._document)
        self.status_changed.emit(f"Додано текстовий шар: {layer.name}")

        return layer.id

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
        if self._document is None:
            return

        layer = self._edit_service.update_text_layer(
            self._document,
            layer_id,
            text,
            box,
            style,
            layout,
            geometry,
            rotation_degrees,
        )
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)
        self.status_changed.emit("Текст оновлено")

    def update_text_layer_style(
        self,
        layer_id: str,
        style: TextStyle,
        layout: TextLayoutPreferences,
        geometry: TextGeometry,
    ) -> None:
        if self._document is None:
            return

        layer = self._edit_service.update_text_layer_style(
            self._document,
            layer_id,
            style,
            layout,
            geometry,
        )
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def update_layer_transform(self, layer_id: str, transform: LayerTransform) -> None:
        if self._document is None:
            return

        layer = self._document.layer_by_id(layer_id)
        if layer is None:
            return

        layer.transform = transform
        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def toggle_layer_visibility(self, layer_id: str) -> None:
        if self._document is None:
            return

        layer = self._document.layer_by_id(layer_id)
        if layer is None:
            return

        layer.visible = not layer.visible
        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def delete_layer(self, layer_id: str) -> None:
        if self._document is None:
            return

        layer = self._edit_service.delete_layer(self._document, layer_id)
        if layer is None:
            return

        self.layer_deleted.emit(layer.id)
        self.selection_changed.emit(self._document.selected_layer_id)
        self.layer_order_changed.emit()
        self.document_changed.emit(self._document)
        self.status_changed.emit(f"Видалено шар: {layer.name}")

    def create_empty_layer(self) -> None:
        if self._document is None:
            return

        layer = self._edit_service.create_empty_layer(self._document)
        self.layer_changed.emit(layer)
        self.selection_changed.emit(layer.id)
        self.layer_order_changed.emit()
        self.document_changed.emit(self._document)
        self.status_changed.emit(f"Додано шар: {layer.name}")

    def ensure_default_layer_styles(self, layer_id: str) -> None:
        if self._document is None:
            return

        layer = self._document.layer_by_id(layer_id)
        before = len(layer.styles.styles) if layer is not None else 0
        layer = self._edit_service.ensure_default_layer_styles(self._document, layer_id)
        if layer is None:
            return

        if len(layer.styles.styles) != before:
            self.layer_changed.emit(layer)
            self.document_changed.emit(self._document)

    def add_layer_style(self, layer_id: str, kind: LayerStyleKind | str) -> None:
        if self._document is None:
            return

        style_kind = self._normalize_style_kind(kind)
        if style_kind is None:
            return

        layer = self._edit_service.add_layer_style(self._document, layer_id, style_kind)
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)
        self.status_changed.emit(f"Додано стиль: {STYLE_LABELS[style_kind]}")

    def set_layer_style_kind_enabled(
        self,
        layer_id: str,
        kind: LayerStyleKind | str,
        enabled: bool,
    ) -> None:
        if self._document is None:
            return

        style_kind = self._normalize_style_kind(kind)
        if style_kind is None:
            return

        layer = self._edit_service.set_layer_style_kind_enabled(
            self._document,
            layer_id,
            style_kind,
            enabled,
        )
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def set_layer_style_enabled(self, layer_id: str, style_id: str, enabled: bool) -> None:
        if self._document is None:
            return

        layer = self._edit_service.set_layer_style_enabled(
            self._document,
            layer_id,
            style_id,
            enabled,
        )
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def update_layer_style_settings(
        self,
        layer_id: str,
        style_id: str,
        settings: dict[str, object],
    ) -> None:
        if self._document is None:
            return

        layer = self._edit_service.update_layer_style_settings(
            self._document,
            layer_id,
            style_id,
            settings,
        )
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def delete_layer_style(self, layer_id: str, style_id: str) -> None:
        if self._document is None:
            return

        layer = self._edit_service.delete_layer_style(self._document, layer_id, style_id)
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def reorder_layer_style(self, layer_id: str, style_id: str, target_index: int) -> None:
        if self._document is None:
            return

        layer = self._edit_service.reorder_layer_style(
            self._document,
            layer_id,
            style_id,
            target_index,
        )
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def set_layer_styles_visible(self, layer_id: str, visible: bool) -> None:
        if self._document is None:
            return

        layer = self._edit_service.set_layer_styles_visible(self._document, layer_id, visible)
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def set_layer_style_visible(self, layer_id: str, style_id: str, visible: bool) -> None:
        if self._document is None:
            return

        layer = self._edit_service.set_layer_style_visible(
            self._document,
            layer_id,
            style_id,
            visible,
        )
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.document_changed.emit(self._document)

    def reorder_layer(self, layer_id: str, target_index: int) -> None:
        if self._document is None:
            return

        layer = self._edit_service.reorder_layer(self._document, layer_id, target_index)
        if layer is None:
            return

        self.layer_changed.emit(layer)
        self.selection_changed.emit(self._document.selected_layer_id)
        self.layer_order_changed.emit()
        self.document_changed.emit(self._document)

    def resize_canvas(self, crop_rect: QRectF) -> None:
        if self._document is None:
            return

        self._edit_service.resize_canvas(self._document, crop_rect)
        self.document_loaded.emit(self._document)
        self.selection_changed.emit(self._document.selected_layer_id)
        self.area_selection_changed.emit(self._document.selection)
        self.status_changed.emit(f"Полотно: {self._document.dimensions_text}")

    def crop_visible_layers_by_selection(
        self,
        selection: SelectionModel,
        keep_selection: bool = True,
    ) -> None:
        if self._document is None:
            return

        changed_layers = self._edit_service.crop_visible_layers_by_selection(
            self._document,
            selection,
            keep_selection,
        )
        for layer in changed_layers:
            self.layer_changed.emit(layer)
        self._document.selection = None
        self.area_selection_changed.emit(None)
        self.document_changed.emit(self._document)
        mode = "залишено виділене" if keep_selection else "вирізано виділене"
        self.status_changed.emit(f"Обрізання виконано: {mode}")

    def apply_patch(self, selection: SelectionModel, donor_offset: QPointF) -> None:
        if self._document is None:
            return

        layer = self._edit_service.patch_selected_layer(self._document, selection, donor_offset)
        if layer is not None:
            self.layer_changed.emit(layer)
            self.document_changed.emit(self._document)
            self.status_changed.emit("Заплатку застосовано")

    def clone_stamp_at(self, target: QPointF, source: QPointF, radius: int = 18) -> None:
        if self._document is None:
            return

        layer = self._edit_service.clone_stamp_at(self._document, target, source, radius)
        if layer is not None:
            self.layer_changed.emit(layer)
            self.document_changed.emit(self._document)

    def paint_brush_stroke(
        self,
        points: list[QPointF],
        color: QColor,
        brush_settings: BrushSettings,
    ) -> None:
        if self._document is None:
            return

        layer = self._edit_service.paint_brush_stroke(
            self._document,
            points,
            color,
            brush_settings,
        )
        if layer is not None:
            self.layer_changed.emit(layer)
            self.document_changed.emit(self._document)

    def erase_brush_stroke(
        self,
        points: list[QPointF],
        brush_settings: BrushSettings,
    ) -> None:
        if self._document is None:
            return

        layer = self._edit_service.erase_brush_stroke(
            self._document,
            points,
            brush_settings,
        )
        if layer is not None:
            self.layer_changed.emit(layer)
            self.document_changed.emit(self._document)

    def _normalize_style_kind(self, kind: LayerStyleKind | str) -> LayerStyleKind | None:
        if isinstance(kind, LayerStyleKind):
            return kind
        try:
            return LayerStyleKind(str(kind))
        except ValueError:
            return None

    def save_document(self) -> None:
        if self._document is None:
            self.saving_failed.emit("Немає відкритого документа для збереження.")
            return

        try:
            path = self._document_saver.save_default(self._document)
        except DocumentSaveError as exc:
            self.saving_failed.emit(str(exc))
            return

        self.saved.emit(str(path))
        self.status_changed.emit(f"Збережено: {path}")

    def sample_color_at(self, x: int, y: int) -> QColor | None:
        if self._document is None:
            return None

        if x < 0 or y < 0 or x >= self._document.canvas_width or y >= self._document.canvas_height:
            return None

        composite = self._document_renderer.render_composite(self._document)
        return composite.pixelColor(x, y)

    def save_document_as(self, options: SaveOptions) -> None:
        if self._document is None:
            self.saving_failed.emit("Немає відкритого документа для збереження.")
            return

        try:
            path = self._document_saver.save_as(self._document, options)
        except DocumentSaveError as exc:
            self.saving_failed.emit(str(exc))
            return

        self.saved.emit(str(path))
        self.status_changed.emit(f"Збережено: {path}")
