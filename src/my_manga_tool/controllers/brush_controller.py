from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..config.brushes import BRUSH_PRESETS, DEFAULT_BRUSH_PRESET_ID, brush_preset_by_id
from ..models.brush import BrushPreset, BrushSettings


class BrushController(QObject):
    brush_changed = Signal(object, object, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        preset = brush_preset_by_id(DEFAULT_BRUSH_PRESET_ID)
        self._settings = BrushSettings(
            preset_id=preset.id,
            size=preset.default_size,
            hardness=preset.default_hardness,
        )
        self._recent_ids: list[str] = [
            "hard_round",
            "soft_round",
            "pencil",
            "watercolor",
            "airbrush",
        ]

    @property
    def presets(self) -> tuple[BrushPreset, ...]:
        return BRUSH_PRESETS

    @property
    def settings(self) -> BrushSettings:
        return self._settings.copy()

    @property
    def recent_presets(self) -> tuple[BrushPreset, ...]:
        return tuple(brush_preset_by_id(preset_id) for preset_id in self._recent_ids[:5])

    def set_size(self, size: int) -> None:
        size = max(0, min(500, int(size)))
        if self._settings.size == size:
            return
        self._settings.size = size
        self._emit_changed()

    def set_hardness(self, hardness: int) -> None:
        hardness = max(0, min(100, int(hardness)))
        if self._settings.hardness == hardness:
            return
        self._settings.hardness = hardness
        self._emit_changed()

    def select_preset(self, preset_id: str) -> None:
        if not any(preset.id == preset_id for preset in BRUSH_PRESETS):
            return

        preset = brush_preset_by_id(preset_id)
        self._settings.preset_id = preset.id
        self._settings.size = preset.default_size
        self._settings.hardness = preset.default_hardness
        self._recent_ids = [preset.id, *(current for current in self._recent_ids if current != preset.id)][:5]
        self._emit_changed()

    def _emit_changed(self) -> None:
        self.brush_changed.emit(self.settings, self.recent_presets, self.presets)
