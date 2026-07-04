from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ToolDefinition:
    id: str
    name: str
    shortcut: str | None
    group: str

    @property
    def tooltip(self) -> str:
        if self.shortcut:
            return f"{self.name}\nГаряча клавіша: {self.shortcut}"
        return self.name


@dataclass(frozen=True)
class ToolGroupDefinition:
    id: str
    tool_ids: tuple[str, ...]
    shortcut: str | None = None
    pin_to_bottom: bool = False
