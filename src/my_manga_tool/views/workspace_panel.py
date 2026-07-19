from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QListWidgetItem,
    QMenu,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ..models.document import DocumentModel
from ..models.layer_style import STYLE_LABELS
from ..models.text import TextAlignment, TextGeometry, TextLayoutPreferences, TextStyle
from .widgets.icon_factory import make_layer_action_icon, make_typography_icon
from .widgets.layer_list import LayerListWidget, LayerTrashButton
from .widgets.layer_row import LayerRow


class _CompactDoubleSpinBox(QDoubleSpinBox):
    def textFromValue(self, value: float) -> str:  # noqa: N802 - Qt override.
        return f"{value:.2f}".rstrip("0").rstrip(".")


class _ResponsiveFieldGrid(QWidget):
    def __init__(
        self,
        cells: list[QWidget],
        parent: QWidget,
        breakpoint: int = 250,
    ) -> None:
        super().__init__(parent)
        self._cells = cells
        self._breakpoint = breakpoint
        self._columns = 0
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setHorizontalSpacing(6)
        self._layout.setVerticalSpacing(5)
        self._reflow(2)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override.
        columns = 2 if event.size().width() >= self._breakpoint else 1
        self._reflow(columns)
        super().resizeEvent(event)

    def _reflow(self, columns: int) -> None:
        if columns == self._columns:
            return
        while self._layout.count():
            self._layout.takeAt(0)
        self._columns = columns
        for index, cell in enumerate(self._cells):
            self._layout.addWidget(cell, index // columns, index % columns)
        for column in range(columns):
            self._layout.setColumnStretch(column, 1)
        self.updateGeometry()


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
    text_character_settings_changed = Signal(object)
    text_paragraph_settings_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WorkspacePanel")
        self.setMinimumWidth(286)

        self._document: DocumentModel | None = None
        self._layer_items: dict[str, QListWidgetItem] = {}
        self._layer_rows: dict[str, LayerRow] = {}
        self._effects_button: QToolButton | None = None
        self._mask_button: QToolButton | None = None
        self._new_layer_button: QToolButton | None = None
        self._trash_button: LayerTrashButton | None = None
        self._rebuilding_layers = False
        self._syncing_text_controls = False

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

        self._character_tab = self._build_character_tab()
        self._paragraph_tab = self._build_paragraph_tab()
        self._character_tab_index = self._type_tabs.addTab(self._character_tab, "Символ")
        self._paragraph_tab_index = self._type_tabs.addTab(self._paragraph_tab, "Абзац")
        self._layers_tab_index = self._layers_tabs.addTab(self._build_layers_tab(), "Шари")

        self._top_tabs.hide()
        self._type_tabs.setMinimumHeight(350)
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
            if self._document.selected_layer_id == layer_id:
                self._sync_text_controls(layer)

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
        layer = self._document.layer_by_id(layer_id) if self._document is not None and layer_id else None
        self._sync_text_controls(layer)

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
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(4, 8, 4, 6)
        layout.setSpacing(6)

        self._leading_control = QComboBox(tab)
        self._leading_control.setObjectName("CharacterLeading")
        self._leading_control.setEditable(True)
        self._leading_control.addItems(["Auto", "12", "18", "24", "36", "48", "72"])

        self._kerning_control = QComboBox(tab)
        self._kerning_control.setObjectName("CharacterKerning")
        self._kerning_control.setEditable(True)
        for label, data in (
            ("Metrics", ("metrics", 0.0)),
            ("Optical V2", ("optical", 0.0)),
            ("0", ("numeric", 0.0)),
            ("25", ("numeric", 25.0)),
            ("50", ("numeric", 50.0)),
            ("100", ("numeric", 100.0)),
        ):
            self._kerning_control.addItem(label, data)

        self._tracking_control = self._spin_box(-1000, 1000, 0, tab)
        self._tracking_control.setObjectName("CharacterTracking")
        self._vertical_scale_control = self._spin_box(1, 400, 100, tab, "%")
        self._vertical_scale_control.setObjectName("CharacterVerticalScale")
        self._horizontal_scale_control = self._spin_box(1, 400, 100, tab, "%")
        self._horizontal_scale_control.setObjectName("CharacterHorizontalScale")
        self._baseline_control = self._spin_box(-500, 500, 0, tab, " px")
        self._baseline_control.setObjectName("CharacterBaseline")
        self._language_control = QComboBox(tab)
        self._language_control.setObjectName("CharacterLanguage")
        for label, language in (
            ("Українська", "uk"),
            ("English", "en"),
            ("日本語", "ja"),
            ("العربية", "ar"),
        ):
            self._language_control.addItem(label, language)

        cells = [
            self._typography_field("leading", "Інтерліньяж", self._leading_control, tab),
            self._typography_field("kerning", "Кернінг", self._kerning_control, tab),
            self._typography_field("tracking", "Трекінг", self._tracking_control, tab),
            self._typography_field(
                "vertical_scale", "Вертикальний масштаб", self._vertical_scale_control, tab
            ),
            self._typography_field(
                "horizontal_scale", "Горизонтальний масштаб", self._horizontal_scale_control, tab
            ),
            self._typography_field("baseline", "Зміщення бази", self._baseline_control, tab),
            self._typography_field("language", "Мова", self._language_control, tab),
        ]
        layout.addWidget(_ResponsiveFieldGrid(cells, tab))
        layout.addWidget(self._build_character_modifiers(tab))
        layout.addStretch(1)

        self._leading_control.currentTextChanged.connect(self._emit_character_settings)
        self._kerning_control.currentIndexChanged.connect(self._emit_character_settings)
        self._tracking_control.valueChanged.connect(self._emit_character_settings)
        self._vertical_scale_control.valueChanged.connect(self._emit_character_settings)
        self._horizontal_scale_control.valueChanged.connect(self._emit_character_settings)
        self._baseline_control.valueChanged.connect(self._emit_character_settings)
        self._language_control.currentIndexChanged.connect(self._emit_character_settings)
        return tab

    def _build_paragraph_tab(self) -> QWidget:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(4, 8, 4, 6)
        layout.setSpacing(6)

        layout.addWidget(self._build_paragraph_alignment_buttons(tab))
        self._indent_left_control = self._spin_box(-1000, 1000, 0, tab, " px")
        self._indent_left_control.setObjectName("ParagraphIndentLeft")
        self._indent_right_control = self._spin_box(-1000, 1000, 0, tab, " px")
        self._indent_right_control.setObjectName("ParagraphIndentRight")
        self._first_line_control = self._spin_box(-1000, 1000, 0, tab, " px")
        self._first_line_control.setObjectName("ParagraphFirstLine")
        self._space_before_control = self._spin_box(0, 1000, 0, tab, " px")
        self._space_before_control.setObjectName("ParagraphSpaceBefore")
        self._space_after_control = self._spin_box(0, 1000, 0, tab, " px")
        self._space_after_control.setObjectName("ParagraphSpaceAfter")

        cells = [
            self._typography_field(
                "indent_left", "Відступ ліворуч", self._indent_left_control, tab
            ),
            self._typography_field(
                "indent_right", "Відступ праворуч", self._indent_right_control, tab
            ),
            self._typography_field(
                "first_line", "Відступ першого рядка", self._first_line_control, tab
            ),
            self._typography_field(
                "space_before", "Інтервал перед абзацом", self._space_before_control, tab
            ),
            self._typography_field(
                "space_after", "Інтервал після абзацу", self._space_after_control, tab
            ),
        ]
        layout.addWidget(_ResponsiveFieldGrid(cells, tab))

        self._hyphenation_button = QToolButton(tab)
        self._hyphenation_button.setObjectName("ParagraphOptionButton")
        self._hyphenation_button.setIcon(make_typography_icon("hyphenation"))
        self._hyphenation_button.setIconSize(QSize(22, 22))
        self._hyphenation_button.setFixedSize(32, 30)
        self._hyphenation_button.setCheckable(True)
        self._hyphenation_button.setToolTip("Дозволити переноси")
        self._hyphenation_button.toggled.connect(self._emit_paragraph_settings)
        layout.addWidget(self._hyphenation_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)

        for control in (
            self._indent_left_control,
            self._indent_right_control,
            self._first_line_control,
            self._space_before_control,
            self._space_after_control,
        ):
            control.valueChanged.connect(self._emit_paragraph_settings)
        return tab

    def _build_character_modifiers(self, parent: QWidget) -> QWidget:
        container = QWidget(parent)
        container.setObjectName("CharacterModifierGrid")
        layout = QGridLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(4)
        layout.setVerticalSpacing(4)
        self._character_modifier_buttons: dict[str, QToolButton] = {}
        specs = (
            ("bold", "Напівжирний"),
            ("italic", "Курсив"),
            ("all_caps", "Усі великі"),
            ("small_caps", "Капітель"),
            ("superscript", "Надрядковий"),
            ("subscript", "Підрядковий"),
            ("underline", "Підкреслення"),
            ("strikeout", "Закреслення"),
        )
        for index, (modifier, tooltip) in enumerate(specs):
            button = QToolButton(container)
            button.setObjectName("CharacterModifierButton")
            button.setCheckable(True)
            button.setIcon(make_typography_icon(modifier))
            button.setIconSize(QSize(22, 22))
            button.setFixedSize(32, 30)
            button.setToolTip(tooltip)
            button.toggled.connect(
                lambda checked=False, key=modifier: self._on_character_modifier_toggled(
                    key, checked
                )
            )
            self._character_modifier_buttons[modifier] = button
            layout.addWidget(button, index // 4, index % 4)
        layout.setColumnStretch(4, 1)
        return container

    def _build_paragraph_alignment_buttons(self, parent: QWidget) -> QWidget:
        container = QWidget(parent)
        container.setObjectName("ParagraphAlignmentGrid")
        layout = QGridLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self._paragraph_alignment_group = QButtonGroup(container)
        self._paragraph_alignment_group.setExclusive(True)
        self._paragraph_alignment_buttons: dict[str, QToolButton] = {}
        specs = (
            ("left", "align_left", "Ліворуч"),
            ("center", "align_center", "По центру"),
            ("right", "align_right", "Праворуч"),
            ("justify_left", "justify_left", "По ширині, останній ліворуч"),
            ("justify_center", "justify_center", "По ширині, останній по центру"),
            ("justify_right", "justify_right", "По ширині, останній праворуч"),
            ("justify_all", "justify", "Повна виключка"),
        )
        for index, (mode, icon_id, tooltip) in enumerate(specs):
            button = QToolButton(container)
            button.setObjectName("ParagraphAlignmentButton")
            button.setCheckable(True)
            button.setIcon(make_typography_icon(icon_id))
            button.setIconSize(QSize(22, 22))
            button.setFixedSize(32, 30)
            button.setToolTip(tooltip)
            button.clicked.connect(self._emit_paragraph_settings)
            self._paragraph_alignment_group.addButton(button)
            self._paragraph_alignment_buttons[mode] = button
            layout.addWidget(button, index // 4, index % 4)
        self._paragraph_alignment_buttons["left"].setChecked(True)
        layout.setColumnStretch(4, 1)
        return container

    def _typography_field(
        self,
        icon_id: str,
        tooltip: str,
        control: QWidget,
        parent: QWidget,
    ) -> QWidget:
        cell = QWidget(parent)
        cell.setObjectName("TypographyField")
        layout = QHBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        icon = QToolButton(cell)
        icon.setObjectName("TypographyFieldIcon")
        icon.setAutoRaise(True)
        icon.setIcon(make_typography_icon(icon_id))
        icon.setIconSize(QSize(22, 22))
        icon.setFixedSize(28, 30)
        icon.setToolTip(tooltip)
        icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        control.setMinimumWidth(76)
        control.setMaximumWidth(108)
        control.setFixedHeight(30)
        control.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        control.setToolTip(tooltip)
        layout.addWidget(icon)
        layout.addWidget(control)
        layout.addStretch(1)
        cell.setMinimumWidth(122)
        return cell

    def _spin_box(
        self,
        minimum: int,
        maximum: int,
        value: int,
        parent: QWidget,
        suffix: str = "",
    ) -> QDoubleSpinBox:
        spin = _CompactDoubleSpinBox(parent)
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(suffix)
        spin.setDecimals(2)
        spin.setSingleStep(1.0)
        return spin

    def _on_character_modifier_toggled(self, modifier: str, checked: bool) -> None:
        if checked and modifier in {"all_caps", "small_caps"}:
            other = "small_caps" if modifier == "all_caps" else "all_caps"
            self._character_modifier_buttons[other].setChecked(False)
        if checked and modifier in {"superscript", "subscript"}:
            other = "subscript" if modifier == "superscript" else "superscript"
            self._character_modifier_buttons[other].setChecked(False)
        self._emit_character_settings()

    def _emit_character_settings(self, *_args) -> None:
        if self._syncing_text_controls:
            return
        leading_text = self._leading_control.currentText().strip()
        if leading_text.casefold() == "auto" or not leading_text:
            leading: float | None = None
        else:
            try:
                leading = max(1.0, float(leading_text.replace(",", ".")))
            except ValueError:
                return
        kerning_data = self._kerning_control.currentData()
        kerning_index = self._kerning_control.currentIndex()
        is_custom_kerning = (
            kerning_index < 0
            or self._kerning_control.currentText()
            != self._kerning_control.itemText(kerning_index)
        )
        if is_custom_kerning or not isinstance(kerning_data, (tuple, list)) or len(kerning_data) != 2:
            kerning_text = self._kerning_control.currentText().strip()
            try:
                kerning_data = ("numeric", float(kerning_text.replace(",", ".")))
            except ValueError:
                return
        capitalization = (
            "all_caps"
            if self._character_modifier_buttons["all_caps"].isChecked()
            else "small_caps"
            if self._character_modifier_buttons["small_caps"].isChecked()
            else "normal"
        )
        script = (
            "superscript"
            if self._character_modifier_buttons["superscript"].isChecked()
            else "subscript"
            if self._character_modifier_buttons["subscript"].isChecked()
            else "normal"
        )
        self.text_character_settings_changed.emit(
            {
                "leading": leading,
                "kerning_mode": str(kerning_data[0]),
                "kerning_value": float(kerning_data[1]),
                "tracking": self._tracking_control.value(),
                "vertical_scale": self._vertical_scale_control.value(),
                "horizontal_scale": self._horizontal_scale_control.value(),
                "baseline_shift": self._baseline_control.value(),
                "language": str(self._language_control.currentData() or "uk"),
                "bold": self._character_modifier_buttons["bold"].isChecked(),
                "italic": self._character_modifier_buttons["italic"].isChecked(),
                "underline": self._character_modifier_buttons["underline"].isChecked(),
                "strikeout": self._character_modifier_buttons["strikeout"].isChecked(),
                "capitalization": capitalization,
                "script": script,
            }
        )

    def _emit_paragraph_settings(self, *_args) -> None:
        if self._syncing_text_controls:
            return
        mode = next(
            (
                name
                for name, button in self._paragraph_alignment_buttons.items()
                if button.isChecked()
            ),
            "left",
        )
        alignment = {
            "left": TextAlignment.LEFT,
            "center": TextAlignment.CENTER,
            "right": TextAlignment.RIGHT,
        }.get(mode, TextAlignment.JUSTIFY)
        self.text_paragraph_settings_changed.emit(
            {
                "alignment": alignment,
                "paragraph_mode": mode,
                "indent_left": self._indent_left_control.value(),
                "indent_right": self._indent_right_control.value(),
                "first_line_indent": self._first_line_control.value(),
                "space_before": self._space_before_control.value(),
                "space_after": self._space_after_control.value(),
                "hyphenation": self._hyphenation_button.isChecked(),
            }
        )

    def _sync_text_controls(self, layer) -> None:
        text = layer.text if layer is not None else None
        enabled = text is not None
        self._character_tab.setEnabled(enabled)
        self._paragraph_tab.setEnabled(enabled)
        if text is None:
            return

        style: TextStyle = text.style
        geometry: TextGeometry = text.geometry
        text_layout: TextLayoutPreferences = text.layout
        self._syncing_text_controls = True
        try:
            self._leading_control.setCurrentText(
                "Auto" if style.leading is None else self._format_number(style.leading)
            )
            kerning_index = 0
            for index in range(self._kerning_control.count()):
                data = self._kerning_control.itemData(index)
                if not isinstance(data, (tuple, list)) or len(data) != 2:
                    continue
                if (
                    str(data[0]) == text_layout.kerning_mode
                    and abs(float(data[1]) - text_layout.kerning_value) < 0.01
                ):
                    kerning_index = index
                    break
            self._kerning_control.setCurrentIndex(kerning_index)
            if kerning_index == 0 and (
                text_layout.kerning_mode != "metrics"
                or abs(text_layout.kerning_value) >= 0.01
            ):
                self._kerning_control.setCurrentText(
                    self._format_number(text_layout.kerning_value)
                )
            self._tracking_control.setValue(style.tracking)
            self._vertical_scale_control.setValue(style.vertical_scale)
            self._horizontal_scale_control.setValue(style.horizontal_scale)
            self._baseline_control.setValue(style.baseline_shift)
            language_index = self._language_control.findData(text_layout.language)
            if language_index < 0:
                self._language_control.addItem(text_layout.language, text_layout.language)
                language_index = self._language_control.count() - 1
            self._language_control.setCurrentIndex(max(0, language_index))

            modifier_states = {
                "bold": style.bold,
                "italic": style.italic,
                "all_caps": style.capitalization == "all_caps",
                "small_caps": style.capitalization == "small_caps",
                "superscript": style.script == "superscript",
                "subscript": style.script == "subscript",
                "underline": style.underline,
                "strikeout": style.strikeout,
            }
            for modifier, button in self._character_modifier_buttons.items():
                button.setChecked(modifier_states[modifier])

            mode = geometry.paragraph_mode
            if mode not in self._paragraph_alignment_buttons:
                mode = geometry.alignment.value
            if mode not in self._paragraph_alignment_buttons:
                mode = "justify_left" if geometry.alignment == TextAlignment.JUSTIFY else "left"
            self._paragraph_alignment_buttons[mode].setChecked(True)
            self._indent_left_control.setValue(geometry.indent_left)
            self._indent_right_control.setValue(geometry.indent_right)
            self._first_line_control.setValue(geometry.first_line_indent)
            self._space_before_control.setValue(geometry.space_before)
            self._space_after_control.setValue(geometry.space_after)
            self._hyphenation_button.setChecked(text_layout.hyphenation)
        finally:
            self._syncing_text_controls = False

    def _format_number(self, value: float) -> str:
        return str(int(value)) if float(value).is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")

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
