from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ..models.document import DocumentModel
from ..models.layer_style import STYLE_LABELS
from .widgets.icon_factory import make_layer_action_icon
from .widgets.layer_list import LayerListWidget, LayerTrashButton
from .widgets.layer_row import LayerRow


class WorkspacePanel(QFrame):
    layer_selected = Signal(object)
    layer_visibility_toggled = Signal(str)
    layer_styles_visibility_toggled = Signal(str)
    layer_style_visibility_toggled = Signal(str, str)
    layer_properties_requested = Signal(str)
    layer_style_properties_requested = Signal(str, str)
    layer_style_kind_properties_requested = Signal(str, str)
    layer_delete_requested = Signal(str)
    layer_delete_dropped = Signal(str)
    layer_reorder_requested = Signal(str, int)
    new_layer_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkspacePanel")
        self.setMinimumWidth(270)

        self._document: DocumentModel | None = None
        self._layer_items: dict[str, QListWidgetItem] = {}
        self._layer_rows: dict[str, LayerRow] = {}
        self._effects_button: QToolButton | None = None
        self._mask_button: QToolButton | None = None
        self._new_layer_button: QToolButton | None = None
        self._trash_button: LayerTrashButton | None = None
        self._rebuilding_layers = False

        self._layers = LayerListWidget(self)
        self._layers.setObjectName("LayerList")
        self._layers.currentItemChanged.connect(self._on_current_item_changed)
        self._layers.layer_reorder_requested.connect(self.layer_reorder_requested)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        self._top_tabs = self._make_tab_block()
        self._type_tabs = self._make_tab_block()
        self._layers_tabs = self._make_tab_block()
        self._block_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self._block_splitter.setObjectName("WorkspaceBlockSplitter")
        self._block_splitter.setChildrenCollapsible(False)

        self._character_tab_index = self._type_tabs.addTab(self._build_character_tab(), "Символ")
        self._paragraph_tab_index = self._type_tabs.addTab(self._build_paragraph_tab(), "Абзац")
        self._layers_tab_index = self._layers_tabs.addTab(self._build_layers_tab(), "Шари")

        self._top_tabs.hide()
        self._type_tabs.setMinimumHeight(130)
        self._type_tabs.setMaximumHeight(420)
        self._layers_tabs.setMinimumHeight(170)
        self._layers_tabs.setMaximumHeight(1200)
        self._block_splitter.addWidget(self._type_tabs)
        self._block_splitter.addWidget(self._layers_tabs)
        self._block_splitter.setSizes([260, 520])
        layout.addWidget(self._block_splitter, 1)
        self.set_type_panels_visible(True)

    def set_document(self, document: DocumentModel | None) -> None:
        self._document = document
        self._rebuild_layers()
        self.set_selected_layer(document.selected_layer_id if document is not None else None)
        self._sync_layer_action_states()

    def refresh_layer(self, layer_id: str) -> None:
        if self._document is None:
            return

        layer = self._document.layer_by_id(layer_id)
        row = self._layer_rows.get(layer_id)
        if row is not None and not isValid(row):
            row = None
            self._layer_rows.pop(layer_id, None)
            self._layer_items.pop(layer_id, None)

        if layer is not None and row is None:
            self._rebuild_layers()
            self.set_selected_layer(self._document.selected_layer_id)
            return
        if layer is not None and row is not None:
            if row.has_structural_change(layer):
                self._rebuild_layers()
                self.set_selected_layer(self._document.selected_layer_id)
                return
            try:
                row.refresh(layer)
            except RuntimeError:
                self._rebuild_layers()
                self.set_selected_layer(self._document.selected_layer_id)
                return
            item = self._layer_items.get(layer_id)
            if item is not None:
                item.setSizeHint(row.sizeHint())
            self._sync_layer_action_states()

    def remove_layer(self, layer_id: str) -> None:
        item = self._layer_items.pop(layer_id, None)
        row_widget = self._layer_rows.pop(layer_id, None)
        if item is not None:
            row = self._layers.row(item)
            if row_widget is not None and isValid(row_widget):
                self._layers.removeItemWidget(item)
                row_widget.deleteLater()
            self._layers.takeItem(row)
        if self._document is not None and not self._document.layers:
            self._rebuild_layers()
        self._sync_layer_action_states()

    def set_selected_layer(self, layer_id: str | None) -> None:
        self._layers.blockSignals(True)
        item = self._layer_items.get(layer_id) if layer_id is not None else None
        self._layers.setCurrentItem(item)
        self._layers.blockSignals(False)
        self._sync_layer_action_states()

    def set_zoom(self, zoom: float) -> None:
        del zoom

    def set_type_panels_visible(self, visible: bool) -> None:
        if not hasattr(self, "_type_tabs"):
            return
        self._type_tabs.setVisible(visible and self._type_tabs.count() > 0)

    def _make_tab_block(self) -> QTabWidget:
        tabs = QTabWidget(self)
        tabs.setObjectName("WorkspaceTabs")
        return tabs

    def _rebuild_layers(self) -> None:
        self._rebuilding_layers = True
        self._layers.blockSignals(True)
        self._layers.clear()
        self._layer_items.clear()
        self._layer_rows.clear()

        if self._document is None or not self._document.layers:
            self._layers.addItem(QListWidgetItem("Немає шарів"))
            self._layers.blockSignals(False)
            self._rebuilding_layers = False
            self._sync_layer_action_states()
            return

        for layer in self._document.layers:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, layer.id)
            row = LayerRow(layer, self._layers)
            item.setSizeHint(row.sizeHint())
            row.visibility_toggled.connect(self.layer_visibility_toggled)
            row.styles_visibility_toggled.connect(self.layer_styles_visibility_toggled)
            row.style_visibility_toggled.connect(self.layer_style_visibility_toggled)
            row.properties_requested.connect(self.layer_properties_requested)
            row.style_properties_requested.connect(self.layer_style_properties_requested)
            self._layers.addItem(item)
            self._layers.setItemWidget(item, row)
            self._layer_items[layer.id] = item
            self._layer_rows[layer.id] = row

        self._layers.blockSignals(False)
        self._rebuilding_layers = False
        self._sync_layer_action_states()

    def _build_layers_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._layers, 1)
        layout.addWidget(self._build_layer_action_bar(tab))
        self._layers.addItem(QListWidgetItem("Немає шарів"))
        return tab

    def _build_layer_action_bar(self, parent: QWidget) -> QWidget:
        bar = QFrame(parent)
        bar.setObjectName("LayerActionBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.setSpacing(4)

        effects = self._layer_action_button("effects", "Властивості шару")
        mask = self._layer_action_button("mask", "Шар-маска")
        new_layer = self._layer_action_button("new_layer", "Новий шар")
        trash = LayerTrashButton(bar)
        trash.setObjectName("LayerActionButton")
        trash.setIcon(make_layer_action_icon("trash"))
        trash.setIconSize(QSize(18, 18))
        trash.setFixedSize(28, 28)
        trash.setToolTip("Видалити шар")
        effects.installEventFilter(self)
        effects.clicked.connect(self._request_layer_properties)
        new_layer.clicked.connect(self.new_layer_requested)
        trash.clicked.connect(self._request_selected_layer_delete)
        trash.layer_dropped.connect(self.layer_delete_dropped)

        self._effects_button = effects
        self._mask_button = mask
        self._new_layer_button = new_layer
        self._trash_button = trash

        layout.addWidget(effects)
        layout.addWidget(mask)
        layout.addWidget(new_layer)
        layout.addStretch(1)
        layout.addWidget(trash)
        self._sync_layer_action_states()
        return bar

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802 - Qt override.
        if watched is self._effects_button and event.type() == QEvent.Type.ContextMenu:
            self._show_fx_style_menu(event.globalPos())
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _layer_action_button(self, action_id: str, tooltip: str) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("LayerActionButton")
        button.setIcon(make_layer_action_icon(action_id))
        button.setIconSize(QSize(18, 18))
        button.setFixedSize(28, 28)
        button.setToolTip(tooltip)
        button.setAutoRaise(True)
        return button

    def _request_selected_layer_delete(self) -> None:
        layer_id = self._selected_layer_id()
        if layer_id is not None:
            self.layer_delete_requested.emit(layer_id)

    def _request_layer_properties(self) -> None:
        layer_id = self._selected_layer_id()
        if layer_id is not None:
            self.layer_properties_requested.emit(layer_id)

    def _show_fx_style_menu(self, global_pos) -> None:
        layer_id = self._selected_layer_id()
        if layer_id is None or self._document is None:
            return

        layer = self._document.layer_by_id(layer_id)
        if layer is None:
            return

        menu = QMenu(self)
        for kind, label in STYLE_LABELS.items():
            action = menu.addAction(label)
            styles = layer.styles.by_kind(kind)
            action.setCheckable(True)
            action.setChecked(any(style.enabled for style in styles))
            action.triggered.connect(
                lambda _checked=False, kind_value=kind.value: self.layer_style_kind_properties_requested.emit(
                    layer_id,
                    kind_value,
                )
            )
        menu.exec(global_pos)

    def _sync_layer_action_states(self) -> None:
        selected_layer_id = self._selected_layer_id()
        has_document = self._document is not None
        has_selected_layer = selected_layer_id is not None

        if self._effects_button is not None:
            self._effects_button.setEnabled(has_selected_layer)
        if self._mask_button is not None:
            self._mask_button.setEnabled(has_selected_layer)
        if self._new_layer_button is not None:
            self._new_layer_button.setEnabled(has_document)
        if self._trash_button is not None:
            self._trash_button.set_click_enabled(has_selected_layer)

    def _selected_layer_id(self) -> str | None:
        item = self._layers.currentItem()
        if item is None:
            return None
        layer_id = item.data(Qt.ItemDataRole.UserRole)
        return str(layer_id) if layer_id else None

    def _build_character_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QFormLayout(tab)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setHorizontalSpacing(10)
        layout.setVerticalSpacing(9)

        leading = QComboBox(tab)
        leading.addItems(["Auto", "12", "18", "24", "36", "48", "72"])
        kerning = QComboBox(tab)
        kerning.addItems(["Metrics", "Optical", "0", "25", "50", "100"])
        tracking = self._spin_box(-1000, 1000, 0, tab)
        vertical_scale = self._spin_box(1, 400, 100, tab, "%")
        horizontal_scale = self._spin_box(1, 400, 100, tab, "%")
        baseline = self._spin_box(-500, 500, 0, tab, " px")
        language = QComboBox(tab)
        language.addItems(["Українська", "English", "日本語", "العربية"])

        layout.addRow("Інтерліньяж", leading)
        layout.addRow("Кернінг", kerning)
        layout.addRow("Трекінг", tracking)
        layout.addRow("Вертикальний масштаб", vertical_scale)
        layout.addRow("Горизонтальний масштаб", horizontal_scale)
        layout.addRow("Зміщення бази", baseline)
        layout.addRow("Мова", language)
        layout.addRow("Модифікатори", self._build_character_modifiers(tab))
        return tab

    def _build_paragraph_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QFormLayout(tab)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setHorizontalSpacing(10)
        layout.setVerticalSpacing(9)

        alignment = QComboBox(tab)
        alignment.addItems(
            [
                "Ліворуч",
                "Центр",
                "Праворуч",
                "По ширині, останній ліворуч",
                "По ширині, останній центр",
                "По ширині, останній праворуч",
                "Повна виключка",
            ]
        )
        indent_left = self._spin_box(-1000, 1000, 0, tab, " px")
        indent_right = self._spin_box(-1000, 1000, 0, tab, " px")
        first_line = self._spin_box(-1000, 1000, 0, tab, " px")
        before = self._spin_box(0, 1000, 0, tab, " px")
        after = self._spin_box(0, 1000, 0, tab, " px")
        hyphenate = QCheckBox("Дозволити переноси", tab)

        layout.addRow("Виключка", alignment)
        layout.addRow("Відступ ліворуч", indent_left)
        layout.addRow("Відступ праворуч", indent_right)
        layout.addRow("Перший рядок", first_line)
        layout.addRow("Перед абзацом", before)
        layout.addRow("Після абзацу", after)
        layout.addRow("Переноси", hyphenate)
        return tab

    def _build_character_modifiers(self, parent: QWidget) -> QWidget:
        container = QWidget(parent)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for label in ("B", "I", "AA", "SC", "x²", "x₂", "U", "S"):
            button = QPushButton(label, container)
            button.setObjectName("CharacterModifierButton")
            button.setCheckable(True)
            button.setFixedWidth(30)
            layout.addWidget(button)
        return container

    def _spin_box(
        self,
        minimum: int,
        maximum: int,
        value: int,
        parent: QWidget,
        suffix: str = "",
    ) -> QSpinBox:
        spin = QSpinBox(parent)
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(suffix)
        return spin

    def _on_current_item_changed(
        self,
        current: QListWidgetItem | None,
        previous: QListWidgetItem | None,
    ) -> None:
        del previous
        if self._rebuilding_layers:
            return
        if current is None:
            self.layer_selected.emit(None)
            self._sync_layer_action_states()
            return

        layer_id = current.data(Qt.ItemDataRole.UserRole)
        self.layer_selected.emit(layer_id)
        self._sync_layer_action_states()
