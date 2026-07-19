from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFormLayout,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..config.settings import (
    APP_NAME,
    WINDOW_DEFAULT_HEIGHT,
    WINDOW_DEFAULT_WIDTH,
    WINDOW_MIN_HEIGHT,
    WINDOW_MIN_WIDTH,
)
from ..controllers.application_controller import ApplicationController
from ..models.document import DocumentModel
from ..models.layer import LayerModel
from ..models.layer_style import LayerStyleKind
from ..models.tool import ToolDefinition
from .canvas_view import CanvasView
from .crop_selection_dialog import CropSelectionDialog
from .layer_properties_dialog import LayerPropertiesDialog
from .save_as_dialog import SaveAsDialog
from .status_bar import EditorStatusBar
from .text_options_bar import TextOptionsBar
from .tool_panel import ToolPanel
from .window_title_bar import WindowTitleBar
from .workspace_panel import WorkspacePanel


class MainWindow(QMainWindow):
    def __init__(self, controller: ApplicationController) -> None:
        super().__init__()
        self._controller = controller

        self.setObjectName("MainWindow")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowTitle(APP_NAME)
        self.resize(WINDOW_DEFAULT_WIDTH, WINDOW_DEFAULT_HEIGHT)
        self.setMinimumSize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)
        self._crop_selection_prompt_result: bool | None = None
        self._delete_layer_prompt_result: bool | None = None
        self._text_editing = False
        self._layer_properties_dialog: LayerPropertiesDialog | None = None
        self._restore_layer_properties_after_minimize = False

        self._tool_panel = ToolPanel(controller.tools, self)
        self._text_options = TextOptionsBar(self)
        self._canvas = CanvasView(self)
        self._workspace = WorkspacePanel(self)
        self._status = EditorStatusBar(self)
        self._title_bar = WindowTitleBar(APP_NAME, self, self)
        self._splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self._splitter.setObjectName("MainSplitter")
        self._splitter.setChildrenCollapsible(False)

        self._create_actions()
        self._build_menu()
        self._build_layout()
        self._connect_controller()

        self._on_tool_changed(controller.active_tool)
        self._status.set_message("Готово")

    def _create_actions(self) -> None:
        self._open_action = QAction("Відкрити...", self)
        self._open_action.setShortcut(QKeySequence.StandardKey.Open)
        self._open_action.triggered.connect(self._open_file_dialog)

        self._save_action = QAction("Зберегти", self)
        self._save_action.setShortcut(QKeySequence.StandardKey.Save)
        self._save_action.triggered.connect(self._controller.save_document)

        self._save_as_action = QAction("Зберегти як...", self)
        self._save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self._save_as_action.triggered.connect(self._open_save_as_dialog)

        self._close_action = QAction("Закрити документ", self)
        self._close_action.setShortcut(QKeySequence("Ctrl+W"))
        self._close_action.triggered.connect(self._controller.close_document)

        self._exit_action = QAction("Вийти", self)
        self._exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        self._exit_action.triggered.connect(self.close)

        self._zoom_in_action = QAction("Збільшити", self)
        self._zoom_in_action.setShortcut(QKeySequence.StandardKey.ZoomIn)
        self._zoom_in_action.triggered.connect(self._canvas.zoom_in)

        self._zoom_out_action = QAction("Зменшити", self)
        self._zoom_out_action.setShortcut(QKeySequence.StandardKey.ZoomOut)
        self._zoom_out_action.triggered.connect(self._canvas.zoom_out)

        self._fit_action = QAction("Вмістити в екран", self)
        self._fit_action.setShortcut(QKeySequence("Ctrl+0"))
        self._fit_action.triggered.connect(self._canvas.fit_to_view)

        self._actual_size_action = QAction("100%", self)
        self._actual_size_action.setShortcut(QKeySequence("Ctrl+1"))
        self._actual_size_action.triggered.connect(self._canvas.actual_size)

        self._about_action = QAction("Про MyMangaTool", self)
        self._about_action.triggered.connect(self._show_about)

        self._clear_area_selection_action = QAction("Зняти виділення", self)
        self._clear_area_selection_action.setShortcut(QKeySequence("Ctrl+D"))
        self._clear_area_selection_action.triggered.connect(lambda: self._controller.set_area_selection(None))

    def _build_menu(self) -> None:
        menu_bar = self._title_bar.menu_bar
        menu_bar.setObjectName("TopMenu")

        file_menu = menu_bar.addMenu("Файл")
        file_menu.addAction(self._open_action)
        file_menu.addSeparator()
        file_menu.addAction(self._save_action)
        file_menu.addAction(self._save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self._close_action)
        file_menu.addSeparator()
        file_menu.addAction(self._exit_action)

        edit_menu = menu_bar.addMenu("Редагувати")
        edit_menu.addAction("Скасувати").setEnabled(False)
        edit_menu.addAction("Повторити").setEnabled(False)

        select_menu = menu_bar.addMenu("Виділити")
        select_menu.addAction("Виділити все").setEnabled(False)
        select_menu.addAction(self._clear_area_selection_action)

        filter_menu = menu_bar.addMenu("Фільтр")
        filter_menu.addAction("Немає активних фільтрів").setEnabled(False)

        window_menu = menu_bar.addMenu("Вікно")
        window_menu.addAction(self._fit_action)
        window_menu.addAction(self._actual_size_action)
        window_menu.addAction(self._zoom_in_action)
        window_menu.addAction(self._zoom_out_action)

        help_menu = menu_bar.addMenu("Допомога")
        help_menu.addAction(self._about_action)

    def _build_layout(self) -> None:
        shell = QWidget(self)
        shell.setObjectName("EditorShell")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        body = QWidget(shell)
        body.setObjectName("EditorBody")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        center = QWidget(body)
        center.setObjectName("EditorContent")
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(0)

        center_layout.addWidget(self._text_options)
        center_layout.addWidget(self._canvas, 1)
        center_layout.addWidget(self._status)

        self._splitter.addWidget(center)
        self._splitter.addWidget(self._workspace)
        self._splitter.setStretchFactor(0, 1)
        self._splitter.setStretchFactor(1, 0)
        self._splitter.setSizes([920, 320])
        self._splitter.splitterMoved.connect(self._update_workspace_limit)

        body_layout.addWidget(self._tool_panel)
        body_layout.addWidget(self._splitter, 1)

        shell_layout.addWidget(self._title_bar)
        shell_layout.addWidget(body, 1)
        self.setCentralWidget(shell)
        self._update_workspace_limit()

    def _connect_controller(self) -> None:
        self._tool_panel.tool_requested.connect(self._on_tool_requested)
        self._tool_panel.primary_color_requested.connect(lambda: self._open_color_dialog("primary"))
        self._tool_panel.secondary_color_requested.connect(lambda: self._open_color_dialog("secondary"))
        self._tool_panel.swap_colors_requested.connect(self._controller.swap_colors)
        self._canvas.zoom_changed.connect(self._on_zoom_changed)
        self._canvas.layer_selected.connect(self._controller.select_layer)
        self._canvas.layer_delete_requested.connect(self._confirm_delete_layer)
        self._canvas.layer_transform_changed.connect(self._controller.update_layer_transform)
        self._canvas.area_selection_changed.connect(self._controller.set_area_selection)
        self._canvas.color_pick_requested.connect(self._controller.pick_primary_color)
        self._canvas.canvas_crop_requested.connect(self._controller.resize_canvas)
        self._canvas.crop_selection_requested.connect(self._controller.crop_visible_layers_by_selection)
        self._canvas.patch_requested.connect(self._controller.apply_patch)
        self._canvas.stamp_requested.connect(self._controller.clone_stamp_at)
        self._workspace.layer_selected.connect(self._controller.select_layer)
        self._workspace.layer_visibility_toggled.connect(self._toggle_layer_visibility)
        self._workspace.layer_styles_visibility_toggled.connect(self._toggle_layer_styles_visibility)
        self._workspace.layer_style_visibility_toggled.connect(self._toggle_layer_style_visibility)
        self._workspace.layer_properties_requested.connect(self._open_layer_properties_dialog)
        self._workspace.layer_style_properties_requested.connect(self._open_layer_properties_dialog)
        self._workspace.layer_style_kind_properties_requested.connect(
            self._open_layer_style_kind_properties_dialog
        )
        self._workspace.layer_delete_requested.connect(self._confirm_delete_layer)
        self._workspace.layer_delete_dropped.connect(self._controller.delete_layer)
        self._workspace.layer_reorder_requested.connect(self._controller.reorder_layer)
        self._workspace.new_layer_requested.connect(self._controller.create_empty_layer)
        self._workspace.text_character_settings_changed.connect(
            self._canvas.set_text_character_settings
        )
        self._workspace.text_paragraph_settings_changed.connect(
            self._canvas.set_text_paragraph_settings
        )

        self._controller.document_loaded.connect(self._on_document_loaded)
        self._controller.document_closed.connect(self._on_document_closed)
        self._controller.layer_changed.connect(self._on_layer_changed)
        self._controller.layer_deleted.connect(self._on_layer_deleted)
        self._controller.layer_order_changed.connect(self._on_layer_order_changed)
        self._controller.selection_changed.connect(self._on_selection_changed)
        self._controller.area_selection_changed.connect(self._on_area_selection_changed)
        self._controller.colors_changed.connect(self._on_colors_changed)
        self._controller.brush_changed.connect(self._on_brush_changed)
        self._controller.tool_changed.connect(self._on_tool_changed)
        self._controller.status_changed.connect(self._status.set_message)
        self._controller.error.connect(self._show_error)
        self._tool_panel.set_colors(self._controller.primary_color, self._controller.secondary_color)
        self._canvas.set_primary_color(self._controller.primary_color)
        self._canvas.set_brush_state(
            self._controller.brush_settings,
            self._controller.recent_brushes,
            self._controller.brush_presets,
        )
        self._canvas.brush_stroke_requested.connect(self._controller.paint_brush_stroke)
        self._canvas.eraser_stroke_requested.connect(self._controller.erase_brush_stroke)
        self._canvas.text_layer_create_requested.connect(self._create_text_layer_from_canvas)
        self._canvas.text_layer_update_requested.connect(self._controller.update_text_layer)
        self._canvas.text_layer_style_requested.connect(self._controller.update_text_layer_style)
        self._canvas.text_layer_cancel_requested.connect(self._controller.delete_layer)
        self._canvas.text_editing_changed.connect(self._on_text_editing_changed)
        self._canvas.text_content_changed.connect(self._text_options.set_font_sample_text)
        self._canvas.brush_size_changed.connect(self._controller.set_brush_size)
        self._canvas.brush_hardness_changed.connect(self._controller.set_brush_hardness)
        self._canvas.brush_preset_selected.connect(self._controller.select_brush_preset)
        self._text_options.orientation_toggled.connect(self._canvas.toggle_text_orientation)
        self._text_options.font_family_changed.connect(self._canvas.set_text_font_family)
        self._text_options.font_style_changed.connect(self._canvas.set_text_font_style)
        self._text_options.font_size_changed.connect(self._canvas.set_text_font_size)
        self._text_options.anti_alias_changed.connect(self._canvas.set_text_anti_alias)
        self._text_options.alignment_changed.connect(self._canvas.set_text_alignment)
        self._text_options.color_requested.connect(self._open_text_color_dialog)
        self._text_options.warp_requested.connect(self._open_warp_dialog)
        self._text_options.commit_requested.connect(self._canvas.commit_text_edit)
        self._text_options.cancel_requested.connect(self._canvas.cancel_text_edit)

    def _open_file_dialog(self) -> None:
        file_path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "Відкрити зображення",
            "",
            self._controller.file_dialog_filter,
        )
        if file_path:
            self._controller.open_document(file_path)

    def _on_tool_requested(self, tool_id: str) -> None:
        if tool_id == "crop" and self._controller.document is not None:
            selection = self._controller.document.selection
            if selection is not None and self._handle_existing_selection_crop(selection):
                return
            if selection is None:
                self._controller.select_layer(None)
        self._controller.select_tool(tool_id)

    def _handle_existing_selection_crop(self, selection) -> bool:
        if self._crop_selection_prompt_result is True:
            self._controller.crop_visible_layers_by_selection(selection, True)
            return True
        if self._crop_selection_prompt_result is False:
            return False

        dialog = CropSelectionDialog(self)
        accepted = bool(dialog.exec())
        if dialog.dont_show_again:
            self._crop_selection_prompt_result = accepted
        if accepted:
            self._controller.crop_visible_layers_by_selection(selection, True)
            return True
        return False

    def _open_save_as_dialog(self) -> None:
        document = self._controller.document
        if document is None:
            self._show_error("Немає відкритого документа для збереження.")
            return

        dialog = SaveAsDialog(document, self)
        if dialog.exec():
            self._controller.save_document_as(dialog.options())

    def _on_document_loaded(self, document: DocumentModel) -> None:
        self._canvas.set_document(document)
        self._workspace.set_document(document)
        self._status.set_document(document)
        self.setWindowTitle(f"{document.title} - {APP_NAME}")
        self._update_workspace_limit()

    def _on_document_closed(self) -> None:
        self._canvas.set_document(None)
        self._workspace.set_document(None)
        self._status.set_document(None)
        self.setWindowTitle(APP_NAME)

    def _on_layer_changed(self, layer: LayerModel) -> None:
        self._canvas.sync_layer(layer.id)
        self._workspace.refresh_layer(layer.id)
        if self._layer_properties_dialog is not None and self._layer_properties_dialog.layer_id == layer.id:
            self._layer_properties_dialog.sync_layer(layer)

    def _on_layer_deleted(self, layer_id: str) -> None:
        self._canvas.remove_layer(layer_id)
        self._workspace.remove_layer(layer_id)
        if self._layer_properties_dialog is not None and self._layer_properties_dialog.layer_id == layer_id:
            self._layer_properties_dialog.set_layer(None)

    def _on_layer_order_changed(self) -> None:
        document = self._controller.document
        if document is None:
            return
        self._workspace.set_document(document)
        self._canvas.sync_layer_order()

    def _create_text_layer_from_canvas(
        self,
        text: str,
        box: object,
        style: object,
        layout: object,
        geometry: object,
        rotation_degrees: float,
    ) -> None:
        layer_id = self._controller.create_text_layer(
            text,
            box,
            style,
            layout,
            geometry,
            rotation_degrees,
        )
        self._canvas.bind_created_text_layer(layer_id)

    def _on_selection_changed(self, layer_id: str | None) -> None:
        self._canvas.set_selected_layer(layer_id)
        self._workspace.set_selected_layer(layer_id)
        document = self._controller.document
        layer = document.layer_by_id(layer_id) if document is not None and layer_id is not None else None
        if self._layer_properties_dialog is not None and self._layer_properties_dialog.isVisible():
            self._layer_properties_dialog.set_layer(layer)
        if layer is not None and layer.text is not None:
            self._text_options.set_text_state(
                layer.text.style,
                layer.text.geometry.alignment,
                layer.text.geometry.direction,
            )
            self._text_options.set_font_sample_text(layer.text.content.text)
            self._canvas.set_text_state(layer.text.style, layer.text.geometry, layer.text.layout)

    def _on_area_selection_changed(self, selection) -> None:
        self._canvas.set_area_selection(selection)

    def _on_tool_changed(self, tool: ToolDefinition) -> None:
        self._tool_panel.set_active_tool(tool.id)
        self._text_options.set_active_tool(tool.id)
        self._canvas.set_active_tool(tool.id)
        self._status.set_tool(tool)

    def _on_zoom_changed(self, zoom: float) -> None:
        self._workspace.set_zoom(zoom)
        self._status.set_zoom(zoom)

    def _on_colors_changed(self, primary: object, secondary: object) -> None:
        self._tool_panel.set_colors(primary, secondary)
        self._canvas.set_primary_color(primary)

    def _on_brush_changed(self, settings: object, recent: object, presets: object) -> None:
        self._canvas.set_brush_state(settings, recent, presets)

    def _open_layer_properties_dialog(self, layer_id: str, style_id: str | None = None) -> None:
        self._controller.ensure_default_layer_styles(layer_id)
        document = self._controller.document
        layer = document.layer_by_id(layer_id) if document is not None else None
        if layer is None:
            return

        if self._layer_properties_dialog is None:
            self._layer_properties_dialog = LayerPropertiesDialog(self)
            self._layer_properties_dialog.style_add_requested.connect(self._controller.add_layer_style)
            self._layer_properties_dialog.style_enabled_changed.connect(
                self._controller.set_layer_style_enabled
            )
            self._layer_properties_dialog.style_settings_changed.connect(
                self._controller.update_layer_style_settings
            )
            self._layer_properties_dialog.style_delete_dropped.connect(self._controller.delete_layer_style)
            self._layer_properties_dialog.style_reorder_requested.connect(
                self._controller.reorder_layer_style
            )

        self._layer_properties_dialog.set_layer(layer, style_id, force_properties=style_id is None)
        if not self._layer_properties_dialog.isVisible():
            center = self.geometry().center() - self._layer_properties_dialog.rect().center()
            self._layer_properties_dialog.move(center)
        self._layer_properties_dialog.show()
        self._layer_properties_dialog.raise_()
        self._layer_properties_dialog.activateWindow()

    def _open_layer_style_kind_properties_dialog(self, layer_id: str, kind_value: str) -> None:
        try:
            kind = LayerStyleKind(kind_value)
        except ValueError:
            return

        self._controller.ensure_default_layer_styles(layer_id)
        document = self._controller.document
        layer = document.layer_by_id(layer_id) if document is not None else None
        if layer is None:
            return

        styles = layer.styles.by_kind(kind)
        if not styles:
            return

        style = styles[0]
        if not style.enabled:
            self._controller.set_layer_style_enabled(layer_id, style.id, True)
            document = self._controller.document
            layer = document.layer_by_id(layer_id) if document is not None else None
            style = layer.styles.by_kind(kind)[0] if layer is not None and layer.styles.by_kind(kind) else style
        self._open_layer_properties_dialog(layer_id, style.id)

    def _toggle_layer_styles_visibility(self, layer_id: str) -> None:
        document = self._controller.document
        layer = document.layer_by_id(layer_id) if document is not None else None
        if layer is not None:
            self._controller.set_layer_styles_visible(layer_id, not layer.styles.visible)

    def _toggle_layer_visibility(self, layer_id: str) -> None:
        # The text editor is a temporary overlay while its source item is
        # hidden.  Commit it first so an eye-toggle cannot leave that overlay
        # visible over a layer which is already hidden in the model.
        self._canvas.commit_text_edit_for_layer(layer_id)
        self._controller.toggle_layer_visibility(layer_id)

    def _toggle_layer_style_visibility(self, layer_id: str, style_id: str) -> None:
        document = self._controller.document
        layer = document.layer_by_id(layer_id) if document is not None else None
        style = layer.styles.by_id(style_id) if layer is not None else None
        if style is not None:
            self._controller.set_layer_style_visible(layer_id, style_id, not style.visible)

    def _on_text_editing_changed(self, editing: bool) -> None:
        self._text_editing = editing
        self._tool_panel.set_shortcuts_enabled(not editing)

    def _confirm_delete_layer(self, layer_id: str) -> None:
        if self._delete_layer_prompt_result is True:
            self._controller.delete_layer(layer_id)
            return
        if self._delete_layer_prompt_result is False:
            return

        document = self._controller.document
        layer = document.layer_by_id(layer_id) if document is not None else None
        layer_name = layer.name if layer is not None else "шар"
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Видалити шар")
        dialog.setText(f"Видалити шар «{layer_name}»?")
        dialog.setIcon(QMessageBox.Icon.Question)
        yes_button = dialog.addButton("Так", QMessageBox.ButtonRole.YesRole)
        no_button = dialog.addButton("Ні", QMessageBox.ButtonRole.NoRole)
        dialog.setDefaultButton(no_button)
        dont_show = QCheckBox("Більше не показувати", dialog)
        dialog.setCheckBox(dont_show)

        dialog.exec()
        accepted = dialog.clickedButton() == yes_button
        if dont_show.isChecked():
            self._delete_layer_prompt_result = accepted
        if accepted:
            self._controller.delete_layer(layer_id)

    def _open_text_color_dialog(self) -> None:
        document = self._controller.document
        layer_id = document.selected_layer_id if document is not None else None
        layer = document.layer_by_id(layer_id) if document is not None and layer_id else None
        color_overlays = (
            [
                style
                for style in layer.styles.styles
                if (
                    layer.styles.visible
                    and style.kind == LayerStyleKind.COLOR_OVERLAY
                    and style.enabled
                    and style.visible
                )
            ]
            if layer is not None and layer.text is not None
            else []
        )
        initial = self._text_options.color()
        if color_overlays:
            candidate = QColor(str(color_overlays[-1].settings.get("color", "")))
            if candidate.isValid():
                initial = candidate

        color = QColorDialog.getColor(initial, self, "Обрати колір тексту")
        if not color.isValid():
            return
        self._text_options.set_color(color)
        self._canvas.set_text_color(color)
        # A visible Color Overlay replaces the character fill. Keep it in
        # sync so the text color button always changes the visible text.
        if layer_id is not None:
            for style in color_overlays:
                settings = dict(style.settings)
                settings["color"] = color.name()
                self._controller.update_layer_style_settings(layer_id, style.id, settings)

    def _open_warp_dialog(self) -> None:
        dialog = QDialog(self)
        dialog.setObjectName("WarpTextDialog")
        dialog.setWindowTitle("Деформація тексту")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        style = QComboBox(dialog)
        style.addItems(["Arc", "Flag", "Wave", "Fish", "Rise"])
        bend = QSlider(Qt.Orientation.Horizontal, dialog)
        bend.setRange(-100, 100)
        bend.setValue(0)
        horizontal = QSlider(Qt.Orientation.Horizontal, dialog)
        horizontal.setRange(-100, 100)
        vertical = QSlider(Qt.Orientation.Horizontal, dialog)
        vertical.setRange(-100, 100)
        form.addRow("Стиль", style)
        form.addRow("Bend", bend)
        form.addRow("Horizontal Distortion", horizontal)
        form.addRow("Vertical Distortion", vertical)
        hint = QLabel("Параметри збережені для майбутнього warp engine; геометрія ще не деформується.", dialog)
        hint.setObjectName("DisabledHint")
        hint.setWordWrap(True)
        buttons = QHBoxLayout()
        close = QPushButton("Закрити", dialog)
        close.clicked.connect(dialog.accept)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addLayout(buttons)
        dialog.exec()

    def _show_error(self, message: str) -> None:
        QMessageBox.critical(self, "Помилка", message)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "Про MyMangaTool",
            "MyMangaTool\nЛегкий редактор для роботи з мангою на PySide6.",
        )

    def _open_color_dialog(self, target: str) -> None:
        initial = (
            self._controller.primary_color
            if target == "primary"
            else self._controller.secondary_color
        )
        color = QColorDialog.getColor(initial, self, "Обрати колір")
        if not color.isValid():
            return
        if target == "primary":
            self._controller.set_primary_color(color)
        else:
            self._controller.set_secondary_color(color)

    def _update_workspace_limit(self) -> None:
        if not hasattr(self, "_splitter"):
            return

        splitter_width = max(1, self._splitter.width())
        max_width = max(self._workspace.minimumWidth(), int(splitter_width * 0.4))
        self._workspace.setMaximumWidth(max_width)

        sizes = self._splitter.sizes()
        if len(sizes) == 2 and sizes[1] > max_width:
            self._splitter.setSizes([max(120, splitter_width - max_width), max_width])

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().resizeEvent(event)
        self._update_workspace_limit()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().hideEvent(event)
        if self.isMinimized():
            self._sync_layer_properties_window_state()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().showEvent(event)
        if not self.isMinimized():
            self._sync_layer_properties_window_state()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().changeEvent(event)
        if hasattr(self, "_title_bar"):
            self._title_bar.sync_window_state()
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_layer_properties_window_state()

    def _sync_layer_properties_window_state(self) -> None:
        dialog = self._layer_properties_dialog
        if dialog is None:
            return

        if self.isMinimized():
            self._restore_layer_properties_after_minimize = dialog.isVisible()
            if dialog.isVisible():
                dialog.hide()
            return

        if self._restore_layer_properties_after_minimize:
            self._restore_layer_properties_after_minimize = False
            dialog.show()
            dialog.raise_()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.key() == Qt.Key.Key_Delete and not self._text_editing:
            document = self._controller.document
            layer_id = document.selected_layer_id if document is not None else None
            if layer_id is not None:
                self._confirm_delete_layer(layer_id)
                event.accept()
                return

        if event.key() == Qt.Key.Key_Escape:
            if self._text_editing:
                self._canvas.cancel_text_edit()
                event.accept()
                return
            self._controller.select_tool("hand")
            event.accept()
            return
        super().keyPressEvent(event)
