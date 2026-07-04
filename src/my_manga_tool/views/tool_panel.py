from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config.tools import TOOL_GROUPS
from ..models.tool import ToolDefinition, ToolGroupDefinition
from .widgets.color_swatch import ColorSwatch
from .widgets.icon_factory import make_tool_icon


class ToolFlyoutRow(QFrame):
    clicked = Signal(str)

    def __init__(
        self,
        tool: ToolDefinition,
        shortcut_text: str,
        is_panel_tool: bool,
        is_active_tool: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tool_id = tool.id
        self.setObjectName("FlyoutToolRow")
        self.setProperty("panelTool", is_panel_tool)
        self.setProperty("activeTool", is_active_tool)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(238, 34)
        self.setToolTip(tool.tooltip)

        icon = QLabel(self)
        icon.setObjectName("FlyoutToolIcon")
        icon.setPixmap(make_tool_icon(tool.id, is_active_tool).pixmap(22, 22))
        icon.setFixedSize(24, 24)

        name = QLabel(tool.name, self)
        name.setObjectName("FlyoutToolName")

        shortcut = QLabel(shortcut_text, self)
        shortcut.setObjectName("FlyoutToolShortcut")
        shortcut.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        shortcut.setFixedWidth(58)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(8)
        layout.addWidget(icon)
        layout.addWidget(name, 1)
        layout.addWidget(shortcut)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._tool_id)
            event.accept()
            return
        super().mousePressEvent(event)


class ToolFlyout(QFrame):
    tool_requested = Signal(str)

    def __init__(
        self,
        tools: tuple[ToolDefinition, ...],
        group: ToolGroupDefinition,
        panel_tool_id: str,
        active_tool_id: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ToolFlyout")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(3)

        for tool in tools:
            shortcut_text = self._shortcut_for(tool, group, panel_tool_id)
            row = ToolFlyoutRow(
                tool=tool,
                shortcut_text=shortcut_text,
                is_panel_tool=tool.id == panel_tool_id,
                is_active_tool=tool.id == active_tool_id,
                parent=self,
            )
            row.clicked.connect(self.tool_requested)
            layout.addWidget(row)

    def _shortcut_for(
        self,
        tool: ToolDefinition,
        group: ToolGroupDefinition,
        panel_tool_id: str,
    ) -> str:
        if tool.shortcut:
            return tool.shortcut
        if group.shortcut and tool.id == panel_tool_id:
            return group.shortcut
        return ""


class ToolPanel(QFrame):
    tool_requested = Signal(str)
    primary_color_requested = Signal()
    secondary_color_requested = Signal()
    swap_colors_requested = Signal()

    def __init__(self, tools: tuple[ToolDefinition, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ToolPanel")
        self.setFixedWidth(50)

        self._tools = {tool.id: tool for tool in tools}
        self._group_defs = TOOL_GROUPS
        self._groups_by_id = {group.id: group for group in self._group_defs}
        self._tool_to_group = {
            tool_id: group.id
            for group in self._group_defs
            for tool_id in group.tool_ids
        }
        self._group_active_tool = {
            group.id: group.tool_ids[0]
            for group in self._group_defs
        }
        self._group_buttons: dict[str, QToolButton] = {}
        self._button_to_group: dict[QToolButton, ToolGroupDefinition] = {}
        self._active_flyout: ToolFlyout | None = None
        self._active_flyout_group: str | None = None
        self._hover_button: QToolButton | None = None
        self._active_tool_id = ""
        self._shortcuts: list[QShortcut] = []

        self._hover_close_timer = QTimer(self)
        self._hover_close_timer.setInterval(80)
        self._hover_close_timer.timeout.connect(self._hide_flyout_if_cursor_left)

        self._button_group = QButtonGroup(self)
        self._button_group.setExclusive(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 8, 7, 8)
        layout.setSpacing(3)

        for group in self._group_defs:
            if group.pin_to_bottom:
                continue
            self._add_group(layout, group)
            if group.id in {"eyedropper", "focus"}:
                layout.addWidget(self._separator())
            if group.id == "shape":
                layout.addWidget(self._separator())
                self._add_color_swatch(layout)
                layout.addWidget(self._separator())

        layout.addStretch(1)

        for group in self._group_defs:
            if group.pin_to_bottom:
                self._add_group(layout, group)

        self._register_shortcuts()

    def set_active_tool(self, tool_id: str) -> None:
        self._active_tool_id = tool_id
        group_id = self._tool_to_group.get(tool_id)
        if group_id:
            self._group_active_tool[group_id] = tool_id

        self._button_group.setExclusive(False)
        for current_group_id, button in self._group_buttons.items():
            active_tool_id = self._group_active_tool[current_group_id]
            is_active = current_group_id == group_id
            button.setChecked(is_active)
            button.setIcon(make_tool_icon(active_tool_id, is_active))
            button.setToolTip(self._tools[active_tool_id].tooltip)
        self._button_group.setExclusive(True)

        if self._active_flyout_group is not None and self._hover_button is not None:
            self._show_flyout(self._groups_by_id[self._active_flyout_group], self._hover_button, force=True)

    def set_colors(self, primary: QColor, secondary: QColor) -> None:
        self._color_swatch.set_colors(primary, secondary)

    def set_shortcuts_enabled(self, enabled: bool) -> None:
        for shortcut in self._shortcuts:
            shortcut.setEnabled(enabled)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override.
        if event.type() == QEvent.Type.Enter and self._is_color_swatch_widget(watched):
            self._hide_flyout()
            return False
        if event.type() == QEvent.Type.Enter and watched in self._button_to_group:
            self._show_flyout(self._button_to_group[watched], watched)
            return False
        if event.type() == QEvent.Type.Leave and watched in self._button_to_group:
            self._hover_close_timer.start()
            return False
        return super().eventFilter(watched, event)

    def _is_color_swatch_widget(self, widget) -> bool:
        return hasattr(self, "_color_swatch") and (
            widget is self._color_swatch or self._color_swatch.isAncestorOf(widget)
        )

    def _add_group(self, layout: QVBoxLayout, group: ToolGroupDefinition) -> None:
        tools = tuple(self._tools[tool_id] for tool_id in group.tool_ids if tool_id in self._tools)
        if not tools:
            return

        active_tool = tools[0]
        button = self._make_panel_button(active_tool)
        button.clicked.connect(lambda _checked=False, group_id=group.id: self._request_group_tool(group_id))
        button.installEventFilter(self)
        layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)

        self._button_group.addButton(button)
        self._group_buttons[group.id] = button
        self._button_to_group[button] = group

    def _add_color_swatch(self, layout: QVBoxLayout) -> None:
        self._color_swatch = ColorSwatch(self)
        self._color_swatch.installEventFilter(self)
        for child in self._color_swatch.findChildren(QWidget):
            child.installEventFilter(self)
        self._color_swatch.primary_requested.connect(self.primary_color_requested)
        self._color_swatch.secondary_requested.connect(self.secondary_color_requested)
        self._color_swatch.swap_requested.connect(self.swap_colors_requested)
        layout.addWidget(self._color_swatch, 0, Qt.AlignmentFlag.AlignHCenter)

    def _make_panel_button(self, tool: ToolDefinition) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("ToolButton")
        button.setCheckable(True)
        button.setAutoRaise(True)
        button.setIcon(make_tool_icon(tool.id))
        button.setIconSize(QSize(24, 24))
        button.setToolTip(tool.tooltip)
        button.setFixedSize(36, 32)
        return button

    def _request_group_tool(self, group_id: str) -> None:
        self._request_tool(self._group_active_tool[group_id])

    def _request_tool(self, tool_id: str) -> None:
        group_id = self._tool_to_group.get(tool_id)
        if group_id is not None:
            self._group_active_tool[group_id] = tool_id
        self.tool_requested.emit(tool_id)

    def _show_flyout(
        self,
        group: ToolGroupDefinition,
        button: QToolButton,
        force: bool = False,
    ) -> None:
        if (
            not force
            and self._active_flyout_group == group.id
            and self._active_flyout is not None
        ):
            return

        self._hide_flyout()
        self._hover_button = button

        tools = tuple(self._tools[tool_id] for tool_id in group.tool_ids if tool_id in self._tools)
        panel_tool_id = self._group_active_tool[group.id]
        self._active_flyout = ToolFlyout(
            tools=tools,
            group=group,
            panel_tool_id=panel_tool_id,
            active_tool_id=self._active_tool_id,
            parent=None,
        )
        self._active_flyout_group = group.id
        self._active_flyout.tool_requested.connect(self._on_flyout_tool_requested)
        self._active_flyout.move(button.mapToGlobal(QPoint(button.width() + 8, -4)))
        self._active_flyout.show()
        self._hover_close_timer.start()

    def _hide_flyout(self) -> None:
        self._hover_close_timer.stop()
        if self._active_flyout is not None:
            self._active_flyout.hide()
            self._active_flyout.deleteLater()
        self._active_flyout = None
        self._active_flyout_group = None
        self._hover_button = None

    def _hide_flyout_if_cursor_left(self) -> None:
        if self._active_flyout is None or self._hover_button is None:
            self._hide_flyout()
            return

        cursor_pos = QCursor.pos()
        button_rect = QRect(self._hover_button.mapToGlobal(QPoint(0, 0)), self._hover_button.size())
        flyout_rect = self._active_flyout.frameGeometry()
        bridge_rect = QRect(
            QPoint(button_rect.right(), min(button_rect.top(), flyout_rect.top())),
            QPoint(flyout_rect.left(), max(button_rect.bottom(), flyout_rect.bottom())),
        ).normalized()
        safe_rect = button_rect.united(flyout_rect).united(bridge_rect).adjusted(-4, -4, 4, 4)
        if not safe_rect.contains(cursor_pos):
            self._hide_flyout()

    def _on_flyout_tool_requested(self, tool_id: str) -> None:
        self._request_tool(tool_id)
        self._hide_flyout()

    def _register_shortcuts(self) -> None:
        registered: set[str] = set()
        for group in self._group_defs:
            if group.shortcut:
                self._register_shortcut(group.shortcut, lambda group_id=group.id: self._request_group_tool(group_id))
                registered.add(group.shortcut)

        for tool in self._tools.values():
            if not tool.shortcut or tool.shortcut in registered:
                continue
            self._register_shortcut(tool.shortcut, lambda tool_id=tool.id: self._request_tool(tool_id))
            registered.add(tool.shortcut)

    def _register_shortcut(self, shortcut_text: str, callback) -> None:
        shortcut = QShortcut(QKeySequence(shortcut_text), self)
        shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        shortcut.activated.connect(callback)
        self._shortcuts.append(shortcut)

    def _separator(self) -> QFrame:
        separator = QFrame(self)
        separator.setObjectName("ToolSeparator")
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(9)
        return separator
