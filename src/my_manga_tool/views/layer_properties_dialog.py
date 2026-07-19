from __future__ import annotations

from math import expm1, log1p

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSlider,
    QStackedWidget,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..models.layer import LayerModel
from ..models.gradient import GradientValue, gradient_from_settings
from ..models.layer_style import LayerStyle, LayerStyleKind, MAX_STYLES_PER_KIND, STYLE_LABELS
from ..services.gradient_renderer import GradientRenderer
from .glow_style_page import GlowStylePage
from .gradient_picker_dialog import GradientPickerDialog
from .widgets.color_picker_dialog import GradientColorPickerDialog
from .widgets.gradient_picker_controls import GradientPreviewButton
from .widgets.icon_factory import make_layer_action_icon


STYLE_KINDS: tuple[LayerStyleKind, ...] = (
    LayerStyleKind.STROKE,
    LayerStyleKind.COLOR_OVERLAY,
    LayerStyleKind.GRADIENT_OVERLAY,
    LayerStyleKind.INNER_GLOW,
    LayerStyleKind.OUTER_GLOW,
    LayerStyleKind.DROP_SHADOW,
)
STYLE_MIME_TYPE = "application/x-mymangatool-layer-style-id"
SIZE_SLIDER_MAX = 1000
MAX_STROKE_SIZE = 500
STYLE_UPDATE_THROTTLE_MS = 24
STYLE_DRAG_UPDATE_THROTTLE_MS = 120


class JumpSlider(QSlider):
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.sliderPressed.emit()
            self.setSliderDown(True)
            self._set_value_from_position(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._set_value_from_position(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._set_value_from_position(event.position())
            self.setSliderDown(False)
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _set_value_from_position(self, position) -> None:
        if self.orientation() == Qt.Orientation.Horizontal:
            span = max(1, self.width())
            pixel_pos = round(position.x())
        else:
            span = max(1, self.height())
            pixel_pos = span - round(position.y())
        value = QStyle.sliderValueFromPosition(
            self.minimum(),
            self.maximum(),
            pixel_pos,
            span,
            self.invertedAppearance(),
        )
        self.setValue(value)


class StyleTabsBody(QWidget):
    style_reorder_requested = Signal(str, str, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerPropertiesTabsBody")
        self.setAcceptDrops(True)
        self._style_rows: list[StyleTabRow] = []
        self._drop_index: int | None = None

    def set_style_rows(self, rows: list["StyleTabRow"]) -> None:
        self._style_rows = rows
        self._clear_drop_indicator()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._accept_style_drag(event, event.position().toPoint()):
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._accept_style_drag(event, event.position().toPoint()):
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._drop_style_drag(event, event.position().toPoint()):
            return
        super().dropEvent(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._clear_drop_indicator()
        super().dragLeaveEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().paintEvent(event)
        if self._drop_index is None or not self._style_rows:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        y = self._drop_indicator_y(self._drop_index)
        painter.setPen(QPen(QColor("#36c28f"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(8, y, self.width() - 8, y)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#36c28f"))
        painter.drawEllipse(3, y - 3, 6, 6)
        painter.end()

    def _drop_index_at(self, position: QPoint) -> int:
        for index, row in enumerate(self._style_rows):
            if position.y() <= row.geometry().center().y():
                return index
        return len(self._style_rows)

    def _drop_indicator_y(self, index: int) -> int:
        if index <= 0:
            return self._style_rows[0].geometry().top()
        if index >= len(self._style_rows):
            return self._style_rows[-1].geometry().bottom() + 1
        return self._style_rows[index].geometry().top()

    def _set_drop_indicator(self, index: int) -> None:
        if self._drop_index == index:
            return
        self._drop_index = index
        self.update()

    def _clear_drop_indicator(self) -> None:
        if self._drop_index is None:
            return
        self._drop_index = None
        self.update()

    def _accept_style_drag(self, event, position: QPoint) -> bool:
        if not event.mimeData().hasFormat(STYLE_MIME_TYPE):
            return False
        self._set_drop_indicator(self._drop_index_at(position))
        event.acceptProposedAction()
        return True

    def _drop_style_drag(self, event, position: QPoint) -> bool:
        if not event.mimeData().hasFormat(STYLE_MIME_TYPE):
            return False
        payload = bytes(event.mimeData().data(STYLE_MIME_TYPE)).decode("utf-8")
        layer_id, style_id = payload.split(":", 1)
        self.style_reorder_requested.emit(layer_id, style_id, self._drop_index_at(position))
        self._clear_drop_indicator()
        event.acceptProposedAction()
        return True


class LayerPropertiesDialog(QDialog):
    style_add_requested = Signal(str, str)
    style_enabled_changed = Signal(str, str, bool)
    style_settings_changed = Signal(str, str, object)
    style_delete_dropped = Signal(str, str)
    style_reorder_requested = Signal(str, str, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerPropertiesDialog")
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
        )
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMinimumSize(560, 390)
        self.resize(760, 520)

        self._layer: LayerModel | None = None
        self._drag_origin: QPoint | None = None
        self._selected_style_id: str | None = None
        self._pending_select_kind: LayerStyleKind | None = None
        self._style_rows: dict[str, StyleTabRow] = {}
        self._page_indexes: dict[str, int] = {}

        self._title = QLabel("Властивості шару", self)
        self._title.setObjectName("LayerPropertiesTitle")
        close = QToolButton(self)
        close.setObjectName("LayerPropertiesCloseButton")
        close.setText("x")
        close.setFixedSize(28, 26)
        close.clicked.connect(self.close)

        self._title_bar = QFrame(self)
        self._title_bar.setObjectName("LayerPropertiesTitleBar")
        self._title_bar.installEventFilter(self)
        title_layout = QHBoxLayout(self._title_bar)
        title_layout.setContentsMargins(12, 5, 8, 5)
        title_layout.addWidget(self._title, 1)
        title_layout.addWidget(close)

        self._tabs_body = StyleTabsBody(self)
        self._tabs_body.style_reorder_requested.connect(
            lambda layer_id, style_id, target_index: self.style_reorder_requested.emit(
                layer_id,
                style_id,
                target_index,
            )
        )
        self._tabs_layout = QVBoxLayout(self._tabs_body)
        self._tabs_layout.setContentsMargins(0, 0, 0, 0)
        self._tabs_layout.setSpacing(4)

        self._tabs_scroll = QScrollArea(self)
        self._tabs_scroll.setObjectName("LayerPropertiesTabs")
        self._tabs_scroll.setWidgetResizable(True)
        self._tabs_scroll.setFixedWidth(226)
        self._tabs_scroll.setWidget(self._tabs_body)

        self._stack = QStackedWidget(self)
        self._stack.setObjectName("LayerPropertiesStack")

        self._fx_button = QToolButton(self)
        self._fx_button.setObjectName("LayerPropertiesBottomButton")
        self._fx_button.setIcon(make_layer_action_icon("effects"))
        self._fx_button.setToolTip("Додати стиль шару")
        self._fx_button.setFixedSize(30, 30)
        self._fx_button.clicked.connect(self._show_fx_popover)

        self._trash = StyleTrashButton(self)
        self._trash.setObjectName("LayerPropertiesBottomButton")
        self._trash.setIcon(make_layer_action_icon("trash"))
        self._trash.setToolTip("Перетягни сюди вкладку стилю, щоб видалити")
        self._trash.setFixedSize(30, 30)
        self._trash.style_dropped.connect(self.style_delete_dropped)

        self._fx_popover = LayerStylePopover(self)
        self._fx_popover.style_add_requested.connect(self._request_style_add)

        content = QWidget(self)
        content.setObjectName("LayerPropertiesContent")
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(10, 10, 10, 8)
        content_layout.setSpacing(10)
        content_layout.addWidget(self._tabs_scroll)
        content_layout.addWidget(self._stack, 1)

        footer = QFrame(self)
        footer.setObjectName("LayerPropertiesFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(10, 5, 8, 6)
        footer_layout.setSpacing(6)
        footer_layout.addWidget(self._fx_button)
        footer_layout.addWidget(self._trash)
        footer_layout.addStretch(1)
        footer_layout.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._title_bar)
        root.addWidget(content, 1)
        root.addWidget(footer)

    @property
    def layer_id(self) -> str | None:
        return self._layer.id if self._layer is not None else None

    def set_layer(
        self,
        layer: LayerModel | None,
        focus_style_id: str | None = None,
        force_properties: bool = False,
    ) -> None:
        previous_style_id = None if force_properties else focus_style_id or self._selected_style_id
        self._layer = layer
        if layer is None:
            self._title.setText("Властивості шару")
            self.hide()
            return

        self._title.setText(f"Властивості шару: {layer.name}")
        self._rebuild_tabs_and_pages(layer)
        self._fx_popover.set_layer(layer)

        target_style_id = self._style_id_after_refresh(layer, previous_style_id)
        self._select_style(target_style_id)

    def sync_layer(self, layer: LayerModel) -> None:
        if self._layer is None or self._layer.id != layer.id:
            self.set_layer(layer)
            return

        current_ids = tuple(self._style_rows.keys())
        next_ids = tuple(style.id for style in layer.styles.styles)
        self._layer = layer
        self._fx_popover.set_layer(layer)
        if current_ids != next_ids:
            self.set_layer(layer)
            return

        for style in layer.styles.styles:
            row = self._style_rows.get(style.id)
            if row is not None:
                row.sync_style(style)
            page_index = self._page_indexes.get(style.id)
            page = self._stack.widget(page_index) if page_index is not None else None
            if isinstance(page, StrokeStylePage | ColorOverlayStylePage | GradientOverlayStylePage | GlowStylePage):
                page.sync_style(style)

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802 - Qt override.
        if watched is self._title_bar:
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return True
            if event.type() == QEvent.Type.MouseMove and self._drag_origin is not None:
                self.move(event.globalPosition().toPoint() - self._drag_origin)
                event.accept()
                return True
            if event.type() == QEvent.Type.MouseButtonRelease:
                self._drag_origin = None
        return super().eventFilter(watched, event)

    def _rebuild_tabs_and_pages(self, layer: LayerModel) -> None:
        self._style_rows.clear()
        self._page_indexes.clear()
        self._clear_layout(self._tabs_layout)
        self._clear_stack()

        properties = PropertiesTabRow(self._tabs_body)
        properties.clicked.connect(lambda: self._select_style(None))
        self._tabs_layout.addWidget(properties)
        self._stack.addWidget(self._build_properties_page())
        self._page_indexes["properties"] = 0

        style_rows: list[StyleTabRow] = []
        style_counts: dict[LayerStyleKind, int] = {}
        for style in layer.styles.styles:
            style_counts[style.kind] = style_counts.get(style.kind, 0) + 1
            index = style_counts[style.kind]
            row = StyleTabRow(layer.id, style, index, self._tabs_body)
            row.clicked.connect(self._select_style)
            row.enabled_changed.connect(self.style_enabled_changed)
            self._tabs_layout.addWidget(row)
            self._style_rows[style.id] = row
            style_rows.append(row)

            page = self._build_style_page(layer, style, index)
            self._stack.addWidget(page)
            self._page_indexes[style.id] = self._stack.count() - 1

        self._tabs_body.set_style_rows(style_rows)

        self._tabs_layout.addStretch(1)

    def _build_properties_page(self) -> QWidget:
        page = QFrame(self)
        page.setObjectName("LayerPropertiesPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        title = QLabel("Базові властивості", page)
        title.setObjectName("LayerPropertiesSectionTitle")
        opacity = QDoubleSpinBox(page)
        opacity.setRange(0.0, 100.0)
        opacity.setValue(100.0)
        opacity.setSuffix("%")
        opacity.setEnabled(False)

        hint = QLabel(
            "Тут будуть параметри шару, які не є стилями: назва, режим накладання, прозорість і блокування.",
            page,
        )
        hint.setObjectName("LayerPropertiesHint")
        hint.setWordWrap(True)

        layout.addWidget(title)
        layout.addWidget(QLabel("Непрозорість", page))
        layout.addWidget(opacity)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _build_style_page(self, layer: LayerModel, style: LayerStyle, index: int) -> QWidget:
        if style.kind == LayerStyleKind.STROKE:
            page = StrokeStylePage(style, index, self)
            page.settings_changed.connect(
                lambda settings, style_id=style.id: self.style_settings_changed.emit(
                    layer.id,
                    style_id,
                    settings,
                )
            )
            return page
        if style.kind == LayerStyleKind.COLOR_OVERLAY:
            page = ColorOverlayStylePage(style, index, self)
            page.settings_changed.connect(
                lambda settings, style_id=style.id: self.style_settings_changed.emit(
                    layer.id,
                    style_id,
                    settings,
                )
            )
            return page
        if style.kind == LayerStyleKind.GRADIENT_OVERLAY:
            page = GradientOverlayStylePage(style, index, self)
            page.settings_changed.connect(
                lambda settings, style_id=style.id: self.style_settings_changed.emit(
                    layer.id,
                    style_id,
                    settings,
                )
            )
            return page
        if style.kind in {LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW}:
            page = GlowStylePage(style, index, self)
            page.settings_changed.connect(
                lambda settings, style_id=style.id: self.style_settings_changed.emit(
                    layer.id,
                    style_id,
                    settings,
                )
            )
            return page

        page = QFrame(self)
        page.setObjectName("LayerPropertiesPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        title = QLabel(f"{style.label} {index}", page)
        title.setObjectName("LayerPropertiesSectionTitle")
        hint = QLabel("Вкладка вже зберігається в шарі. Налаштування цього стилю реалізуємо окремим кроком.", page)
        hint.setObjectName("LayerPropertiesHint")
        hint.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _style_id_after_refresh(self, layer: LayerModel, previous_style_id: str | None) -> str | None:
        if self._pending_select_kind is not None:
            styles = layer.styles.by_kind(self._pending_select_kind)
            self._pending_select_kind = None
            return styles[-1].id if styles else None
        if previous_style_id is not None and layer.styles.by_id(previous_style_id) is not None:
            return previous_style_id
        return None

    def _select_style(self, style_id: str | None) -> None:
        self._selected_style_id = style_id
        for row_style_id, row in self._style_rows.items():
            row.set_selected(row_style_id == style_id)

        if style_id is None:
            self._stack.setCurrentIndex(self._page_indexes["properties"])
            return

        page_index = self._page_indexes.get(style_id)
        if page_index is not None:
            self._stack.setCurrentIndex(page_index)

    def _show_fx_popover(self) -> None:
        if self._layer is None:
            return
        self._fx_popover.show_for(self._layer, self._fx_button, self.window())

    def _request_style_add(self, kind_value: str) -> None:
        if self._layer is None:
            return
        try:
            self._pending_select_kind = LayerStyleKind(kind_value)
        except ValueError:
            self._pending_select_kind = None
        self.style_add_requested.emit(self._layer.id, kind_value)

    def _clear_stack(self) -> None:
        while self._stack.count():
            widget = self._stack.widget(0)
            self._stack.removeWidget(widget)
            widget.deleteLater()

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()


class PropertiesTabRow(QFrame):
    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerPropertiesTabRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.addWidget(QLabel("Властивості", self), 1)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class StyleTabRow(QFrame):
    clicked = Signal(str)
    enabled_changed = Signal(str, str, bool)

    def __init__(self, layer_id: str, style: LayerStyle, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerStyleTabRow")
        self.setAcceptDrops(True)
        self._layer_id = layer_id
        self._style = style
        self._press_pos: QPoint | None = None

        self._checkbox = QToolButton(self)
        self._checkbox.setObjectName("LayerStyleCheckButton")
        self._checkbox.setText("✓")
        self._checkbox.setCheckable(True)
        self._checkbox.setChecked(style.enabled)
        self._checkbox.setFixedSize(22, 22)
        self._checkbox.clicked.connect(
            lambda checked: self.enabled_changed.emit(self._layer_id, self._style.id, checked)
        )

        name = QLabel(style.label, self)
        name.setObjectName("LayerStyleTabName")
        number = QLabel(str(index), self)
        number.setObjectName("LayerStyleTabNumber")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(7)
        layout.addWidget(self._checkbox)
        layout.addWidget(name, 1)
        layout.addWidget(number)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selectedStyleTab", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def sync_style(self, style: LayerStyle) -> None:
        self._style = style
        self._checkbox.blockSignals(True)
        self._checkbox.setChecked(style.enabled)
        self._checkbox.blockSignals(False)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self.clicked.emit(self._style.id)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._press_pos is None:
            super().mouseMoveEvent(event)
            return

        distance = (event.position().toPoint() - self._press_pos).manhattanLength()
        if distance < QApplication.startDragDistance():
            return

        mime = QMimeData()
        payload = f"{self._layer_id}:{self._style.id}".encode("utf-8")
        mime.setData(STYLE_MIME_TYPE, QByteArray(payload))

        pixmap, hot_spot = self._drag_preview()

        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(pixmap)
        drag.setHotSpot(hot_spot)
        drag.exec(Qt.DropAction.MoveAction)
        self._press_pos = None

    def _drag_preview(self) -> tuple[QPixmap, QPoint]:
        row_pixmap = self.grab()
        pixmap = QPixmap(row_pixmap.size())
        pixmap.setDevicePixelRatio(row_pixmap.devicePixelRatio())
        pixmap.fill(Qt.GlobalColor.transparent)

        logical_size = pixmap.deviceIndependentSize()
        logical_rect = QRectF(0.0, 0.0, logical_size.width(), logical_size.height())
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(0.72)
        painter.drawPixmap(0, 0, row_pixmap)
        painter.setOpacity(1.0)
        painter.setPen(QPen(QColor("#36c28f"), 1.4))
        painter.drawRoundedRect(logical_rect.adjusted(1.0, 1.0, -2.0, -2.0), 4.0, 4.0)
        painter.end()

        fallback = QPoint(round(logical_size.width() / 2.0), round(logical_size.height() / 2.0))
        press_pos = self._press_pos if self._press_pos is not None else fallback
        hot_spot = QPoint(
            max(0, min(press_pos.x(), max(0, int(logical_size.width()) - 1))),
            max(0, min(press_pos.y(), max(0, int(logical_size.height()) - 1))),
        )
        return pixmap, hot_spot

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override.
        body = self._tabs_body()
        if body is not None and body._accept_style_drag(event, self.mapTo(body, event.position().toPoint())):
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        body = self._tabs_body()
        if body is not None and body._accept_style_drag(event, self.mapTo(body, event.position().toPoint())):
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override.
        body = self._tabs_body()
        if body is not None and body._drop_style_drag(event, self.mapTo(body, event.position().toPoint())):
            return
        super().dropEvent(event)

    def _tabs_body(self) -> StyleTabsBody | None:
        parent = self.parentWidget()
        return parent if isinstance(parent, StyleTabsBody) else None


class StyleTrashButton(QToolButton):
    style_dropped = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.mimeData().hasFormat(STYLE_MIME_TYPE):
            self._set_drop_active(True)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._set_drop_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.mimeData().hasFormat(STYLE_MIME_TYPE):
            payload = bytes(event.mimeData().data(STYLE_MIME_TYPE)).decode("utf-8")
            layer_id, style_id = payload.split(":", 1)
            self._set_drop_active(False)
            self.style_dropped.emit(layer_id, style_id)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def _set_drop_active(self, active: bool) -> None:
        self.setProperty("dropActive", active)
        self.style().unpolish(self)
        self.style().polish(self)


class StrokeStylePage(QFrame):
    settings_changed = Signal(object)

    def __init__(self, style: LayerStyle, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerPropertiesPage")
        self._updating = True
        self._settings = self._normalized_settings(style)
        self._gradient = gradient_from_settings(self._settings)
        self._gradient_dialog: GradientPickerDialog | None = None
        self._color_dialog: GradientColorPickerDialog | None = None
        self._color_before_dialog = QColor(str(self._settings["color"]))
        self._dragging_slider = False
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.timeout.connect(self._emit_settings_now)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel(f"Обведення {index}", self)
        title.setObjectName("LayerPropertiesSectionTitle")

        self._preview = StrokePreview(self)
        self._preview.setFixedHeight(96)
        self._preview.set_settings(self._settings)

        self._opacity_value = QLabel("", self)
        self._opacity_value.setObjectName("LayerPropertiesValue")
        opacity_row, self._opacity_slider = self._slider_with_value("Непрозорість", 0, 100, self)
        self._opacity_slider.setValue(int(self._settings["opacity"]))

        selects = QWidget(self)
        selects_layout = QHBoxLayout(selects)
        selects_layout.setContentsMargins(0, 0, 0, 0)
        selects_layout.setSpacing(8)
        self._fill_type = QComboBox(selects)
        self._fill_type.addItem("Суцільний", "solid")
        self._fill_type.addItem("Градієнт", "gradient")
        self._position = QComboBox(selects)
        self._position.addItem("Ззовні", "outside")
        self._position.addItem("По центру", "center")
        self._position.addItem("Всередині", "inside")
        selects_layout.addWidget(self._fill_type, 1)
        selects_layout.addWidget(self._position, 1)

        self._color_button = QPushButton(self)
        self._color_button.setObjectName("StrokeColorButton")
        self._color_button.clicked.connect(self._pick_color)
        self._gradient_button = GradientPreviewButton(self)
        self._gradient_button.setObjectName("StrokeGradientButton")
        self._gradient_button.setToolTip("Відкрити Gradient Picker")
        self._gradient_button.clicked.connect(self._open_gradient_picker)

        size_header = QWidget(self)
        size_header_layout = QHBoxLayout(size_header)
        size_header_layout.setContentsMargins(0, 0, 0, 0)
        size_header_layout.addWidget(QLabel("Розмір", size_header))
        size_header_layout.addStretch(1)
        self._size_value = QLabel("", size_header)
        self._size_value.setObjectName("LayerPropertiesValue")
        size_header_layout.addWidget(self._size_value)
        self._size_slider = JumpSlider(Qt.Orientation.Horizontal, self)
        self._size_slider.setRange(0, SIZE_SLIDER_MAX)
        self._size_slider.setValue(self._size_to_slider(int(self._settings["size"])))

        layout.addWidget(title)
        layout.addWidget(self._preview)
        layout.addWidget(opacity_row)
        layout.addWidget(selects)
        layout.addWidget(self._color_button)
        layout.addWidget(self._gradient_button)
        layout.addWidget(size_header)
        layout.addWidget(self._size_slider)
        layout.addStretch(1)

        self._fill_type.setCurrentIndex(self._fill_type.findData(self._settings["fill_type"]))
        self._position.setCurrentIndex(self._position.findData(self._settings["position"]))
        self._sync_ui_labels()

        self._opacity_slider.sliderPressed.connect(self._begin_slider_drag)
        self._opacity_slider.valueChanged.connect(lambda _value: self._on_controls_changed())
        self._opacity_slider.sliderReleased.connect(self._finish_slider_drag)
        self._fill_type.currentIndexChanged.connect(lambda _index: self._on_controls_changed())
        self._position.currentIndexChanged.connect(lambda _index: self._on_controls_changed())
        self._size_slider.sliderPressed.connect(self._begin_slider_drag)
        self._size_slider.valueChanged.connect(lambda _value: self._on_controls_changed())
        self._size_slider.sliderReleased.connect(self._finish_slider_drag)
        self._updating = False

    def _slider_with_value(self, label: str, minimum: int, maximum: int, parent: QWidget) -> tuple[QWidget, QSlider]:
        container = QWidget(parent)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        header = QHBoxLayout()
        header.addWidget(QLabel(label, container))
        header.addStretch(1)
        header.addWidget(self._opacity_value)
        slider = JumpSlider(Qt.Orientation.Horizontal, container)
        slider.setRange(minimum, maximum)
        layout.addLayout(header)
        layout.addWidget(slider)
        return container, slider

    def _pick_color(self) -> None:
        if self._color_dialog is not None and self._color_dialog.isVisible():
            self._color_dialog.raise_()
            self._color_dialog.activateWindow()
            return

        self._color_before_dialog = QColor(str(self._settings["color"]))
        dialog = GradientColorPickerDialog(self._color_before_dialog, self.window())
        dialog.preview_changed.connect(lambda color: self._set_solid_color(color, immediate=True))
        dialog.saved.connect(lambda color: self._set_solid_color(color, immediate=True))
        dialog.canceled.connect(lambda color: self._set_solid_color(color, immediate=True))
        dialog.finished.connect(lambda _result: self._clear_color_dialog())
        self._color_dialog = dialog
        self._place_color_dialog(dialog)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_controls_changed(self) -> None:
        if self._updating:
            return
        next_settings = {
            "opacity": self._opacity_slider.value(),
            "fill_type": self._fill_type.currentData(),
            "position": self._position.currentData(),
            "size": self._slider_to_size(self._size_slider.value()),
            "gradient": self._gradient.to_dict(),
            "color": self._settings.get("color", "#36c28f"),
        }
        if next_settings == self._settings:
            return
        self._settings.update(next_settings)
        self._emit_settings()

    def _emit_settings(self, immediate: bool = False) -> None:
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)
        if immediate:
            self._emit_timer.stop()
            self._emit_settings_now()
            return
        if not self._emit_timer.isActive():
            delay = STYLE_DRAG_UPDATE_THROTTLE_MS if self._dragging_slider else STYLE_UPDATE_THROTTLE_MS
            self._emit_timer.start(delay)

    def _emit_settings_now(self) -> None:
        self.settings_changed.emit(dict(self._settings))

    def _begin_slider_drag(self) -> None:
        self._dragging_slider = True

    def _finish_slider_drag(self) -> None:
        self._dragging_slider = False
        self._emit_settings(immediate=True)

    def _sync_ui_labels(self) -> None:
        self._opacity_value.setText(f"{int(self._settings['opacity'])}%")
        self._size_value.setText(f"{int(self._settings['size'])} px")
        self._color_button.setText(str(self._settings["color"]))
        self._color_button.setStyleSheet(
            f"background: {self._settings['color']}; color: #f4f7f9; border: 1px solid #44505c; border-radius: 5px;"
        )
        gradient = self._settings["fill_type"] == "gradient"
        self._color_button.setVisible(not gradient)
        self._gradient_button.setVisible(gradient)
        self._gradient_button.set_gradient(self._gradient)

    def _normalized_settings(self, style: LayerStyle) -> dict[str, object]:
        return {
            "opacity": int(style.settings.get("opacity", 100)),
            "fill_type": str(style.settings.get("fill_type", "solid")),
            "position": str(style.settings.get("position", "outside")),
            "color": str(style.settings.get("color", "#36c28f")),
            "size": int(style.settings.get("size", 3)),
            "gradient": GradientValue.from_dict(style.settings.get("gradient")).to_dict(),
        }

    def _open_gradient_picker(self) -> None:
        if self._gradient_dialog is not None and self._gradient_dialog.isVisible():
            self._gradient_dialog.raise_()
            self._gradient_dialog.activateWindow()
            return
        active_dialog = GradientPickerDialog.active_dialog()
        if active_dialog is not None:
            active_dialog.raise_()
            active_dialog.activateWindow()
            return

        dialog = GradientPickerDialog(self._gradient, self.window())
        dialog.preview_changed.connect(self._apply_gradient_preview)
        dialog.saved.connect(self._apply_gradient_saved)
        dialog.canceled.connect(self._apply_gradient_canceled)
        dialog.finished.connect(lambda _result: self._clear_gradient_dialog())
        self._gradient_dialog = dialog

        parent_window = self.window()
        if parent_window is not None:
            parent_geometry = parent_window.geometry()
            dialog.resize(
                min(max(520, int(parent_geometry.width() * 0.42)), int(parent_geometry.width() * 0.8)),
                min(max(430, int(parent_geometry.height() * 0.58)), int(parent_geometry.height() * 0.8)),
            )
            position = parent_geometry.topLeft() + QPoint(24, 24)
            dialog.move(dialog.clamped_window_pos(position))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _apply_gradient_preview(self, gradient: GradientValue) -> None:
        self._set_gradient(gradient, immediate=True)

    def _apply_gradient_saved(self, gradient: GradientValue) -> None:
        self._set_gradient(gradient, immediate=True)

    def _apply_gradient_canceled(self, gradient: GradientValue) -> None:
        self._set_gradient(gradient, immediate=True)

    def _set_gradient(self, gradient: GradientValue, immediate: bool) -> None:
        self._gradient = gradient.copy()
        self._settings["fill_type"] = "gradient"
        self._settings["gradient"] = self._gradient.to_dict()
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)
        self._emit_settings(immediate=immediate)

    def _set_solid_color(self, color: QColor, immediate: bool) -> None:
        if not color.isValid():
            return
        self._settings["fill_type"] = "solid"
        self._settings["color"] = color.name()
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)
        self._emit_settings(immediate=immediate)

    def sync_style(self, style: LayerStyle) -> None:
        if (
            self._gradient_dialog is not None
            and self._gradient_dialog.isVisible()
            or self._color_dialog is not None
            and self._color_dialog.isVisible()
        ):
            return

        next_settings = self._normalized_settings(style)
        if next_settings == self._settings:
            return

        self._updating = True
        self._settings = next_settings
        self._gradient = gradient_from_settings(self._settings)
        self._opacity_slider.setValue(int(self._settings["opacity"]))
        self._fill_type.setCurrentIndex(self._fill_type.findData(self._settings["fill_type"]))
        self._position.setCurrentIndex(self._position.findData(self._settings["position"]))
        self._size_slider.setValue(self._size_to_slider(int(self._settings["size"])))
        self._updating = False
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)

    def _clear_gradient_dialog(self) -> None:
        self._gradient_dialog = None

    def _clear_color_dialog(self) -> None:
        self._color_dialog = None

    def _place_color_dialog(self, dialog: GradientColorPickerDialog) -> None:
        parent_window = self.window()
        if parent_window is None:
            return
        parent_geometry = parent_window.geometry()
        dialog.resize(
            min(max(460, int(parent_geometry.width() * 0.34)), int(parent_geometry.width() * 0.7)),
            min(max(360, int(parent_geometry.height() * 0.5)), int(parent_geometry.height() * 0.75)),
        )
        dialog.move(parent_geometry.topLeft() + QPoint(28, 28))

    def _size_to_slider(self, size: int) -> int:
        size = max(0, min(MAX_STROKE_SIZE, size))
        if size <= 0:
            return 0
        return round(log1p(size) / log1p(MAX_STROKE_SIZE) * SIZE_SLIDER_MAX)

    def _slider_to_size(self, slider_value: int) -> int:
        if slider_value <= 0:
            return 0
        value = expm1(slider_value / SIZE_SLIDER_MAX * log1p(MAX_STROKE_SIZE))
        return max(0, min(MAX_STROKE_SIZE, round(value)))


class StrokePreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StrokePreview")
        self._settings: dict[str, object] = {}
        self._gradient_renderer = GradientRenderer()

    def set_settings(self, settings: dict[str, object]) -> None:
        self._settings = dict(settings)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#11161b"))

        path = QPainterPath()
        font = QFont("Segoe UI", 36, QFont.Weight.Bold)
        path.addText(24, 64, font, "Aa")

        size = max(1, min(18, int(self._settings.get("size", 3)) // 3 + 2))
        opacity = max(0, min(255, round(int(self._settings.get("opacity", 100)) * 2.55)))
        fill_type = str(self._settings.get("fill_type", "solid"))
        if fill_type == "gradient":
            brush = self._gradient_renderer.brush_for_rect(
                GradientValue.from_dict(self._settings.get("gradient")),
                QRectF(self.rect()),
            )
            pen = QPen(brush, size)
        else:
            color = QColor(str(self._settings.get("color", "#36c28f")))
            color.setAlpha(opacity)
            pen = QPen(color, size)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.strokePath(path, pen)
        painter.fillPath(path, QColor("#f7fbff"))
        painter.end()


class ColorOverlayStylePage(QFrame):
    settings_changed = Signal(object)

    def __init__(self, style: LayerStyle, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerPropertiesPage")
        self._updating = True
        self._settings = self._normalized_settings(style)
        self._color_dialog: GradientColorPickerDialog | None = None
        self._dragging_slider = False
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.timeout.connect(self._emit_settings_now)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel(f"{STYLE_LABELS[LayerStyleKind.COLOR_OVERLAY]} {index}", self)
        title.setObjectName("LayerPropertiesSectionTitle")

        self._preview = ColorOverlayPreview(self)
        self._preview.setFixedHeight(96)
        self._preview.set_settings(self._settings)

        self._opacity_value = QLabel("", self)
        self._opacity_value.setObjectName("LayerPropertiesValue")
        opacity_row, self._opacity_slider = self._slider_with_value("Непрозорість", 0, 100, self)
        self._opacity_slider.setValue(int(self._settings["opacity"]))

        self._color_button = QPushButton(self)
        self._color_button.setObjectName("StrokeColorButton")
        self._color_button.clicked.connect(self._pick_color)

        layout.addWidget(title)
        layout.addWidget(self._preview)
        layout.addWidget(opacity_row)
        layout.addWidget(self._color_button)
        layout.addStretch(1)

        self._sync_ui_labels()
        self._opacity_slider.sliderPressed.connect(self._begin_slider_drag)
        self._opacity_slider.valueChanged.connect(lambda _value: self._on_controls_changed())
        self._opacity_slider.sliderReleased.connect(self._finish_slider_drag)
        self._updating = False

    def _slider_with_value(self, label: str, minimum: int, maximum: int, parent: QWidget) -> tuple[QWidget, QSlider]:
        container = QWidget(parent)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        header = QHBoxLayout()
        header.addWidget(QLabel(label, container))
        header.addStretch(1)
        header.addWidget(self._opacity_value)
        slider = JumpSlider(Qt.Orientation.Horizontal, container)
        slider.setRange(minimum, maximum)
        layout.addLayout(header)
        layout.addWidget(slider)
        return container, slider

    def _pick_color(self) -> None:
        if self._color_dialog is not None and self._color_dialog.isVisible():
            self._color_dialog.raise_()
            self._color_dialog.activateWindow()
            return

        dialog = GradientColorPickerDialog(QColor(str(self._settings["color"])), self.window())
        dialog.preview_changed.connect(lambda color: self._set_color(color, immediate=True))
        dialog.saved.connect(lambda color: self._set_color(color, immediate=True))
        dialog.canceled.connect(lambda color: self._set_color(color, immediate=True))
        dialog.finished.connect(lambda _result: self._clear_color_dialog())
        self._color_dialog = dialog
        self._place_color_dialog(dialog)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_controls_changed(self) -> None:
        if self._updating:
            return
        next_settings = {
            "opacity": self._opacity_slider.value(),
            "color": self._settings.get("color", "#36c28f"),
        }
        if next_settings == self._settings:
            return
        self._settings.update(next_settings)
        self._emit_settings()

    def _emit_settings(self, immediate: bool = False) -> None:
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)
        if immediate:
            self._emit_timer.stop()
            self._emit_settings_now()
            return
        if not self._emit_timer.isActive():
            delay = STYLE_DRAG_UPDATE_THROTTLE_MS if self._dragging_slider else STYLE_UPDATE_THROTTLE_MS
            self._emit_timer.start(delay)

    def _emit_settings_now(self) -> None:
        self.settings_changed.emit(dict(self._settings))

    def _begin_slider_drag(self) -> None:
        self._dragging_slider = True

    def _finish_slider_drag(self) -> None:
        self._dragging_slider = False
        self._emit_settings(immediate=True)

    def _set_color(self, color: QColor, immediate: bool) -> None:
        if not color.isValid():
            return
        self._settings["color"] = color.name()
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)
        self._emit_settings(immediate=immediate)

    def _sync_ui_labels(self) -> None:
        self._opacity_value.setText(f"{int(self._settings['opacity'])}%")
        color = QColor(str(self._settings["color"]))
        if not color.isValid():
            color = QColor("#36c28f")
            self._settings["color"] = color.name()
        self._color_button.setText(color.name())
        self._color_button.setStyleSheet(
            f"background: {color.name()}; color: #f4f7f9; border: 1px solid #44505c; border-radius: 5px;"
        )

    def sync_style(self, style: LayerStyle) -> None:
        if self._color_dialog is not None and self._color_dialog.isVisible():
            return
        next_settings = self._normalized_settings(style)
        if next_settings == self._settings:
            return
        self._updating = True
        self._settings = next_settings
        self._opacity_slider.setValue(int(self._settings["opacity"]))
        self._updating = False
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)

    def _normalized_settings(self, style: LayerStyle) -> dict[str, object]:
        return {
            "opacity": int(style.settings.get("opacity", 100)),
            "color": str(style.settings.get("color", "#36c28f")),
        }

    def _clear_color_dialog(self) -> None:
        self._color_dialog = None

    def _place_color_dialog(self, dialog: GradientColorPickerDialog) -> None:
        parent_window = self.window()
        if parent_window is None:
            return
        parent_geometry = parent_window.geometry()
        dialog.resize(
            min(max(460, int(parent_geometry.width() * 0.34)), int(parent_geometry.width() * 0.7)),
            min(max(360, int(parent_geometry.height() * 0.5)), int(parent_geometry.height() * 0.75)),
        )
        dialog.move(parent_geometry.topLeft() + QPoint(28, 28))


class ColorOverlayPreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StrokePreview")
        self._settings: dict[str, object] = {}

    def set_settings(self, settings: dict[str, object]) -> None:
        self._settings = dict(settings)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#11161b"))

        content = QRectF(24, 18, max(24, self.width() - 48), max(24, self.height() - 36))
        path = QPainterPath()
        path.addRoundedRect(content, 7, 7)

        painter.save()
        painter.setClipPath(path)
        painter.fillRect(QRectF(content.left(), content.top(), content.width() / 2, content.height()), QColor("#f4f7f9"))
        painter.fillRect(
            QRectF(content.center().x(), content.top(), content.width() / 2, content.height()),
            QColor("#111111"),
        )
        color = QColor(str(self._settings.get("color", "#36c28f")))
        if not color.isValid():
            color = QColor("#36c28f")
        color.setAlphaF(max(0.0, min(1.0, float(self._settings.get("opacity", 100)) / 100.0)))
        painter.fillRect(content, color)
        painter.restore()

        painter.setPen(QPen(QColor("#44505c"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(content, 7, 7)
        painter.end()


class GradientOverlayStylePage(QFrame):
    settings_changed = Signal(object)

    def __init__(self, style: LayerStyle, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LayerPropertiesPage")
        self._updating = True
        self._settings = self._normalized_settings(style)
        self._gradient = gradient_from_settings(self._settings)
        self._gradient_dialog: GradientPickerDialog | None = None
        self._dragging_slider = False
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.timeout.connect(self._emit_settings_now)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel(f"{STYLE_LABELS[LayerStyleKind.GRADIENT_OVERLAY]} {index}", self)
        title.setObjectName("LayerPropertiesSectionTitle")

        self._preview = GradientOverlayPreview(self)
        self._preview.setFixedHeight(96)
        self._preview.set_settings(self._settings)

        self._opacity_value = QLabel("", self)
        self._opacity_value.setObjectName("LayerPropertiesValue")
        opacity_row, self._opacity_slider = self._slider_with_value("Непрозорість", 0, 100, self)
        self._opacity_slider.setValue(int(self._settings["opacity"]))

        self._gradient_button = GradientPreviewButton(self)
        self._gradient_button.setObjectName("GradientOverlayButton")
        self._gradient_button.setToolTip("Відкрити Gradient Picker")
        self._gradient_button.clicked.connect(self._open_gradient_picker)

        layout.addWidget(title)
        layout.addWidget(self._preview)
        layout.addWidget(opacity_row)
        layout.addWidget(self._gradient_button)
        layout.addStretch(1)

        self._sync_ui_labels()
        self._opacity_slider.sliderPressed.connect(self._begin_slider_drag)
        self._opacity_slider.valueChanged.connect(lambda _value: self._on_controls_changed())
        self._opacity_slider.sliderReleased.connect(self._finish_slider_drag)
        self._updating = False

    def _slider_with_value(
        self,
        label: str,
        minimum: int,
        maximum: int,
        parent: QWidget,
    ) -> tuple[QWidget, QSlider]:
        container = QWidget(parent)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        header = QHBoxLayout()
        header.addWidget(QLabel(label, container))
        header.addStretch(1)
        header.addWidget(self._opacity_value)
        slider = JumpSlider(Qt.Orientation.Horizontal, container)
        slider.setRange(minimum, maximum)
        layout.addLayout(header)
        layout.addWidget(slider)
        return container, slider

    def _open_gradient_picker(self) -> None:
        if self._gradient_dialog is not None and self._gradient_dialog.isVisible():
            self._gradient_dialog.raise_()
            self._gradient_dialog.activateWindow()
            return
        active_dialog = GradientPickerDialog.active_dialog()
        if active_dialog is not None:
            active_dialog.raise_()
            active_dialog.activateWindow()
            return

        dialog = GradientPickerDialog(self._gradient, self.window())
        dialog.preview_changed.connect(self._apply_gradient_preview)
        dialog.saved.connect(self._apply_gradient_saved)
        dialog.canceled.connect(self._apply_gradient_canceled)
        dialog.finished.connect(lambda _result: self._clear_gradient_dialog())
        self._gradient_dialog = dialog

        parent_window = self.window()
        if parent_window is not None:
            parent_geometry = parent_window.geometry()
            dialog.resize(
                min(max(520, int(parent_geometry.width() * 0.42)), int(parent_geometry.width() * 0.8)),
                min(max(430, int(parent_geometry.height() * 0.58)), int(parent_geometry.height() * 0.8)),
            )
            position = parent_geometry.topLeft() + QPoint(24, 24)
            dialog.move(dialog.clamped_window_pos(position))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_controls_changed(self) -> None:
        if self._updating:
            return
        next_settings = {
            "opacity": self._opacity_slider.value(),
            "gradient": self._gradient.to_dict(),
        }
        if next_settings == self._settings:
            return
        self._settings.update(next_settings)
        self._emit_settings()

    def _emit_settings(self, immediate: bool = False) -> None:
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)
        if immediate:
            self._emit_timer.stop()
            self._emit_settings_now()
            return
        if not self._emit_timer.isActive():
            delay = STYLE_DRAG_UPDATE_THROTTLE_MS if self._dragging_slider else STYLE_UPDATE_THROTTLE_MS
            self._emit_timer.start(delay)

    def _emit_settings_now(self) -> None:
        self.settings_changed.emit(dict(self._settings))

    def _begin_slider_drag(self) -> None:
        self._dragging_slider = True

    def _finish_slider_drag(self) -> None:
        self._dragging_slider = False
        self._emit_settings(immediate=True)

    def _apply_gradient_preview(self, gradient: GradientValue) -> None:
        self._set_gradient(gradient, immediate=True)

    def _apply_gradient_saved(self, gradient: GradientValue) -> None:
        self._set_gradient(gradient, immediate=True)

    def _apply_gradient_canceled(self, gradient: GradientValue) -> None:
        self._set_gradient(gradient, immediate=True)

    def _set_gradient(self, gradient: GradientValue, immediate: bool) -> None:
        self._gradient = gradient.copy()
        self._settings["gradient"] = self._gradient.to_dict()
        self._emit_settings(immediate=immediate)

    def _sync_ui_labels(self) -> None:
        self._opacity_value.setText(f"{int(self._settings['opacity'])}%")
        self._gradient_button.set_gradient(self._gradient)

    def sync_style(self, style: LayerStyle) -> None:
        if self._gradient_dialog is not None and self._gradient_dialog.isVisible():
            return
        next_settings = self._normalized_settings(style)
        if next_settings == self._settings:
            return
        self._updating = True
        self._settings = next_settings
        self._gradient = gradient_from_settings(self._settings)
        self._opacity_slider.setValue(int(self._settings["opacity"]))
        self._updating = False
        self._sync_ui_labels()
        self._preview.set_settings(self._settings)

    def _normalized_settings(self, style: LayerStyle) -> dict[str, object]:
        return {
            "opacity": int(style.settings.get("opacity", 100)),
            "gradient": GradientValue.from_dict(style.settings.get("gradient")).to_dict(),
        }

    def _clear_gradient_dialog(self) -> None:
        self._gradient_dialog = None


class GradientOverlayPreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StrokePreview")
        self._settings: dict[str, object] = {}
        self._gradient_renderer = GradientRenderer()

    def set_settings(self, settings: dict[str, object]) -> None:
        self._settings = dict(settings)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override.
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#11161b"))

        content = QRectF(24, 18, max(24, self.width() - 48), max(24, self.height() - 36))
        path = QPainterPath()
        path.addRoundedRect(content, 7, 7)

        painter.save()
        painter.setClipPath(path)
        painter.fillRect(QRectF(content.left(), content.top(), content.width() / 2, content.height()), QColor("#f4f7f9"))
        painter.fillRect(
            QRectF(content.center().x(), content.top(), content.width() / 2, content.height()),
            QColor("#111111"),
        )
        painter.setOpacity(max(0.0, min(1.0, float(self._settings.get("opacity", 100)) / 100.0)))
        painter.fillRect(
            content,
            self._gradient_renderer.brush_for_rect(
                GradientValue.from_dict(self._settings.get("gradient")),
                content,
            ),
        )
        painter.restore()

        painter.setPen(QPen(QColor("#44505c"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(content, 7, 7)
        painter.end()


class LayerStylePopover(QFrame):
    style_add_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("LayerStylePopover")
        self._layer: LayerModel | None = None
        self._rows: dict[LayerStyleKind, StyleAddRow] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        for kind in STYLE_KINDS:
            row = StyleAddRow(kind, self)
            row.clicked.connect(self._on_row_clicked)
            layout.addWidget(row)
            self._rows[kind] = row

    def set_layer(self, layer: LayerModel) -> None:
        self._layer = layer
        self._refresh()

    def show_for(self, layer: LayerModel, anchor: QWidget, bounds_widget: QWidget) -> None:
        self.set_layer(layer)
        self.adjustSize()
        size = self.sizeHint()
        pos = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        bounds = bounds_widget.frameGeometry()
        x = min(pos.x(), bounds.right() - size.width())
        y = min(pos.y(), bounds.bottom() - size.height())
        x = max(bounds.left(), x)
        y = max(bounds.top(), y)
        self.move(QPoint(x, y))
        self.show()

    def _refresh(self) -> None:
        if self._layer is None:
            return
        for kind, row in self._rows.items():
            row.set_count(self._layer.styles.count_kind(kind))

    def _on_row_clicked(self, kind_value: str) -> None:
        self.style_add_requested.emit(kind_value)
        self.hide()


class StyleAddRow(QFrame):
    clicked = Signal(str)

    def __init__(self, kind: LayerStyleKind, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StyleAddRow")
        self._kind = kind
        self._disabled = False

        self._plus = QLabel("+", self)
        self._plus.setObjectName("StyleAddPlus")
        self._name = QLabel(STYLE_LABELS[kind], self)
        self._name.setObjectName("StyleAddName")
        self._count = QLabel("0/3", self)
        self._count.setObjectName("StyleAddCount")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 6, 9, 6)
        layout.setSpacing(8)
        layout.addWidget(self._plus)
        layout.addWidget(self._name, 1)
        layout.addWidget(self._count)

    def set_count(self, count: int) -> None:
        capped = max(0, min(MAX_STYLES_PER_KIND, count))
        self._disabled = capped >= MAX_STYLES_PER_KIND
        self._plus.setVisible(not self._disabled)
        self._count.setText(f"{capped}/{MAX_STYLES_PER_KIND}")
        self.setProperty("limitReached", self._disabled)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._disabled or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self.clicked.emit(self._kind.value)
        event.accept()
