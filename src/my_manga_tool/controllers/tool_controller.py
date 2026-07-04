from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..config.tools import DEFAULT_TOOL_ID, TOOLS
from ..models.tool import ToolDefinition


class ToolController(QObject):
    tool_changed = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tools = {tool.id: tool for tool in TOOLS}
        self._active_tool = self._tools[DEFAULT_TOOL_ID]

    @property
    def tools(self) -> tuple[ToolDefinition, ...]:
        return TOOLS

    @property
    def active_tool(self) -> ToolDefinition:
        return self._active_tool

    def select_tool(self, tool_id: str) -> None:
        tool = self._tools.get(tool_id)
        if tool is None or tool == self._active_tool:
            return

        self._active_tool = tool
        self.tool_changed.emit(tool)
