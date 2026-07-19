from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, radians, sin

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsLineItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QMenu,
    QWidget,
)

from ..models.document import DocumentModel
from ..models.brush import BrushPreset, BrushSettings
from ..models.layer import LayerTransform
from ..models.layer_style import LayerStyleKind
from ..models.selection import SelectionModel
from ..models.text import (
    TextAlignment,
    TextAntiAliasMode,
    TextContent,
    TextDirection,
    TextGeometry,
    TextLayerData,
    TextLayoutPreferences,
    TextStyle,
)
from ..services.text_engine import TextEngine
from ..utils.text_font import text_style_font
from .layer_graphics_item import LayerGraphicsItem, LayerStyleEffectsItem
from .selection_graphics_item import SelectionGraphicsItem
from .text_editor_item import TextEditorItem
from .widgets.brush_popover import BrushPopover
from .widgets.toast_notifications import ToastStack


SELECTION_TOOL_IDS = {"rect_select", "lasso", "magnetic_lasso", "quick_select"}
LASSO_SELECTION_TOOL_IDS = {"lasso", "magnetic_lasso"}
TEXT_TOOL_IDS = {"text_horizontal", "text_vertical", "text_mask_horizontal", "text_mask_vertical"}
VERTICAL_TEXT_TOOL_IDS = {"text_vertical", "text_mask_vertical"}
TEXT_MASK_TOOL_IDS = {"text_mask_horizontal", "text_mask_vertical"}
DEFAULT_TEXT_PLACEHOLDER = "Lorem ipsum dolor sit amet"
CROP_HANDLE_LENGTH = 30.0
CROP_HANDLE_THICKNESS = 5.0
CROP_HANDLE_HIT_PADDING = 8.0
STAMP_MARKER_RADIUS = 14.0
STAMP_RADIUS = 18
BRUSH_CURSOR_MIN_RADIUS = 2.0
TEXT_FRAME_EDGE_HIT_PADDING = 8.0
TEXT_BOX_CLICK_DRAG_THRESHOLD_PX = 8
TEXT_AUTO_BOX_RATIO = 0.40


@dataclass
class _Interaction:
    kind: str
    start_scene_pos: QPointF
    layer_id: str | None = None
    start_transform: LayerTransform | None = None
    handle: str | None = None
    start_pointer_angle: float = 0.0
    start_selection: SelectionModel | None = None
    operation: str = "replace"
    lasso_path: QPainterPath | None = None
    crop_rect: QRectF | None = None
    stamp_offset: QPointF | None = None
    keep_selection: bool = True
    text_rect: QRectF | None = None
    current_transform: LayerTransform | None = None


@dataclass
class _TextEditSession:
    layer_id: str | None
    initial_text: str
    style: TextStyle
    layout: TextLayoutPreferences
    geometry: TextGeometry
    is_mask: bool = False
    created_layer: bool = False


class CanvasView(QGraphicsView):
    zoom_changed = Signal(float)
    layer_selected = Signal(object)
    layer_delete_requested = Signal(str)
    layer_transform_changed = Signal(str, object)
    area_selection_changed = Signal(object)
    color_pick_requested = Signal(int, int)
    canvas_crop_requested = Signal(object)
    crop_selection_requested = Signal(object, bool)
    patch_requested = Signal(object, object)
    stamp_requested = Signal(object, object, int)
    brush_stroke_requested = Signal(object)
    eraser_stroke_requested = Signal(object)
    text_layer_create_requested = Signal(str, object, object, object, object, float)
    text_layer_update_requested = Signal(str, str, object, object, object, object, float)
    text_layer_style_requested = Signal(str, object, object, object)
    text_layer_cancel_requested = Signal(str)
    text_editing_changed = Signal(bool)
    text_content_changed = Signal(str)
    brush_size_changed = Signal(int)
    brush_hardness_changed = Signal(int)
    brush_preset_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CanvasView")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        # Zoom anchoring is handled explicitly in zoom_by() from the event's
        # viewport position.  AnchorUnderMouse uses the global cursor and can
        # fight that correction on the first wheel step after fitInView().
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setBackgroundBrush(QColor("#0d0f12"))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        self._document: DocumentModel | None = None
        self._canvas_item: QGraphicsRectItem | None = None
        self._layer_items: dict[str, LayerGraphicsItem] = {}
        self._selected_layer_id: str | None = None
        self._area_selection: SelectionModel | None = None
        self._selection_item: SelectionGraphicsItem | None = None
        self._selection_preview_item: SelectionGraphicsItem | None = None
        self._selection_indicator_item: QGraphicsTextItem | None = None
        self._crop_rect_item: QGraphicsRectItem | None = None
        self._crop_handles: dict[str, QGraphicsRectItem] = {}
        self._crop_grid_lines: list[QGraphicsLineItem] = []
        self._crop_rect = QRectF()
        self._stamp_source: QPointF | None = None
        self._stamp_source_item: QGraphicsEllipseItem | None = None
        self._stamp_preview_item: QGraphicsEllipseItem | None = None
        self._brush_cursor_outer_item: QGraphicsEllipseItem | None = None
        self._brush_cursor_inner_item: QGraphicsEllipseItem | None = None
        self._text_box_preview_item: QGraphicsRectItem | None = None
        self._text_editor_item: TextEditorItem | None = None
        self._text_style_effects_item: LayerStyleEffectsItem | None = None
        self._text_edit_session: _TextEditSession | None = None
        self._primary_color = QColor("#111111")
        self._brush_settings = BrushSettings("hard_round", 18, 85)
        self._brush_presets: tuple[BrushPreset, ...] = ()
        self._recent_brushes: tuple[BrushPreset, ...] = ()
        self._text_style = TextStyle(color=QColor("#111111"))
        self._text_geometry = TextGeometry(QRectF())
        self._text_alignment = TextAlignment.LEFT
        self._text_direction = TextDirection.AUTO
        self._text_layout = TextLayoutPreferences()
        self._text_engine = TextEngine()
        self._active_tool_id = "hand"
        self._last_scene_pos = QPointF(0, 0)
        self._fit_after_resize = False
        self._interaction: _Interaction | None = None
        self._text_commit_in_progress = False
        self._text_layer_create_in_progress = False
        self._notifications = ToastStack(self.viewport())
        self._notifications.hide()
        self._position_notifications()
        self._brush_popover = BrushPopover(self.viewport())
        self._brush_popover.size_changed.connect(self.brush_size_changed)
        self._brush_popover.hardness_changed.connect(self.brush_hardness_changed)
        self._brush_popover.preset_selected.connect(self.brush_preset_selected)

        self._show_empty_state()

    def set_document(self, document: DocumentModel | None) -> None:
        self._scene.clear()
        self._layer_items.clear()
        self._canvas_item = None
        self._selection_item = None
        self._selection_preview_item = None
        self._selection_indicator_item = None
        self._crop_rect_item = None
        self._crop_handles.clear()
        self._crop_grid_lines.clear()
        self._stamp_source = None
        self._stamp_source_item = None
        self._stamp_preview_item = None
        self._brush_cursor_outer_item = None
        self._brush_cursor_inner_item = None
        self._text_box_preview_item = None
        self._text_editor_item = None
        self._text_style_effects_item = None
        self._text_edit_session = None
        self._document = document
        self._selected_layer_id = document.selected_layer_id if document else None
        self._area_selection = document.selection.copy() if document and document.selection else None
        self._interaction = None

        if document is None:
            self.resetTransform()
            self._show_empty_state()
            self.zoom_changed.emit(1.0)
            return

        canvas_rect = QRectF(0, 0, document.canvas_width, document.canvas_height)
        shadow_rect = canvas_rect.adjusted(-18, -18, 18, 18)
        shadow = self._scene.addRect(shadow_rect, QColor("#070809"), QColor("#070809"))
        shadow.setZValue(-3)

        self._canvas_item = self._scene.addRect(
            canvas_rect,
            QPen(QColor("#2c333a")),
            self._checkerboard_brush(),
        )
        self._canvas_item.setZValue(-2)

        layer_count = len(document.layers)
        for index, layer in enumerate(document.layers):
            item = LayerGraphicsItem(layer, canvas_rect)
            item.setZValue(layer_count - index)
            item.set_selected(layer.id == self._selected_layer_id)
            self._scene.addItem(item)
            self._layer_items[layer.id] = item

        self._sync_area_selection_item()
        self._crop_rect = canvas_rect
        self._sync_crop_overlay()
        self._set_crop_overlay_visible(self._active_tool_id == "crop")
        self._sync_stamp_markers()
        self._sync_brush_cursor(self._last_scene_pos)
        self._update_scene_rect()
        self._fit_after_resize = True
        self.fit_to_view()

    def set_active_tool(self, tool_id: str) -> None:
        if self._interaction is not None:
            self._finish_interactive_transform(self._interaction, commit=True)
        if self._text_editor_item is not None and tool_id not in TEXT_TOOL_IDS:
            self.commit_text_edit()
        self._active_tool_id = tool_id
        self._interaction = None
        self._hide_selection_indicator()
        self._text_direction = (
            TextDirection.TOP_TO_BOTTOM if tool_id in VERTICAL_TEXT_TOOL_IDS else TextDirection.AUTO
        )
        self._set_crop_overlay_visible(tool_id == "crop")
        self._sync_stamp_markers()
        if tool_id not in {"brush", "eraser"}:
            self._brush_popover.hide()
            self._hide_brush_cursor()
        if tool_id == "hand":
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        elif self._is_selection_tool(tool_id):
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        elif tool_id in {"crop", "patch", "clone_stamp"}:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        elif tool_id in {"brush", "eraser"}:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.BlankCursor)
            self._sync_brush_cursor(self._last_scene_pos)
        elif tool_id in TEXT_TOOL_IDS:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        elif tool_id == "eyedropper":
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().unsetCursor()

    def set_selected_layer(self, layer_id: str | None) -> None:
        current_edit_layer_id = (
            self._text_edit_session.layer_id
            if self._text_edit_session is not None
            else None
        )
        should_switch_text_edit = (
            not self._text_commit_in_progress
            and not self._text_layer_create_in_progress
            and self._active_tool_id in TEXT_TOOL_IDS
            and layer_id != current_edit_layer_id
        )
        target_layer = (
            self._document.layer_by_id(layer_id)
            if self._document is not None and layer_id is not None
            else None
        )
        if should_switch_text_edit and self._text_editor_item is not None:
            self.commit_text_edit()

        self._selected_layer_id = layer_id
        for current_id, item in self._layer_items.items():
            item.set_selected(current_id == layer_id)

        if (
            should_switch_text_edit
            and target_layer is not None
            and target_layer.text is not None
            and target_layer.effective_visible
            and self._text_editor_item is None
        ):
            self._start_text_edit_for_layer(target_layer)

    def commit_text_edit_for_layer(self, layer_id: str) -> None:
        if (
            self._text_editor_item is not None
            and self._text_edit_session is not None
            and self._text_edit_session.layer_id == layer_id
        ):
            self.commit_text_edit()

    def set_area_selection(self, selection: SelectionModel | None) -> None:
        self._set_area_selection_local(selection.copy() if selection else None)

    def set_primary_color(self, color: QColor) -> None:
        self._primary_color = QColor(color)
        self._sync_brush_popover()
        self._sync_brush_cursor(self._last_scene_pos)

    def set_brush_state(
        self,
        settings: BrushSettings,
        recent: tuple[BrushPreset, ...],
        presets: tuple[BrushPreset, ...],
    ) -> None:
        self._brush_settings = settings.copy()
        self._recent_brushes = recent
        self._brush_presets = presets
        self._sync_brush_popover()
        self._sync_brush_cursor(self._last_scene_pos)

    def set_text_font_family(self, family: str) -> None:
        if not family:
            return
        self._text_style.font_family = family
        # A path imported from a PSD/sidecar otherwise takes precedence in the
        # renderer and makes a newly selected family appear to be ignored.
        self._text_style.font_path = None
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_font_style(self, style_name: str, bold: bool, italic: bool) -> None:
        self._text_style.font_style = style_name.strip() or None
        self._text_style.bold = bold
        self._text_style.italic = italic
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_font_size(self, size: float) -> None:
        self._text_style.font_size = max(1.0, min(500.0, size))
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_anti_alias(self, mode: TextAntiAliasMode) -> None:
        self._text_style.anti_alias = mode
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_alignment(self, alignment: TextAlignment) -> None:
        self._text_alignment = alignment
        self._text_geometry.alignment = alignment
        self._text_geometry.paragraph_mode = alignment.value
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_color(self, color: QColor) -> None:
        if not color.isValid():
            return
        self._text_style.color = QColor(color)
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_character_settings(self, settings: dict[str, object]) -> None:
        leading = settings.get("leading")
        self._text_style.leading = None if leading is None else max(1.0, float(leading))
        self._text_style.tracking = float(settings.get("tracking", self._text_style.tracking))
        self._text_style.vertical_scale = max(
            1.0, min(400.0, float(settings.get("vertical_scale", 100.0)))
        )
        self._text_style.horizontal_scale = max(
            1.0, min(400.0, float(settings.get("horizontal_scale", 100.0)))
        )
        self._text_style.baseline_shift = float(settings.get("baseline_shift", 0.0))
        self._text_style.bold = bool(settings.get("bold", self._text_style.bold))
        self._text_style.italic = bool(settings.get("italic", self._text_style.italic))
        self._text_style.underline = bool(settings.get("underline", self._text_style.underline))
        self._text_style.strikeout = bool(settings.get("strikeout", self._text_style.strikeout))
        self._text_style.capitalization = str(
            settings.get("capitalization", self._text_style.capitalization)
        )
        self._text_style.script = str(settings.get("script", self._text_style.script))
        self._text_layout.language = str(settings.get("language", self._text_layout.language))
        self._text_layout.kerning_mode = str(
            settings.get("kerning_mode", self._text_layout.kerning_mode)
        )
        self._text_layout.kerning_value = float(
            settings.get("kerning_value", self._text_layout.kerning_value)
        )
        self._text_layout.features.kerning = self._text_layout.kerning_mode != "none"
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_paragraph_settings(self, settings: dict[str, object]) -> None:
        alignment = settings.get("alignment", self._text_alignment)
        if isinstance(alignment, TextAlignment):
            self._text_alignment = alignment
        else:
            try:
                self._text_alignment = TextAlignment(str(alignment))
            except ValueError:
                self._text_alignment = TextAlignment.LEFT
        self._text_geometry.alignment = self._text_alignment
        self._text_geometry.paragraph_mode = str(
            settings.get("paragraph_mode", self._text_alignment.value)
        )
        self._text_geometry.indent_left = float(settings.get("indent_left", 0.0))
        self._text_geometry.indent_right = float(settings.get("indent_right", 0.0))
        self._text_geometry.first_line_indent = float(settings.get("first_line_indent", 0.0))
        self._text_geometry.space_before = max(0.0, float(settings.get("space_before", 0.0)))
        self._text_geometry.space_after = max(0.0, float(settings.get("space_after", 0.0)))
        self._text_layout.hyphenation = bool(settings.get("hyphenation", False))
        if self._text_edit_session is not None:
            self._copy_paragraph_geometry(self._text_geometry, self._text_edit_session.geometry)
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def set_text_state(
        self,
        style: TextStyle,
        geometry: TextGeometry,
        layout: TextLayoutPreferences,
    ) -> None:
        self._text_style = style.copy()
        self._text_geometry = geometry.copy()
        self._text_alignment = geometry.alignment
        self._text_direction = geometry.direction
        self._text_layout = layout.copy()
        self._sync_text_editor_style()

    def toggle_text_orientation(self) -> None:
        self._text_direction = (
            TextDirection.AUTO
            if self._text_direction == TextDirection.TOP_TO_BOTTOM
            else TextDirection.TOP_TO_BOTTOM
        )
        self._text_geometry.direction = self._text_direction
        self._sync_text_editor_style()
        self._emit_selected_text_style()

    def commit_text_edit(self) -> None:
        if self._text_editor_item is None or self._text_edit_session is None:
            return

        session = self._text_edit_session
        text = self._text_editor_item.toPlainText()
        box = self._text_editor_scene_rect()
        rotation_degrees = self._text_editor_item.rotation()
        style = self._text_style.copy()
        geometry = session.geometry.copy()
        geometry.box = QRectF(0, 0, max(1.0, box.width()), max(1.0, box.height()))
        geometry.alignment = self._text_alignment
        geometry.direction = self._text_direction
        self._copy_paragraph_geometry(self._text_geometry, geometry)

        self._finish_text_editor(remove_only=True)
        if not text and session.layer_id is None:
            return
        if not text and session.created_layer and session.layer_id is not None:
            self.text_layer_cancel_requested.emit(session.layer_id)
            return

        if session.is_mask:
            selection = self._text_mask_selection(text, box, style, geometry)
            self.area_selection_changed.emit(selection)
            return

        if session.layer_id is None:
            self.text_layer_create_requested.emit(
                text,
                box,
                style,
                self._text_layout.copy(),
                geometry,
                rotation_degrees,
            )
        else:
            self._text_commit_in_progress = True
            try:
                self.text_layer_update_requested.emit(
                    session.layer_id,
                    text,
                    box,
                    style,
                    self._text_layout.copy(),
                    geometry,
                    rotation_degrees,
                )
            finally:
                self._text_commit_in_progress = False

    def cancel_text_edit(self) -> None:
        layer_id_to_delete = (
            self._text_edit_session.layer_id
            if self._text_edit_session is not None and self._text_edit_session.created_layer
            else None
        )
        self._finish_text_editor(remove_only=True)
        if layer_id_to_delete is not None:
            self.text_layer_cancel_requested.emit(layer_id_to_delete)

    def bind_created_text_layer(self, layer_id: str | None) -> None:
        if layer_id is None or self._text_edit_session is None:
            return
        if self._text_edit_session.layer_id is not None:
            return

        self._text_edit_session.layer_id = layer_id
        self._text_edit_session.created_layer = True
        self._selected_layer_id = layer_id
        item = self._layer_items.get(layer_id)
        if item is not None:
            item.setVisible(False)
            item.set_selected(True)
        if self._document is not None:
            self._sync_text_style_effects(self._document.layer_by_id(layer_id))

    def sync_layer(self, layer_id: str) -> None:
        if self._document is None:
            return

        layer = self._document.layer_by_id(layer_id)
        if layer is None:
            return

        item = self._layer_items.get(layer_id)
        if item is None:
            canvas_rect = QRectF(0, 0, self._document.canvas_width, self._document.canvas_height)
            item = LayerGraphicsItem(layer, canvas_rect)
            self._scene.addItem(item)
            self._layer_items[layer.id] = item

        item.set_canvas_rect(QRectF(0, 0, self._document.canvas_width, self._document.canvas_height))
        item.sync_from_model()
        if (
            self._text_edit_session is not None
            and self._text_edit_session.layer_id == layer_id
            and self._text_editor_item is not None
        ):
            item.setVisible(False)
            self._text_editor_item.setVisible(layer.effective_visible)
            self._sync_text_style_effects(layer)
            self._sync_text_editor_style()
        self._sync_layer_stack()
        self._update_scene_rect()

    def remove_layer(self, layer_id: str) -> None:
        item = self._layer_items.pop(layer_id, None)
        if item is not None:
            self._scene.removeItem(item)
        if self._selected_layer_id == layer_id:
            self._selected_layer_id = None
        if (
            self._text_edit_session is not None
            and self._text_edit_session.layer_id == layer_id
        ):
            self._finish_text_editor(remove_only=True)
        if self._text_style_effects_item is not None and self._text_style_effects_item.layer is not None:
            if self._text_style_effects_item.layer.id == layer_id:
                self._text_style_effects_item.set_layer(None)
        self._sync_layer_stack()
        self._update_scene_rect()

    def sync_layer_order(self) -> None:
        self._sync_layer_stack()

    def _sync_layer_stack(self) -> None:
        if self._document is None:
            return

        layer_count = len(self._document.layers)
        for index, layer in enumerate(self._document.layers):
            item = self._layer_items.get(layer.id)
            if item is None:
                continue
            item.setZValue(layer_count - index)
            item.set_selected(layer.id == self._selected_layer_id)
            if (
                self._text_style_effects_item is not None
                and self._text_style_effects_item.layer is not None
                and self._text_style_effects_item.layer.id == layer.id
            ):
                self._text_style_effects_item.setZValue(item.zValue())

    def zoom_in(self) -> None:
        self.zoom_by(1.18)

    def zoom_out(self) -> None:
        self.zoom_by(1 / 1.18)

    def zoom_by(self, factor: float, anchor_view_pos: QPointF | None = None) -> None:
        if self._canvas_item is None:
            return

        current = self.transform().m11()
        target = max(0.04, min(32.0, current * factor))
        adjusted_factor = target / current if current else target
        if abs(adjusted_factor - 1.0) < 0.0001:
            return

        if anchor_view_pos is None:
            anchor_view_pos = QPointF(self.viewport().rect().center())
        anchor_point = anchor_view_pos.toPoint() if hasattr(anchor_view_pos, "toPoint") else anchor_view_pos
        old_anchor = self.mapToScene(anchor_point)
        self.scale(adjusted_factor, adjusted_factor)
        new_anchor = self.mapToScene(anchor_point)
        new_center = self.mapToScene(self.viewport().rect().center())
        self.centerOn(new_center + (old_anchor - new_anchor))
        self._fit_after_resize = False
        self.zoom_changed.emit(self.transform().m11())

    def fit_to_view(self) -> None:
        if self._canvas_item is None:
            return

        self.fitInView(self._canvas_item, Qt.AspectRatioMode.KeepAspectRatio)
        self._fit_after_resize = True
        self.zoom_changed.emit(self.transform().m11())

    def actual_size(self) -> None:
        if self._canvas_item is None:
            return

        old_center = self.mapToScene(self.viewport().rect().center())
        self.resetTransform()
        self.centerOn(old_center)
        self._fit_after_resize = False
        self.zoom_changed.emit(1.0)

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._canvas_item is None:
            super().wheelEvent(event)
            return

        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.18 if event.angleDelta().y() > 0 else 1 / 1.18
            self.zoom_by(factor, self._event_pos(event))
            event.accept()
            return

        super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._document is None:
            super().mousePressEvent(event)
            return

        scene_pos = self.mapToScene(self._event_pos(event))
        popover_was_closed = self._close_brush_popover_if_click_outside(event)
        if popover_was_closed and event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton and self._active_tool_id in {"brush", "eraser"}:
            self._show_brush_popover(event)
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton and self._text_editor_item is not None:
            self._open_text_edit_menu(event)
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton and self._selection_contains(scene_pos):
            self._open_selection_menu(event)
            event.accept()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        if self._text_editor_item is not None and self._active_tool_id in TEXT_TOOL_IDS:
            force_new_text = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if not force_new_text:
                text_hit = self._text_editor_hit_at(scene_pos)
                if text_hit in {"rotate", "move"} or text_hit in {"nw", "n", "ne", "e", "se", "s", "sw", "w"}:
                    self._start_text_editor_transform(text_hit, scene_pos)
                    event.accept()
                    return
                if text_hit == "text":
                    super().mousePressEvent(event)
                    return
            self.commit_text_edit()

        if (
            self._text_editor_item is None
            and self._active_tool_id in TEXT_TOOL_IDS
            and not bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ):
            text_frame_hit = self._selected_text_layer_frame_hit_at(scene_pos)
            if text_frame_hit in {"rotate", "move"} or text_frame_hit in {"nw", "n", "ne", "e", "se", "s", "sw", "w"}:
                selected_item = self._selected_item()
                if selected_item is not None and selected_item.layer.text is not None:
                    self._start_text_edit_for_layer(selected_item.layer)
                    self._start_text_editor_transform(text_frame_hit, scene_pos)
                    event.accept()
                    return

        if self._active_tool_id == "eyedropper":
            self._pick_color(scene_pos)
            event.accept()
            return

        if self._active_tool_id == "crop":
            self._handle_crop_press(event, scene_pos)
            event.accept()
            return

        if self._active_tool_id == "patch":
            self._handle_patch_press(scene_pos)
            event.accept()
            return

        if self._active_tool_id == "clone_stamp":
            self._handle_clone_stamp_press(event, scene_pos)
            event.accept()
            return

        if self._active_tool_id == "brush":
            self._start_brush_stroke(scene_pos)
            event.accept()
            return

        if self._active_tool_id == "eraser":
            self._start_eraser_stroke(scene_pos)
            event.accept()
            return

        if self._active_tool_id in TEXT_TOOL_IDS:
            self._handle_text_press(
                scene_pos,
                force_new=bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier),
            )
            event.accept()
            return

        if self._is_selection_tool(self._active_tool_id):
            self._handle_selection_press(event, scene_pos)
            event.accept()
            return

        if self._active_tool_id == "move":
            self._handle_move_tool_press(scene_pos)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        scene_pos = self.mapToScene(self._event_pos(event))
        self._last_scene_pos = scene_pos

        if self._interaction is None:
            super().mouseMoveEvent(event)
            self._update_idle_tool_overlays(event.modifiers(), scene_pos)
            return

        interaction = self._interaction
        if interaction.kind == "move":
            if interaction.start_transform is None or interaction.layer_id is None:
                return
            delta = scene_pos - interaction.start_scene_pos
            transform = interaction.start_transform.moved(delta.x(), delta.y())
            self._preview_layer_transform(interaction, transform)
        elif interaction.kind == "resize" and interaction.handle is not None:
            if interaction.start_transform is None or interaction.layer_id is None:
                return
            delta = scene_pos - interaction.start_scene_pos
            symmetric = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            transform = self._resized_transform(
                interaction.start_transform,
                interaction.handle,
                delta,
                symmetric,
            )
            self._preview_layer_transform(interaction, transform)
        elif interaction.kind == "rotate":
            if interaction.start_transform is None or interaction.layer_id is None:
                return
            transform = self._rotated_transform(interaction, scene_pos)
            self._preview_layer_transform(interaction, transform)
        elif interaction.kind == "selection_draw":
            self._update_selection_draw(interaction, scene_pos, event.modifiers())
        elif interaction.kind == "selection_lasso":
            self._update_selection_lasso(interaction, scene_pos, event.modifiers())
        elif interaction.kind == "selection_move":
            self._update_selection_move(interaction, scene_pos)
        elif interaction.kind == "crop_resize":
            self._update_crop_resize(interaction, scene_pos)
        elif interaction.kind == "crop_lasso":
            self._update_crop_lasso(interaction, scene_pos, event.modifiers())
        elif interaction.kind == "patch_lasso":
            self._update_patch_lasso(interaction, scene_pos)
        elif interaction.kind == "patch_drag":
            self._update_patch_drag(interaction, scene_pos)
        elif interaction.kind == "stamp":
            self._update_clone_stamp(interaction, scene_pos)
        elif interaction.kind == "brush":
            self._update_brush_stroke(interaction, scene_pos)
            self._sync_brush_cursor(scene_pos)
        elif interaction.kind == "eraser":
            self._update_eraser_stroke(interaction, scene_pos)
            self._sync_brush_cursor(scene_pos)
        elif interaction.kind == "text_box":
            self._update_text_box(interaction, scene_pos)
        elif interaction.kind == "text_move":
            self._update_text_editor_move(interaction, scene_pos)
        elif interaction.kind == "text_resize":
            self._update_text_editor_resize(interaction, scene_pos, event.modifiers())
        elif interaction.kind == "text_rotate":
            self._update_text_editor_rotate(interaction, scene_pos)
        else:
            super().mouseMoveEvent(event)
            return

        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._interaction is None or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return

        scene_pos = self.mapToScene(self._event_pos(event))
        interaction = self._interaction
        if interaction.kind == "selection_draw":
            self._finish_selection_draw(interaction, scene_pos)
        elif interaction.kind == "selection_lasso":
            self._finish_selection_lasso(interaction)
        elif interaction.kind == "selection_move":
            self.area_selection_changed.emit(self._area_selection.copy() if self._area_selection else None)
        elif interaction.kind == "crop_resize":
            self.canvas_crop_requested.emit(QRectF(self._crop_rect))
        elif interaction.kind == "crop_lasso":
            self._finish_crop_lasso(interaction)
        elif interaction.kind == "patch_lasso":
            self._finish_patch_lasso(interaction)
        elif interaction.kind == "patch_drag":
            self._finish_patch_drag(interaction, scene_pos)
        elif interaction.kind == "brush":
            pass
        elif interaction.kind == "eraser":
            pass
        elif interaction.kind == "text_box":
            self._finish_text_box(interaction, scene_pos)
        elif interaction.kind in {"text_move", "text_resize", "text_rotate"}:
            self._finish_interactive_transform(interaction, commit=True)
        elif interaction.kind in {"move", "resize", "rotate"}:
            self._finish_interactive_transform(interaction, commit=True)

        self._interaction = None
        self._clear_selection_preview()
        self._clear_text_box_preview()
        self._hide_selection_indicator()
        self._sync_brush_cursor(scene_pos)
        event.accept()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().resizeEvent(event)
        self._position_notifications()
        if self._fit_after_resize:
            self.fit_to_view()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._text_editor_item is not None:
            if event.key() == Qt.Key.Key_Escape:
                self.cancel_text_edit()
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
                event.modifiers() & Qt.KeyboardModifier.ControlModifier
            ):
                self.commit_text_edit()
                event.accept()
                return
        elif event.key() == Qt.Key.Key_Delete and self._selected_layer_id is not None:
            self.layer_delete_requested.emit(self._selected_layer_id)
            event.accept()
            return
        self._update_idle_tool_overlays(QApplication.keyboardModifiers(), self._last_scene_pos)
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._update_idle_tool_overlays(QApplication.keyboardModifiers(), self._last_scene_pos)
        super().keyReleaseEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._hide_brush_cursor()
        super().leaveEvent(event)

    def _position_notifications(self) -> None:
        top_margin = 14
        right_margin = 6
        self._notifications.resize_for_viewport(self.viewport().size())
        width = self._notifications.width()
        self._notifications.move(
            max(right_margin, self.viewport().width() - width - right_margin),
            top_margin,
        )
        self._notifications.raise_()

    def _sync_brush_popover(self) -> None:
        if not self._brush_presets:
            return
        self._brush_popover.set_state(
            self._brush_settings,
            self._recent_brushes,
            self._brush_presets,
            self._primary_color,
        )

    def _show_empty_state(self) -> None:
        self._scene.setSceneRect(QRectF(-320, -220, 640, 440))
        text = QGraphicsTextItem("Документ не відкрито")
        text.setDefaultTextColor(QColor("#737f8d"))
        text.setTextWidth(300)
        text.setPos(-150, -14)
        self._scene.addItem(text)

    def _handle_move_tool_press(self, scene_pos: QPointF) -> None:
        selected_item = self._selected_item()
        selected_handle = selected_item.handle_at(scene_pos) if selected_item else None
        if selected_item is not None and selected_handle is not None:
            self._start_transform_interaction(selected_item, selected_handle, scene_pos)
            return

        item = self._top_layer_at(scene_pos)
        if item is not None:
            self.layer_selected.emit(item.layer_id)
            self._start_move_interaction(item, scene_pos)
            return

        self.layer_selected.emit(None)

    def _handle_selection_press(self, event, scene_pos: QPointF) -> None:
        operation, _indicator = self._selection_operation(event.modifiers())
        if operation == "replace" and self._selection_contains(scene_pos):
            self._interaction = _Interaction(
                kind="selection_move",
                start_scene_pos=scene_pos,
                start_selection=self._area_selection.copy() if self._area_selection else None,
            )
            return

        if self._active_tool_id in LASSO_SELECTION_TOOL_IDS:
            self._start_selection_lasso(event, scene_pos)
            return

        if operation == "replace":
            self._set_area_selection_local(None)

        self._interaction = _Interaction(
            kind="selection_draw",
            start_scene_pos=scene_pos,
            start_selection=self._area_selection.copy() if self._area_selection else None,
            operation=operation,
        )
        self._update_selection_draw(self._interaction, scene_pos, event.modifiers())

    def _handle_crop_press(self, event, scene_pos: QPointF) -> None:
        handle = self._crop_handle_at(scene_pos)
        if handle is None:
            self._start_crop_lasso(event, scene_pos)
            return
        self._interaction = _Interaction(
            kind="crop_resize",
            start_scene_pos=scene_pos,
            handle=handle,
            crop_rect=QRectF(self._crop_rect),
        )

    def _start_crop_lasso(self, event, scene_pos: QPointF) -> None:
        path = QPainterPath(scene_pos)
        keep_selection = not bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        self._interaction = _Interaction(
            kind="crop_lasso",
            start_scene_pos=scene_pos,
            lasso_path=path,
            keep_selection=keep_selection,
        )
        self._set_selection_preview(SelectionModel(path))
        self._set_selection_indicator("" if keep_selection else "-", scene_pos)

    def _handle_patch_press(self, scene_pos: QPointF) -> None:
        if self._selection_contains(scene_pos) and self._area_selection is not None:
            self._interaction = _Interaction(
                kind="patch_drag",
                start_scene_pos=scene_pos,
                start_selection=self._area_selection.copy(),
            )
            return

        path = QPainterPath(scene_pos)
        self._interaction = _Interaction(
            kind="patch_lasso",
            start_scene_pos=scene_pos,
            lasso_path=path,
        )
        self._set_selection_preview(SelectionModel(path))

    def _handle_clone_stamp_press(self, event, scene_pos: QPointF) -> None:
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self._stamp_source = QPointF(scene_pos)
            self._sync_stamp_markers(highlight_source=True, preview_pos=scene_pos)
            return

        if self._stamp_source is None:
            self._notifications.push(
                "Штамп",
                "Спочатку затисни Alt і клікни по ділянці, звідки копіювати пікселі.",
            )
            self._position_notifications()
            return

        offset = self._stamp_source - scene_pos
        self._interaction = _Interaction(
            kind="stamp",
            start_scene_pos=scene_pos,
            stamp_offset=offset,
        )
        self._update_clone_stamp(self._interaction, scene_pos)

    def _show_brush_popover(self, event) -> None:
        self._sync_brush_popover()
        self._hide_brush_cursor()
        self._brush_popover.show_at(self._event_pos(event))

    def _start_brush_stroke(self, scene_pos: QPointF) -> None:
        if not self._is_inside_canvas(scene_pos):
            return
        self._interaction = _Interaction(kind="brush", start_scene_pos=scene_pos)
        self.brush_stroke_requested.emit([QPointF(scene_pos)])

    def _start_eraser_stroke(self, scene_pos: QPointF) -> None:
        if not self._is_inside_canvas(scene_pos):
            return
        if not self._has_selected_visible_layer():
            self._notifications.push(
                "Гумка",
                "Обери шар у панелі шарів, щоб чистити його вміст.",
            )
            self._position_notifications()
            return
        self._interaction = _Interaction(kind="eraser", start_scene_pos=scene_pos)
        self.eraser_stroke_requested.emit([QPointF(scene_pos)])

    def _handle_text_press(self, scene_pos: QPointF, force_new: bool = False) -> None:
        if not self._is_inside_canvas(scene_pos):
            return

        text_item = None if force_new else self._top_text_layer_at(scene_pos)
        if text_item is not None and self._active_tool_id not in TEXT_MASK_TOOL_IDS:
            self.layer_selected.emit(text_item.layer_id)
            if (
                self._text_edit_session is None
                or self._text_edit_session.layer_id != text_item.layer_id
            ):
                self._start_text_edit_for_layer(text_item.layer)
            return

        self._interaction = _Interaction(
            kind="text_box",
            start_scene_pos=scene_pos,
            text_rect=QRectF(scene_pos, scene_pos),
        )
        self._update_text_box(self._interaction, scene_pos)

    def _update_text_box(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        rect = QRectF(interaction.start_scene_pos, scene_pos).normalized()
        interaction.text_rect = rect
        if self._text_box_preview_item is None:
            pen = QPen(QColor("#36c28f"), 1.4, Qt.PenStyle.DashLine)
            self._text_box_preview_item = self._scene.addRect(rect, pen)
            self._text_box_preview_item.setZValue(2750)
        else:
            self._text_box_preview_item.setRect(rect)

    def _finish_text_box(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        rect = QRectF(interaction.start_scene_pos, scene_pos).normalized()
        if self._is_single_click_text_box(interaction, scene_pos):
            rect = self._auto_text_box_rect(interaction.start_scene_pos)
        style = self._text_style.copy()
        self._fit_text_style_to_box(style, rect)
        self._start_text_edit(
            layer_id=None,
            text=DEFAULT_TEXT_PLACEHOLDER,
            box=rect,
            style=style,
            geometry=self._current_text_geometry(rect),
            is_mask=self._active_tool_id in TEXT_MASK_TOOL_IDS,
        )

    def _is_single_click_text_box(self, interaction: _Interaction, scene_pos: QPointF) -> bool:
        start = self.mapFromScene(interaction.start_scene_pos)
        end = self.mapFromScene(scene_pos)
        return (
            abs(end.x() - start.x()) < TEXT_BOX_CLICK_DRAG_THRESHOLD_PX
            or abs(end.y() - start.y()) < TEXT_BOX_CLICK_DRAG_THRESHOLD_PX
        )

    def _auto_text_box_rect(self, center: QPointF) -> QRectF:
        if self._document is None:
            return QRectF(center.x() - 40, center.y() - 20, 80, 40)

        zoom = max(0.01, abs(self.transform().m11()))
        viewport_size = self.viewport().size()
        canvas_screen_width = self._document.canvas_width * zoom
        canvas_screen_height = self._document.canvas_height * zoom
        available_screen_width = max(1.0, min(float(viewport_size.width()), canvas_screen_width))
        available_screen_height = max(1.0, min(float(viewport_size.height()), canvas_screen_height))
        width = available_screen_width * TEXT_AUTO_BOX_RATIO / zoom
        height = available_screen_height * TEXT_AUTO_BOX_RATIO / zoom
        return QRectF(
            center.x() - width / 2,
            center.y() - height / 2,
            width,
            height,
        )

    def _start_text_edit_for_layer(self, layer) -> None:
        if layer.text is None:
            return

        transform = layer.transform
        width = max(1.0, abs(transform.width))
        height = max(1.0, abs(transform.height))
        box = QRectF(
            transform.center_x - width / 2,
            transform.center_y - height / 2,
            width,
            height,
        )
        self._text_style = layer.text.style.copy()
        self._text_geometry = layer.text.geometry.copy()
        self._text_layout = layer.text.layout.copy()
        self._text_alignment = layer.text.geometry.alignment
        self._text_direction = layer.text.geometry.direction
        self._start_text_edit(
            layer_id=layer.id,
            text=layer.text.content.text,
            box=box,
            style=layer.text.style.copy(),
            geometry=layer.text.geometry.copy(),
            is_mask=False,
            rotation_degrees=transform.rotation_degrees,
        )

    def _start_text_edit(
        self,
        layer_id: str | None,
        text: str,
        box: QRectF,
        style: TextStyle,
        geometry: TextGeometry,
        is_mask: bool,
        rotation_degrees: float = 0.0,
    ) -> None:
        self._finish_text_editor(remove_only=True)
        self._text_style = style.copy()
        self._text_geometry = geometry.copy()
        self._text_alignment = geometry.alignment
        self._text_direction = geometry.direction

        item = TextEditorItem()
        item.document().setDocumentMargin(0)
        item.setPlainText(text)
        item.setTextWidth(max(1.0, box.width()))
        item.setPos(box.topLeft())
        item.setTransformOriginPoint(max(1.0, box.width()) / 2, max(1.0, box.height()) / 2)
        item.setRotation(rotation_degrees)
        item.set_frame_rect(QRectF(0, 0, max(1.0, box.width()), max(1.0, box.height())))
        if self._document is not None:
            item.set_canvas_rect(
                QRectF(0, 0, self._document.canvas_width, self._document.canvas_height)
            )
        item.commit_requested.connect(self.commit_text_edit)
        item.cancel_requested.connect(self.cancel_text_edit)
        item.document().contentsChanged.connect(self._emit_text_content_changed)
        self._scene.addItem(item)
        self._text_editor_item = item
        self._text_edit_session = _TextEditSession(
            layer_id=layer_id,
            initial_text=text,
            style=style.copy(),
            layout=self._text_layout.copy(),
            geometry=geometry.copy(),
            is_mask=is_mask,
        )
        self._set_text_source_layer_visible(False)
        self._sync_text_editor_style()
        item.setFocus(Qt.FocusReason.MouseFocusReason)
        cursor = item.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        item.setTextCursor(cursor)
        self.text_editing_changed.emit(True)
        self.text_content_changed.emit(text)
        if layer_id is None and not is_mask:
            self._request_text_layer_for_editor(text, box, style, geometry, rotation_degrees)

    def _request_text_layer_for_editor(
        self,
        text: str,
        box: QRectF,
        style: TextStyle,
        geometry: TextGeometry,
        rotation_degrees: float,
    ) -> None:
        self._text_layer_create_in_progress = True
        try:
            self.text_layer_create_requested.emit(
                text,
                box,
                style.copy(),
                self._text_layout.copy(),
                geometry.copy(),
                rotation_degrees,
            )
        finally:
            self._text_layer_create_in_progress = False

    def _text_editor_hit_at(self, scene_pos: QPointF) -> str | None:
        if self._text_editor_item is None:
            return None
        local_pos = self._text_editor_item.mapFromScene(scene_pos)
        handle = self._text_editor_item.handle_at(local_pos)
        if handle is not None:
            return handle
        if self._text_editor_item.frame_edge_contains(local_pos):
            return "move"
        if self._text_editor_item.text_contains(local_pos):
            return "text"
        return None

    def _selected_text_layer_frame_hit_at(self, scene_pos: QPointF) -> str | None:
        selected_item = self._selected_item()
        if (
            selected_item is None
            or selected_item.layer.kind != "text"
            or selected_item.layer.text is None
            or not selected_item.layer.effective_visible
        ):
            return None

        handle = selected_item.handle_at(scene_pos)
        if handle is not None:
            return handle
        if self._text_layer_frame_edge_contains(selected_item.layer.transform, scene_pos):
            return "move"
        return None

    def _text_layer_frame_edge_contains(self, transform: LayerTransform, scene_pos: QPointF) -> bool:
        local_pos = self._scene_to_layer_local(transform, scene_pos)
        width = max(1.0, abs(transform.width))
        height = max(1.0, abs(transform.height))
        outer = QRectF(0, 0, width, height).adjusted(
            -TEXT_FRAME_EDGE_HIT_PADDING,
            -TEXT_FRAME_EDGE_HIT_PADDING,
            TEXT_FRAME_EDGE_HIT_PADDING,
            TEXT_FRAME_EDGE_HIT_PADDING,
        )
        inner = QRectF(0, 0, width, height).adjusted(
            TEXT_FRAME_EDGE_HIT_PADDING,
            TEXT_FRAME_EDGE_HIT_PADDING,
            -TEXT_FRAME_EDGE_HIT_PADDING,
            -TEXT_FRAME_EDGE_HIT_PADDING,
        )
        return outer.contains(local_pos) and not inner.contains(local_pos)

    def _update_text_tool_cursor(self, scene_pos: QPointF) -> None:
        if self._active_tool_id not in TEXT_TOOL_IDS:
            return

        hit = (
            self._text_editor_hit_at(scene_pos)
            if self._text_editor_item is not None
            else self._selected_text_layer_frame_hit_at(scene_pos)
        )
        cursor = self._text_cursor_for_hit(hit)
        self.viewport().setCursor(cursor)
        if self._text_editor_item is not None:
            self._text_editor_item.setCursor(cursor)

    def _text_cursor_for_hit(self, hit: str | None) -> Qt.CursorShape:
        if hit == "move":
            return Qt.CursorShape.SizeAllCursor
        if hit == "rotate":
            return Qt.CursorShape.CrossCursor
        if hit in {"n", "s"}:
            return Qt.CursorShape.SizeVerCursor
        if hit in {"e", "w"}:
            return Qt.CursorShape.SizeHorCursor
        if hit in {"nw", "se"}:
            return Qt.CursorShape.SizeFDiagCursor
        if hit in {"ne", "sw"}:
            return Qt.CursorShape.SizeBDiagCursor
        return Qt.CursorShape.IBeamCursor

    def _start_text_editor_transform(self, hit: str, scene_pos: QPointF) -> None:
        transform = self._current_text_editor_transform()
        if transform is None:
            return
        if self._text_editor_item is not None:
            mode = "rotate" if hit == "rotate" else "move" if hit == "move" else "resize"
            self._text_editor_item.begin_interactive_transform(mode)
        if hit == "rotate":
            self._interaction = _Interaction(
                kind="text_rotate",
                start_scene_pos=scene_pos,
                start_transform=transform,
                handle=hit,
                start_pointer_angle=self._angle_to_point(transform, scene_pos),
            )
            return
        if hit == "move":
            self._interaction = _Interaction(
                kind="text_move",
                start_scene_pos=scene_pos,
                start_transform=transform,
            )
            return
        self._interaction = _Interaction(
            kind="text_resize",
            start_scene_pos=scene_pos,
            start_transform=transform,
            handle=hit,
        )

    def _update_text_editor_move(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.start_transform is None:
            return
        delta = scene_pos - interaction.start_scene_pos
        self._apply_text_editor_transform(interaction.start_transform.moved(delta.x(), delta.y()))

    def _update_text_editor_resize(self, interaction: _Interaction, scene_pos: QPointF, modifiers) -> None:
        if interaction.start_transform is None or interaction.handle is None:
            return
        delta = scene_pos - interaction.start_scene_pos
        symmetric = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        transform = self._resized_text_transform(
            interaction.start_transform,
            interaction.handle,
            delta,
            symmetric,
        )
        self._apply_text_editor_transform(transform)

    def _update_text_editor_rotate(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.start_transform is None:
            return
        self._apply_text_editor_transform(self._rotated_transform(interaction, scene_pos))

    def _current_text_editor_transform(self) -> LayerTransform | None:
        if self._text_editor_item is None:
            return None
        frame = self._text_editor_item.frame_rect()
        if frame.isNull():
            return None
        center = self._text_editor_item.mapToScene(frame.center())
        return LayerTransform(
            center_x=center.x(),
            center_y=center.y(),
            width=max(1.0, frame.width()),
            height=max(1.0, frame.height()),
            rotation_degrees=self._text_editor_item.rotation(),
        )

    def _apply_text_editor_transform(self, transform: LayerTransform) -> None:
        if self._text_editor_item is None:
            return
        width = max(12.0, abs(transform.width))
        height = max(12.0, abs(transform.height))
        top_left = QPointF(transform.center_x - width / 2, transform.center_y - height / 2)
        frame = self._text_editor_item.frame_rect()
        size_changed = (
            abs(frame.width() - width) > 0.01
            or abs(frame.height() - height) > 0.01
        )
        position_changed = (self._text_editor_item.pos() - top_left).manhattanLength() > 0.01
        rotation_changed = abs(self._text_editor_item.rotation() - transform.rotation_degrees) > 0.001

        if position_changed:
            self._text_editor_item.setPos(top_left)
        if size_changed:
            self._text_editor_item.setTextWidth(width)
            self._text_editor_item.setTransformOriginPoint(width / 2, height / 2)
            self._text_editor_item.set_frame_rect(QRectF(0, 0, width, height))
        if rotation_changed:
            self._text_editor_item.setRotation(transform.rotation_degrees)
        if size_changed and not self._text_editor_item.is_interactive_resize():
            self._sync_text_editor_style()

    def _resized_text_transform(
        self,
        start: LayerTransform,
        handle: str,
        scene_delta: QPointF,
        symmetric: bool,
    ) -> LayerTransform:
        local_delta = self._scene_delta_to_local(scene_delta, start.rotation_degrees)
        factor = 2.0 if symmetric else 1.0
        width = start.width
        height = start.height
        center_shift_x = 0.0
        center_shift_y = 0.0

        if "e" in handle:
            width = start.width + local_delta.x() * factor
            center_shift_x = 0.0 if symmetric else local_delta.x() / 2
        elif "w" in handle:
            width = start.width - local_delta.x() * factor
            center_shift_x = 0.0 if symmetric else local_delta.x() / 2

        if "s" in handle:
            height = start.height + local_delta.y() * factor
            center_shift_y = 0.0 if symmetric else local_delta.y() / 2
        elif "n" in handle:
            height = start.height - local_delta.y() * factor
            center_shift_y = 0.0 if symmetric else local_delta.y() / 2

        width = max(12.0, width)
        height = max(12.0, height)
        scene_shift = self._local_delta_to_scene(
            QPointF(center_shift_x, center_shift_y),
            start.rotation_degrees,
        )
        return LayerTransform(
            center_x=start.center_x + scene_shift.x(),
            center_y=start.center_y + scene_shift.y(),
            width=width,
            height=height,
            rotation_degrees=start.rotation_degrees,
        )

    def _sync_text_editor_style(self) -> None:
        if self._text_editor_item is None:
            return

        text_data = self._current_text_editor_data()
        if text_data is None:
            return

        frame = self._text_editor_item.frame_rect()
        frame_width = (
            frame.width()
            if not frame.isNull()
            else max(1.0, self._text_editor_item.textWidth())
        )
        padding = max(0.0, text_data.geometry.padding)
        self._text_editor_item.document().setUseDesignMetrics(
            self._text_style.anti_alias == TextAntiAliasMode.SMOOTH
        )
        self._text_editor_item.document().setDocumentMargin(padding)
        self._text_editor_item.setTextWidth(max(1.0, frame_width - padding * 2))

        font = self._text_engine.font_for_text(text_data)
        self._text_editor_item.set_text_appearance(
            font,
            self._effective_text_editor_color(),
        )

        option = self._text_editor_item.document().defaultTextOption()
        option.setWrapMode(
            QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere
            if self._text_layout.hyphenation
            else QTextOption.WrapMode.WordWrap
        )
        option.setUseDesignMetrics(self._text_style.anti_alias == TextAntiAliasMode.SMOOTH)
        option.setAlignment(self._qt_text_alignment(self._text_alignment))
        if self._text_direction == TextDirection.RIGHT_TO_LEFT:
            option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        elif self._text_direction == TextDirection.LEFT_TO_RIGHT:
            option.setTextDirection(Qt.LayoutDirection.LeftToRight)
        else:
            option.setTextDirection(Qt.LayoutDirection.LayoutDirectionAuto)
        self._text_editor_item.document().setDefaultTextOption(option)

        cursor = QTextCursor(self._text_editor_item.document())
        cursor.select(QTextCursor.SelectionType.Document)
        block_format = QTextBlockFormat()
        block_format.setLeftMargin(text_data.geometry.indent_left)
        block_format.setRightMargin(text_data.geometry.indent_right)
        block_format.setTextIndent(text_data.geometry.first_line_indent)
        block_format.setTopMargin(text_data.geometry.space_before)
        block_format.setBottomMargin(text_data.geometry.space_after)
        if self._text_style.leading is not None:
            block_format.setLineHeight(
                max(1.0, self._text_style.leading),
                QTextBlockFormat.LineHeightTypes.FixedHeight.value,
            )
        cursor.mergeBlockFormat(block_format)

        rect = self._text_editor_item.boundingRect()
        document_size = self._text_editor_item.document().size()
        frame_height = frame.height() if not frame.isNull() else rect.height()
        overflow = document_size.height() > frame_height + 2
        self._text_editor_item.set_frame_rect(
            QRectF(
                0,
                0,
                max(1.0, frame_width),
                max(1.0, frame_height),
            ),
            overflow,
        )
        self._sync_text_editor_vector_styles()

    def _effective_text_editor_color(self) -> QColor:
        color = QColor(self._text_style.color)
        if self._document is None or self._text_edit_session is None:
            return color
        layer_id = self._text_edit_session.layer_id
        if layer_id is None:
            return color
        layer = self._document.layer_by_id(layer_id)
        if layer is None or not layer.styles.visible:
            return color

        for style in reversed(layer.styles.styles):
            if (
                style.kind != LayerStyleKind.COLOR_OVERLAY
                or not style.enabled
                or not style.visible
            ):
                continue
            overlay = QColor(str(style.settings.get("color", "#36c28f")))
            if not overlay.isValid():
                continue
            opacity = max(0.0, min(1.0, float(style.settings.get("opacity", 100)) / 100.0))
            color = QColor(
                round(color.red() * (1.0 - opacity) + overlay.red() * opacity),
                round(color.green() * (1.0 - opacity) + overlay.green() * opacity),
                round(color.blue() * (1.0 - opacity) + overlay.blue() * opacity),
                color.alpha(),
            )
        return color

    def _finish_text_editor(self, remove_only: bool) -> None:
        del remove_only
        self._set_text_source_layer_visible(True)
        if self._text_style_effects_item is not None:
            self._scene.removeItem(self._text_style_effects_item)
            self._text_style_effects_item = None
        if self._text_editor_item is not None:
            self._scene.removeItem(self._text_editor_item)
            self._text_editor_item = None
        if self._text_edit_session is not None:
            self._text_edit_session = None
            self.text_editing_changed.emit(False)
            self.text_content_changed.emit("")

    def _set_text_source_layer_visible(self, visible: bool) -> None:
        if self._text_edit_session is None or self._text_edit_session.layer_id is None:
            return

        item = self._layer_items.get(self._text_edit_session.layer_id)
        if item is None:
            return

        layer = (
            self._document.layer_by_id(self._text_edit_session.layer_id)
            if self._document is not None
            else None
        )
        item.setVisible(visible and bool(layer is None or layer.effective_visible))
        if visible and self._text_style_effects_item is not None:
            self._text_style_effects_item.set_layer(None)
        elif not visible:
            self._sync_text_style_effects(layer)

    def _sync_text_style_effects(self, layer) -> None:
        if layer is None or self._document is None:
            if self._text_style_effects_item is not None:
                self._text_style_effects_item.set_layer(None)
            return
        if self._text_edit_session is None or self._text_edit_session.layer_id != layer.id:
            return

        if layer.kind == "text" and self._text_editor_item is not None:
            if self._text_style_effects_item is not None:
                self._text_style_effects_item.set_layer(None)
            self._sync_text_editor_vector_styles()
            return

        canvas_rect = QRectF(0, 0, self._document.canvas_width, self._document.canvas_height)
        if self._text_style_effects_item is None:
            self._text_style_effects_item = LayerStyleEffectsItem(canvas_rect)
            self._scene.addItem(self._text_style_effects_item)
        self._text_style_effects_item.set_canvas_rect(canvas_rect)
        self._text_style_effects_item.set_layer(layer)
        source_item = self._layer_items.get(layer.id)
        if source_item is not None:
            self._text_style_effects_item.setZValue(source_item.zValue())

    def _sync_text_editor_vector_styles(self) -> None:
        if self._text_editor_item is None:
            return
        layer = None
        if (
            self._document is not None
            and self._text_edit_session is not None
            and self._text_edit_session.layer_id is not None
        ):
            layer = self._document.layer_by_id(self._text_edit_session.layer_id)

        styles = []
        if layer is not None and layer.styles.visible:
            styles = [
                style
                for style in layer.styles.styles
                if style.enabled and style.visible
            ]
        text_data = self._current_text_editor_data()
        frame = self._text_editor_item.frame_rect()
        needs_vector_path = bool(styles) or (
            abs(self._text_style.vertical_scale - 100.0) > 0.01
            or abs(self._text_style.baseline_shift) > 0.01
            or self._text_style.script != "normal"
            or self._text_layout.kerning_mode == "optical"
            or self._text_geometry.paragraph_mode
            in {"justify_center", "justify_right", "justify_all"}
        )
        text_path = (
            self._text_engine.render_path(text_data, frame.size().toSize())
            if needs_vector_path and text_data is not None and not frame.isNull()
            else None
        )
        self._text_editor_item.set_vector_style_effects(
            styles,
            self._text_style.anti_alias,
            self._text_style.color,
            text_path,
        )

    def _emit_text_content_changed(self) -> None:
        if self._text_editor_item is not None:
            self.text_content_changed.emit(self._text_editor_item.toPlainText())
            self._sync_text_editor_vector_styles()

    def _current_text_editor_data(self) -> TextLayerData | None:
        if self._text_editor_item is None:
            return None

        frame = self._text_editor_item.frame_rect()
        if frame.isNull():
            frame = QRectF(
                0,
                0,
                max(1.0, self._text_editor_item.textWidth()),
                max(1.0, self._text_style.font_size * 1.55),
            )
        geometry = (
            self._text_edit_session.geometry.copy()
            if self._text_edit_session is not None
            else TextGeometry(QRectF(frame))
        )
        geometry.box = QRectF(0, 0, max(1.0, frame.width()), max(1.0, frame.height()))
        geometry.alignment = self._text_alignment
        geometry.direction = self._text_direction
        return TextLayerData(
            TextContent(self._text_editor_item.toPlainText()),
            self._text_style.copy(),
            geometry,
            self._text_layout.copy(),
        )

    def _text_editor_scene_rect(self) -> QRectF:
        if self._text_editor_item is None:
            return QRectF()

        rect = self._text_editor_item.frame_rect()
        if rect.isNull():
            rect = QRectF(
                0,
                0,
                max(1.0, self._text_editor_item.textWidth()),
                max(1.0, self._text_style.font_size * 1.55),
            )
        return QRectF(self._text_editor_item.pos(), rect.size())

    def _fit_text_style_to_box(self, style: TextStyle, box: QRectF) -> None:
        available_height = max(1.0, box.height())
        line_factor = 1.35
        required_height = style.font_size * line_factor * 3
        if required_height <= available_height:
            return
        style.font_size = max(1.0, min(style.font_size, available_height / (line_factor * 3)))

    def _text_editor_contains(self, scene_pos: QPointF) -> bool:
        if self._text_editor_item is None:
            return False
        return self._text_editor_item.contains(self._text_editor_item.mapFromScene(scene_pos))

    def _clear_text_box_preview(self) -> None:
        if self._text_box_preview_item is not None:
            self._scene.removeItem(self._text_box_preview_item)
            self._text_box_preview_item = None

    def _current_text_geometry(self, box: QRectF) -> TextGeometry:
        geometry = self._text_geometry.copy()
        geometry.box = QRectF(0, 0, max(1.0, box.width()), max(1.0, box.height()))
        geometry.alignment = self._text_alignment
        geometry.direction = self._text_direction
        return geometry

    def _emit_selected_text_style(self) -> None:
        if self._text_editor_item is not None:
            return
        if self._document is None or self._selected_layer_id is None:
            return
        layer = self._document.layer_by_id(self._selected_layer_id)
        if layer is None or layer.text is None:
            return
        geometry = layer.text.geometry.copy()
        geometry.alignment = self._text_alignment
        geometry.direction = self._text_direction
        self._copy_paragraph_geometry(self._text_geometry, geometry)
        self.text_layer_style_requested.emit(
            layer.id,
            self._text_style.copy(),
            self._text_layout.copy(),
            geometry,
        )

    def _copy_paragraph_geometry(self, source: TextGeometry, target: TextGeometry) -> None:
        target.indent_left = source.indent_left
        target.indent_right = source.indent_right
        target.first_line_indent = source.first_line_indent
        target.space_before = source.space_before
        target.space_after = source.space_after
        target.paragraph_mode = source.paragraph_mode

    def _text_mask_selection(
        self,
        text: str,
        box: QRectF,
        style: TextStyle,
        geometry: TextGeometry,
    ) -> SelectionModel:
        path = QPainterPath()
        font = text_style_font(style)
        line_height = style.leading or style.font_size * 1.35

        if geometry.direction == TextDirection.TOP_TO_BOTTOM:
            y = box.top() + style.font_size
            for char in text:
                if char == "\n":
                    y += line_height
                    continue
                path.addText(QPointF(box.left(), y), font, char)
                y += line_height
        else:
            y = box.top() + style.font_size
            for line in text.splitlines() or [text]:
                path.addText(QPointF(box.left(), y), font, line)
                y += line_height
        return SelectionModel(path)

    def _open_text_edit_menu(self, event) -> None:
        if self._text_editor_item is None:
            return

        menu = QMenu(self)
        convert_point = menu.addAction("Перетворити на точковий текст")
        convert_paragraph = menu.addAction("Перетворити на абзацний текст")
        placeholder = menu.addAction("Placeholder Text")
        glyphs = menu.addAction("Альтернативні гліфи")
        glyphs.setEnabled(False)
        action = menu.exec(self._event_global_pos(event))
        if action == placeholder:
            self._text_editor_item.setPlainText(
                "Lorem ipsum dolor sit amet, consectetur adipiscing elit. "
                "Praesent panel posuere massa, sed lettering nunc."
            )
        elif action == convert_point:
            width = max(1.0, self._text_editor_item.document().idealWidth())
            self._text_editor_item.setTextWidth(width)
        elif action == convert_paragraph:
            self._text_editor_item.setTextWidth(max(220.0, self._text_editor_item.textWidth()))
        self._sync_text_editor_style()

    def _qt_text_alignment(self, alignment: TextAlignment) -> Qt.AlignmentFlag:
        if alignment == TextAlignment.CENTER:
            return Qt.AlignmentFlag.AlignHCenter
        if alignment == TextAlignment.RIGHT:
            return Qt.AlignmentFlag.AlignRight
        if alignment == TextAlignment.JUSTIFY:
            return Qt.AlignmentFlag.AlignJustify
        return Qt.AlignmentFlag.AlignLeft

    def _start_move_interaction(self, item: LayerGraphicsItem, scene_pos: QPointF) -> None:
        item.begin_interactive_transform()
        self._interaction = _Interaction(
            kind="move",
            layer_id=item.layer_id,
            start_scene_pos=scene_pos,
            start_transform=item.layer.transform.copy(),
        )

    def _start_transform_interaction(
        self,
        item: LayerGraphicsItem,
        handle: str,
        scene_pos: QPointF,
    ) -> None:
        item.begin_interactive_transform()
        if handle == "rotate":
            self._interaction = _Interaction(
                kind="rotate",
                layer_id=item.layer_id,
                start_scene_pos=scene_pos,
                start_transform=item.layer.transform.copy(),
                handle=handle,
                start_pointer_angle=self._angle_to_point(item.layer.transform, scene_pos),
            )
            return

        self._interaction = _Interaction(
            kind="resize",
            layer_id=item.layer_id,
            start_scene_pos=scene_pos,
            start_transform=item.layer.transform.copy(),
            handle=handle,
        )

    def _preview_layer_transform(
        self,
        interaction: _Interaction,
        transform: LayerTransform,
    ) -> None:
        if self._document is None or interaction.layer_id is None:
            return
        layer = self._document.layer_by_id(interaction.layer_id)
        item = self._layer_items.get(interaction.layer_id)
        if layer is None or item is None:
            return

        preview = transform.copy()
        interaction.current_transform = preview
        layer.transform = preview
        item.sync_transform_from_model()

    def _finish_interactive_transform(
        self,
        interaction: _Interaction,
        *,
        commit: bool,
    ) -> None:
        if interaction.kind in {"move", "resize", "rotate"}:
            item = (
                self._layer_items.get(interaction.layer_id)
                if interaction.layer_id is not None
                else None
            )
            if item is not None:
                item.end_interactive_transform()
            if (
                commit
                and interaction.layer_id is not None
                and interaction.current_transform is not None
            ):
                self.layer_transform_changed.emit(
                    interaction.layer_id,
                    interaction.current_transform.copy(),
                )
            return

        if interaction.kind in {"text_move", "text_resize", "text_rotate"}:
            if self._text_editor_item is not None:
                self._text_editor_item.end_interactive_transform()
                if interaction.kind == "text_resize":
                    self._sync_text_editor_style()

    def _update_selection_draw(
        self,
        interaction: _Interaction,
        scene_pos: QPointF,
        modifiers: Qt.KeyboardModifier,
    ) -> None:
        operation, indicator = self._selection_operation(modifiers)
        interaction.operation = operation
        rect = QRectF(interaction.start_scene_pos, scene_pos).normalized()
        new_selection = SelectionModel.from_rect(rect)
        preview = self._combined_selection_preview(interaction.start_selection, new_selection, operation)
        self._set_selection_preview(preview)
        self._set_selection_indicator(indicator, scene_pos)

    def _finish_selection_draw(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        rect = QRectF(interaction.start_scene_pos, scene_pos).normalized()
        if rect.width() < 2 or rect.height() < 2:
            result = None if interaction.operation == "replace" else interaction.start_selection
            self.area_selection_changed.emit(result.copy() if result else None)
            return

        new_selection = SelectionModel.from_rect(rect)
        result = self._combined_selection_preview(
            interaction.start_selection,
            new_selection,
            interaction.operation,
        )
        self.area_selection_changed.emit(result.copy() if result else None)

    def _start_selection_lasso(self, event, scene_pos: QPointF) -> None:
        operation, indicator = self._selection_operation(event.modifiers())
        if operation == "replace":
            self._set_area_selection_local(None)

        path = QPainterPath(scene_pos)
        self._interaction = _Interaction(
            kind="selection_lasso",
            start_scene_pos=scene_pos,
            start_selection=self._area_selection.copy() if self._area_selection else None,
            operation=operation,
            lasso_path=path,
        )
        self._set_selection_preview(SelectionModel(path))
        self._set_selection_indicator(indicator, scene_pos)

    def _update_selection_lasso(
        self,
        interaction: _Interaction,
        scene_pos: QPointF,
        modifiers,
    ) -> None:
        if interaction.lasso_path is None:
            return
        interaction.lasso_path.lineTo(scene_pos)
        operation, indicator = self._selection_operation(modifiers)
        interaction.operation = operation
        preview_path = QPainterPath(interaction.lasso_path)
        preview_path.closeSubpath()
        preview = self._combined_selection_preview(
            interaction.start_selection,
            SelectionModel(preview_path),
            operation,
        )
        self._set_selection_preview(preview)
        self._set_selection_indicator(indicator, scene_pos)

    def _finish_selection_lasso(self, interaction: _Interaction) -> None:
        if interaction.lasso_path is None:
            return
        path = QPainterPath(interaction.lasso_path)
        path.closeSubpath()
        if path.boundingRect().width() < 2 or path.boundingRect().height() < 2:
            result = None if interaction.operation == "replace" else interaction.start_selection
            self.area_selection_changed.emit(result.copy() if result else None)
            return
        result = self._combined_selection_preview(
            interaction.start_selection,
            SelectionModel(path),
            interaction.operation,
        )
        self.area_selection_changed.emit(result.copy() if result else None)

    def _update_selection_move(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.start_selection is None:
            return
        delta = scene_pos - interaction.start_scene_pos
        self._set_area_selection_local(interaction.start_selection.moved(delta.x(), delta.y()))

    def _update_crop_resize(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.crop_rect is None or interaction.handle is None:
            return
        delta = scene_pos - interaction.start_scene_pos
        rect = QRectF(interaction.crop_rect)
        if "w" in interaction.handle:
            rect.setLeft(rect.left() + delta.x())
        if "e" in interaction.handle:
            rect.setRight(rect.right() + delta.x())
        if "n" in interaction.handle:
            rect.setTop(rect.top() + delta.y())
        if "s" in interaction.handle:
            rect.setBottom(rect.bottom() + delta.y())
        self._crop_rect = self._normalized_min_rect(rect, 8.0)
        self._sync_crop_overlay()
        self._update_scene_rect()

    def _update_crop_lasso(self, interaction: _Interaction, scene_pos: QPointF, modifiers) -> None:
        if interaction.lasso_path is None:
            return
        interaction.keep_selection = not bool(modifiers & Qt.KeyboardModifier.AltModifier)
        interaction.lasso_path.lineTo(scene_pos)
        preview_path = QPainterPath(interaction.lasso_path)
        preview_path.closeSubpath()
        self._set_selection_preview(SelectionModel(preview_path))
        self._set_selection_indicator("" if interaction.keep_selection else "-", scene_pos)

    def _finish_crop_lasso(self, interaction: _Interaction) -> None:
        if interaction.lasso_path is None:
            return
        path = QPainterPath(interaction.lasso_path)
        path.closeSubpath()
        if path.boundingRect().width() < 2 or path.boundingRect().height() < 2:
            return
        self.crop_selection_requested.emit(SelectionModel(path), interaction.keep_selection)

    def _update_patch_lasso(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.lasso_path is None:
            return
        interaction.lasso_path.lineTo(scene_pos)
        preview_path = QPainterPath(interaction.lasso_path)
        preview_path.closeSubpath()
        self._set_selection_preview(SelectionModel(preview_path))

    def _finish_patch_lasso(self, interaction: _Interaction) -> None:
        if interaction.lasso_path is None:
            return
        path = QPainterPath(interaction.lasso_path)
        path.closeSubpath()
        if path.boundingRect().width() < 2 or path.boundingRect().height() < 2:
            return
        self.area_selection_changed.emit(SelectionModel(path))

    def _update_patch_drag(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.start_selection is None:
            return
        delta = scene_pos - interaction.start_scene_pos
        self._set_selection_preview(interaction.start_selection.moved(delta.x(), delta.y()))

    def _finish_patch_drag(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.start_selection is None:
            return
        donor_offset = scene_pos - interaction.start_scene_pos
        self.patch_requested.emit(interaction.start_selection, donor_offset)

    def _update_clone_stamp(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if interaction.stamp_offset is None:
            return
        source = scene_pos + interaction.stamp_offset
        self.stamp_requested.emit(scene_pos, source, STAMP_RADIUS)

    def _update_brush_stroke(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if self._document is None:
            return
        points = [QPointF(interaction.start_scene_pos), QPointF(scene_pos)]
        self.brush_stroke_requested.emit(points)
        interaction.start_scene_pos = scene_pos

    def _update_eraser_stroke(self, interaction: _Interaction, scene_pos: QPointF) -> None:
        if self._document is None:
            return
        points = [QPointF(interaction.start_scene_pos), QPointF(scene_pos)]
        self.eraser_stroke_requested.emit(points)
        interaction.start_scene_pos = scene_pos

    def _combined_selection_preview(
        self,
        base: SelectionModel | None,
        new_selection: SelectionModel,
        operation: str,
    ) -> SelectionModel | None:
        if operation == "replace":
            return new_selection
        if base is None:
            return new_selection if operation == "add" else None
        return base.combined(new_selection, operation)

    def _set_selection_preview(self, selection: SelectionModel | None) -> None:
        if selection is None or selection.path.isEmpty():
            self._clear_selection_preview()
            return

        if self._selection_preview_item is None:
            self._selection_preview_item = SelectionGraphicsItem(selection.path, preview=True)
            self._scene.addItem(self._selection_preview_item)
        else:
            self._selection_preview_item.setPath(selection.path)

    def _clear_selection_preview(self) -> None:
        if self._selection_preview_item is not None:
            self._scene.removeItem(self._selection_preview_item)
            self._selection_preview_item = None

    def _set_area_selection_local(self, selection: SelectionModel | None) -> None:
        self._area_selection = selection
        self._sync_area_selection_item()

    def _sync_area_selection_item(self) -> None:
        if self._area_selection is None or self._area_selection.path.isEmpty():
            if self._selection_item is not None:
                self._scene.removeItem(self._selection_item)
                self._selection_item = None
            return

        if self._selection_item is None:
            self._selection_item = SelectionGraphicsItem(self._area_selection.path)
            self._scene.addItem(self._selection_item)
        else:
            self._selection_item.setPath(self._area_selection.path)

    def _sync_crop_overlay(self) -> None:
        if self._document is None:
            return

        if self._crop_rect_item is None:
            pen = QPen(QColor("#b8c0c8"), 1.5, Qt.PenStyle.SolidLine)
            self._crop_rect_item = self._scene.addRect(self._crop_rect, pen)
            self._crop_rect_item.setZValue(2200)
            self._crop_rect_item.setVisible(False)

        self._crop_rect_item.setRect(self._crop_rect)
        self._sync_crop_grid_lines()
        for name, rect in self._crop_handle_rects().items():
            item = self._crop_handles.get(name)
            if item is None:
                item = self._scene.addRect(
                    rect,
                    QPen(QColor("#4a525b"), 1.0),
                    QColor("#b8c0c8"),
                )
                item.setZValue(2201)
                item.setVisible(False)
                self._crop_handles[name] = item
            else:
                item.setRect(rect)

    def _set_crop_overlay_visible(self, visible: bool) -> None:
        if self._crop_rect_item is not None:
            self._crop_rect_item.setVisible(visible)
        for item in self._crop_grid_lines:
            item.setVisible(visible)
        for item in self._crop_handles.values():
            item.setVisible(visible)

    def _sync_crop_grid_lines(self) -> None:
        while len(self._crop_grid_lines) < 4:
            pen = QPen(QColor("#7c858f"), 1.0, Qt.PenStyle.DashLine)
            line = self._scene.addLine(0, 0, 0, 0, pen)
            line.setZValue(2199)
            line.setVisible(False)
            self._crop_grid_lines.append(line)

        rect = self._crop_rect
        left = rect.left()
        right = rect.right()
        top = rect.top()
        bottom = rect.bottom()
        first_x = left + rect.width() / 3
        second_x = left + rect.width() * 2 / 3
        first_y = top + rect.height() / 3
        second_y = top + rect.height() * 2 / 3
        lines = (
            (first_x, top, first_x, bottom),
            (second_x, top, second_x, bottom),
            (left, first_y, right, first_y),
            (left, second_y, right, second_y),
        )
        visible = bool(self._crop_rect_item is not None and self._crop_rect_item.isVisible())
        for item, (x1, y1, x2, y2) in zip(self._crop_grid_lines, lines, strict=True):
            item.setLine(x1, y1, x2, y2)
            item.setVisible(visible)

    def _crop_handle_rects(self) -> dict[str, QRectF]:
        rect = self._crop_rect
        half_thickness = CROP_HANDLE_THICKNESS / 2
        horizontal = min(CROP_HANDLE_LENGTH, max(12.0, rect.width() / 4))
        vertical = min(CROP_HANDLE_LENGTH, max(12.0, rect.height() / 4))
        return {
            "nw": QRectF(rect.left() - half_thickness, rect.top() - half_thickness, horizontal, CROP_HANDLE_THICKNESS),
            "n": QRectF(rect.center().x() - horizontal / 2, rect.top() - half_thickness, horizontal, CROP_HANDLE_THICKNESS),
            "ne": QRectF(rect.right() - horizontal + half_thickness, rect.top() - half_thickness, horizontal, CROP_HANDLE_THICKNESS),
            "e": QRectF(rect.right() - half_thickness, rect.center().y() - vertical / 2, CROP_HANDLE_THICKNESS, vertical),
            "se": QRectF(rect.right() - horizontal + half_thickness, rect.bottom() - half_thickness, horizontal, CROP_HANDLE_THICKNESS),
            "s": QRectF(rect.center().x() - horizontal / 2, rect.bottom() - half_thickness, horizontal, CROP_HANDLE_THICKNESS),
            "sw": QRectF(rect.left() - half_thickness, rect.bottom() - half_thickness, horizontal, CROP_HANDLE_THICKNESS),
            "w": QRectF(rect.left() - half_thickness, rect.center().y() - vertical / 2, CROP_HANDLE_THICKNESS, vertical),
        }

    def _crop_handle_at(self, scene_pos: QPointF) -> str | None:
        for name, rect in self._crop_handle_rects().items():
            hit_rect = rect.adjusted(
                -CROP_HANDLE_HIT_PADDING,
                -CROP_HANDLE_HIT_PADDING,
                CROP_HANDLE_HIT_PADDING,
                CROP_HANDLE_HIT_PADDING,
            )
            if hit_rect.contains(scene_pos):
                return name
        return None

    def _normalized_min_rect(self, rect: QRectF, min_size: float) -> QRectF:
        normalized = rect.normalized()
        if normalized.width() < min_size:
            normalized.setWidth(min_size)
        if normalized.height() < min_size:
            normalized.setHeight(min_size)
        return normalized

    def _selection_contains(self, scene_pos: QPointF) -> bool:
        return bool(
            self._area_selection is not None
            and self._area_selection.path.contains(scene_pos)
        )

    def _open_selection_menu(self, event) -> None:
        menu = QMenu(self)
        clear_action = menu.addAction("Зняти виділення")
        action = menu.exec(self._event_global_pos(event))
        if action == clear_action:
            self.area_selection_changed.emit(None)

    def _set_selection_indicator(self, indicator: str, scene_pos: QPointF) -> None:
        if not indicator:
            self._hide_selection_indicator()
            return

        if self._selection_indicator_item is None:
            self._selection_indicator_item = QGraphicsTextItem(indicator)
            self._selection_indicator_item.setDefaultTextColor(QColor("#36c28f"))
            self._selection_indicator_item.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
            self._selection_indicator_item.setZValue(2500)
            self._scene.addItem(self._selection_indicator_item)
        self._selection_indicator_item.setPlainText(indicator)
        self._selection_indicator_item.setPos(scene_pos + QPointF(14, -34))
        self._selection_indicator_item.show()

    def _hide_selection_indicator(self) -> None:
        if self._selection_indicator_item is not None:
            self._selection_indicator_item.hide()

    def _update_idle_tool_overlays(self, modifiers, scene_pos: QPointF) -> None:
        if self._interaction is not None:
            return

        self._sync_brush_cursor(scene_pos)
        if self._active_tool_id in TEXT_TOOL_IDS:
            self._sync_stamp_markers()
            self._hide_selection_indicator()
            self._update_text_tool_cursor(scene_pos)
            return

        if self._active_tool_id == "clone_stamp":
            self._hide_selection_indicator()
            alt_pressed = bool(modifiers & Qt.KeyboardModifier.AltModifier)
            self._sync_stamp_markers(
                highlight_source=alt_pressed,
                preview_pos=scene_pos if alt_pressed else None,
            )
            return

        self._sync_stamp_markers()
        self._update_idle_selection_indicator(modifiers, scene_pos)

    def _close_brush_popover_if_click_outside(self, event) -> bool:
        if not self._brush_popover.isVisible():
            return False

        viewport_pos = self._event_pos(event)
        if self._brush_popover.geometry().contains(viewport_pos):
            return False

        self._brush_popover.hide()
        self._sync_brush_cursor(self.mapToScene(viewport_pos))
        return True

    def _sync_brush_cursor(self, scene_pos: QPointF | None) -> None:
        if (
            scene_pos is None
            or self._document is None
            or self._active_tool_id not in {"brush", "eraser"}
            or self._is_over_brush_popover(scene_pos)
            or not self._is_inside_canvas(scene_pos)
            or self._brush_settings.size <= 0
        ):
            self._hide_brush_cursor()
            return

        if self._brush_cursor_outer_item is None:
            self._brush_cursor_outer_item = self._scene.addEllipse(QRectF())
            self._brush_cursor_outer_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self._brush_cursor_outer_item.setZValue(2600)
        if self._brush_cursor_inner_item is None:
            self._brush_cursor_inner_item = self._scene.addEllipse(QRectF())
            self._brush_cursor_inner_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self._brush_cursor_inner_item.setZValue(2601)

        radius = max(BRUSH_CURSOR_MIN_RADIUS, self._brush_settings.size / 2)
        outer_rect = QRectF(
            scene_pos.x() - radius,
            scene_pos.y() - radius,
            radius * 2,
            radius * 2,
        )
        if self._active_tool_id == "eraser":
            outer_pen = QPen(QColor("#f2f6fa"), 1.6, Qt.PenStyle.SolidLine)
            outer_fill = QColor(10, 13, 17, 72)
            inner_pen = QPen(QColor("#9aa5b1"), 1.0, Qt.PenStyle.DashLine)
        else:
            outer_pen = QPen(QColor("#eef4f8"), 1.4, Qt.PenStyle.SolidLine)
            outer_fill = QColor(self._primary_color)
            outer_fill.setAlpha(54)
            inner_pen = QPen(QColor("#36c28f"), 1.0, Qt.PenStyle.DashLine)

        self._brush_cursor_outer_item.setPen(outer_pen)
        self._brush_cursor_outer_item.setBrush(outer_fill)
        self._brush_cursor_outer_item.setRect(outer_rect)
        self._brush_cursor_outer_item.show()

        hardness = max(0.0, min(1.0, self._brush_settings.hardness / 100))
        if 0.0 < hardness < 0.98:
            inner_radius = max(BRUSH_CURSOR_MIN_RADIUS, radius * hardness)
            self._brush_cursor_inner_item.setPen(inner_pen)
            self._brush_cursor_inner_item.setBrush(Qt.BrushStyle.NoBrush)
            self._brush_cursor_inner_item.setRect(
                QRectF(
                    scene_pos.x() - inner_radius,
                    scene_pos.y() - inner_radius,
                    inner_radius * 2,
                    inner_radius * 2,
                )
            )
            self._brush_cursor_inner_item.show()
        else:
            self._brush_cursor_inner_item.hide()

    def _hide_brush_cursor(self) -> None:
        if self._brush_cursor_outer_item is not None:
            self._brush_cursor_outer_item.hide()
        if self._brush_cursor_inner_item is not None:
            self._brush_cursor_inner_item.hide()

    def _is_over_brush_popover(self, scene_pos: QPointF) -> bool:
        if not self._brush_popover.isVisible():
            return False
        return self._brush_popover.geometry().contains(self.mapFromScene(scene_pos))

    def _update_idle_selection_indicator(self, modifiers, scene_pos: QPointF) -> None:
        if self._interaction is not None or not self._is_selection_tool(self._active_tool_id):
            return
        _operation, indicator = self._selection_operation(modifiers)
        self._set_selection_indicator(indicator, scene_pos)

    def _sync_stamp_markers(
        self,
        highlight_source: bool = False,
        preview_pos: QPointF | None = None,
    ) -> None:
        stamp_active = self._active_tool_id == "clone_stamp" and self._document is not None
        self._sync_stamp_source_marker(stamp_active, highlight_source)
        self._sync_stamp_preview_marker(preview_pos if stamp_active else None)

    def _sync_stamp_source_marker(self, visible: bool, highlighted: bool) -> None:
        if self._stamp_source is None or not visible:
            if self._stamp_source_item is not None:
                self._stamp_source_item.hide()
            return

        if self._stamp_source_item is None:
            self._stamp_source_item = self._scene.addEllipse(QRectF())
            self._stamp_source_item.setZValue(2300)

        color = QColor("#36c28f" if highlighted else "#eff3f7")
        fill = QColor(8, 24, 18, 165) if highlighted else QColor(9, 12, 15, 150)
        self._stamp_source_item.setBrush(fill)
        self._stamp_source_item.setPen(QPen(color, 3.0 if highlighted else 2.4))
        self._stamp_source_item.setRect(self._marker_rect(self._stamp_source))
        self._stamp_source_item.show()

    def _sync_stamp_preview_marker(self, scene_pos: QPointF | None) -> None:
        if scene_pos is None:
            if self._stamp_preview_item is not None:
                self._stamp_preview_item.hide()
            return

        if self._stamp_preview_item is None:
            self._stamp_preview_item = self._scene.addEllipse(QRectF())
            self._stamp_preview_item.setZValue(2301)

        self._stamp_preview_item.setBrush(QColor(9, 12, 15, 95))
        pen = QPen(QColor("#c3cad2"), 2.0, Qt.PenStyle.DashLine)
        self._stamp_preview_item.setPen(pen)
        self._stamp_preview_item.setRect(self._marker_rect(scene_pos))
        self._stamp_preview_item.show()

    def _marker_rect(self, center: QPointF) -> QRectF:
        return QRectF(
            center.x() - STAMP_MARKER_RADIUS,
            center.y() - STAMP_MARKER_RADIUS,
            STAMP_MARKER_RADIUS * 2,
            STAMP_MARKER_RADIUS * 2,
        )

    def _selection_operation(self, modifiers) -> tuple[str, str]:
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        if shift and alt:
            return "intersect", "x"
        if shift:
            return "add", "+"
        if alt:
            return "subtract", "-"
        return "replace", ""

    def _pick_color(self, scene_pos: QPointF) -> None:
        if self._document is None:
            return
        x = round(scene_pos.x())
        y = round(scene_pos.y())
        if 0 <= x < self._document.canvas_width and 0 <= y < self._document.canvas_height:
            self.color_pick_requested.emit(x, y)

    def _is_inside_canvas(self, scene_pos: QPointF) -> bool:
        return bool(
            self._document is not None
            and 0 <= scene_pos.x() < self._document.canvas_width
            and 0 <= scene_pos.y() < self._document.canvas_height
        )

    def _checkerboard_brush(self) -> QBrush:
        tile = QPixmap(24, 24)
        tile.fill(QColor("#f4f7f9"))
        painter = QPainter(tile)
        painter.fillRect(0, 0, 12, 12, QColor("#dbe2e8"))
        painter.fillRect(12, 12, 12, 12, QColor("#dbe2e8"))
        painter.end()
        return QBrush(tile)

    def _has_selected_visible_layer(self) -> bool:
        if self._document is None or self._selected_layer_id is None:
            return False
        layer = self._document.layer_by_id(self._selected_layer_id)
        return bool(layer is not None and layer.effective_visible)

    def _top_layer_at(self, scene_pos: QPointF) -> LayerGraphicsItem | None:
        if self._document is None:
            return None

        for layer in self._document.layers:
            item = self._layer_items.get(layer.id)
            if item is not None and item.contains_element(scene_pos):
                return item
        return None

    def _top_text_layer_at(self, scene_pos: QPointF) -> LayerGraphicsItem | None:
        if self._document is None:
            return None

        for layer in self._document.layers:
            if layer.kind != "text" or layer.text is None:
                continue
            item = self._layer_items.get(layer.id)
            if (
                item is not None
                and item.contains_element(scene_pos)
                and self._text_layer_text_contains(layer, scene_pos)
            ):
                return item
        return None

    def _text_layer_text_contains(self, layer, scene_pos: QPointF) -> bool:
        if layer.text is None:
            return False

        local_pos = self._scene_to_layer_local(layer.transform, scene_pos)
        width = max(1.0, abs(layer.transform.width))
        height = max(1.0, abs(layer.transform.height))
        text_rects = self._text_content_rects(
            layer.text.content.text,
            layer.text.style,
            layer.text.geometry,
            width,
        )
        clip = QRectF(0, 0, width, height)
        return any(rect.intersected(clip).adjusted(-4, -4, 4, 4).contains(local_pos) for rect in text_rects)

    def _scene_to_layer_local(self, transform: LayerTransform, scene_pos: QPointF) -> QPointF:
        dx = scene_pos.x() - transform.center_x
        dy = scene_pos.y() - transform.center_y
        angle = radians(-transform.rotation_degrees)
        local_center_x = dx * cos(angle) - dy * sin(angle)
        local_center_y = dx * sin(angle) + dy * cos(angle)
        x_sign = -1 if transform.width < 0 else 1
        y_sign = -1 if transform.height < 0 else 1
        return QPointF(
            local_center_x * x_sign + abs(transform.width) / 2,
            local_center_y * y_sign + abs(transform.height) / 2,
        )

    def _text_content_rects(
        self,
        text: str,
        style: TextStyle,
        geometry: TextGeometry,
        width: float,
    ) -> tuple[QRectF, ...]:
        document = QTextDocument()
        document.setUndoRedoEnabled(False)
        document.setDocumentMargin(0)
        document.setDefaultFont(self._font_from_text_style(style))
        option = document.defaultTextOption()
        option.setAlignment(self._qt_text_alignment(geometry.alignment))
        document.setDefaultTextOption(option)
        document.setTextWidth(max(1.0, width))
        document.setPlainText(self._display_text_for_direction(text, geometry.direction))

        rects: list[QRectF] = []
        layout = document.documentLayout()
        block = document.begin()
        while block.isValid():
            block_rect = layout.blockBoundingRect(block)
            text_layout = block.layout()
            for index in range(text_layout.lineCount()):
                line = text_layout.lineAt(index)
                top_left = block_rect.topLeft() + line.position()
                line_rect = QRectF(0, top_left.y(), max(1.0, width), line.height())
                rects.append(line_rect)
            block = block.next()
        return tuple(rects)

    def _font_from_text_style(self, style: TextStyle) -> QFont:
        return text_style_font(style)

    def _display_text_for_direction(self, text: str, direction: TextDirection) -> str:
        if direction != TextDirection.TOP_TO_BOTTOM:
            return text
        return "\n\n".join("\n".join(paragraph) for paragraph in text.splitlines() or [""])

    def _selected_item(self) -> LayerGraphicsItem | None:
        if self._selected_layer_id is None:
            return None
        return self._layer_items.get(self._selected_layer_id)

    def _resized_transform(
        self,
        start: LayerTransform,
        handle: str,
        scene_delta: QPointF,
        symmetric: bool,
    ) -> LayerTransform:
        local_delta = self._scene_delta_to_local(scene_delta, start.rotation_degrees)
        factor = 2.0 if symmetric else 1.0
        width = start.width
        height = start.height
        center_shift_x = 0.0
        center_shift_y = 0.0

        if "e" in handle:
            width = start.width + local_delta.x() * factor
            center_shift_x = 0.0 if symmetric else local_delta.x() / 2
        elif "w" in handle:
            width = start.width - local_delta.x() * factor
            center_shift_x = 0.0 if symmetric else local_delta.x() / 2

        if "s" in handle:
            height = start.height + local_delta.y() * factor
            center_shift_y = 0.0 if symmetric else local_delta.y() / 2
        elif "n" in handle:
            height = start.height - local_delta.y() * factor
            center_shift_y = 0.0 if symmetric else local_delta.y() / 2

        scene_shift = self._local_delta_to_scene(
            QPointF(center_shift_x, center_shift_y),
            start.rotation_degrees,
        )

        return LayerTransform(
            center_x=start.center_x + scene_shift.x(),
            center_y=start.center_y + scene_shift.y(),
            width=self._avoid_zero(width),
            height=self._avoid_zero(height),
            rotation_degrees=start.rotation_degrees,
        )

    def _rotated_transform(self, interaction: _Interaction, scene_pos: QPointF) -> LayerTransform:
        if interaction.start_transform is None:
            raise RuntimeError("Rotation interaction has no layer transform.")
        transform = interaction.start_transform.copy()
        current_angle = self._angle_to_point(interaction.start_transform, scene_pos)
        transform.rotation_degrees = (
            interaction.start_transform.rotation_degrees
            + current_angle
            - interaction.start_pointer_angle
        ) % 360
        return transform

    def _angle_to_point(self, transform: LayerTransform, scene_pos: QPointF) -> float:
        return degrees(atan2(scene_pos.y() - transform.center_y, scene_pos.x() - transform.center_x))

    def _scene_delta_to_local(self, delta: QPointF, rotation_degrees: float) -> QPointF:
        angle = radians(rotation_degrees)
        return QPointF(
            delta.x() * cos(angle) + delta.y() * sin(angle),
            -delta.x() * sin(angle) + delta.y() * cos(angle),
        )

    def _local_delta_to_scene(self, delta: QPointF, rotation_degrees: float) -> QPointF:
        angle = radians(rotation_degrees)
        return QPointF(
            delta.x() * cos(angle) - delta.y() * sin(angle),
            delta.x() * sin(angle) + delta.y() * cos(angle),
        )

    def _avoid_zero(self, value: float) -> float:
        if -0.01 < value < 0.01:
            return -0.01 if value < 0 else 0.01
        return value

    def _update_scene_rect(self) -> None:
        if self._document is None:
            return

        scene_rect = QRectF(0, 0, self._document.canvas_width, self._document.canvas_height)
        for layer in self._document.layers:
            scene_rect = scene_rect.united(layer.bounds)
        if not self._crop_rect.isNull():
            scene_rect = scene_rect.united(self._crop_rect)
        self._scene.setSceneRect(scene_rect.adjusted(-120, -120, 120, 120))

    def _is_selection_tool(self, tool_id: str) -> bool:
        return tool_id in SELECTION_TOOL_IDS

    def _event_pos(self, event):
        position = getattr(event, "position", None)
        if callable(position):
            return position().toPoint()
        return event.pos()

    def _event_global_pos(self, event):
        global_position = getattr(event, "globalPosition", None)
        if callable(global_position):
            return global_position().toPoint()
        return event.globalPos()
