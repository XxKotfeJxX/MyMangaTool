from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BrushPreset:
    id: str
    name: str
    category_id: str
    category_name: str
    tip: str
    default_size: int
    default_hardness: int
    opacity: float = 1.0
    spacing: float = 0.22


@dataclass
class BrushSettings:
    preset_id: str
    size: int = 18
    hardness: int = 85

    def copy(self) -> "BrushSettings":
        return BrushSettings(
            preset_id=self.preset_id,
            size=self.size,
            hardness=self.hardness,
        )
