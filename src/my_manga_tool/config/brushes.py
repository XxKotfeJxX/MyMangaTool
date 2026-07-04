from __future__ import annotations

from ..models.brush import BrushPreset


BRUSH_PRESETS: tuple[BrushPreset, ...] = (
    BrushPreset("soft_round", "М'який круглий", "general", "Основні пензлі", "soft_round", 36, 15, 0.72, 0.18),
    BrushPreset("hard_round", "Жорсткий круглий", "general", "Основні пензлі", "hard_round", 18, 100, 1.0, 0.18),
    BrushPreset("inking_round", "Контурний", "general", "Основні пензлі", "hard_round", 10, 92, 1.0, 0.16),
    BrushPreset("pencil", "Олівець", "dry", "Сухі пензлі", "pencil", 7, 80, 0.82, 0.16),
    BrushPreset("charcoal", "Вугілля", "dry", "Сухі пензлі", "charcoal", 22, 52, 0.76, 0.28),
    BrushPreset("pastel", "Пастель", "dry", "Сухі пензлі", "pastel", 28, 60, 0.7, 0.25),
    BrushPreset("watercolor", "Акварель", "wet", "Вологі пензлі", "watercolor", 42, 12, 0.34, 0.2),
    BrushPreset("gouache", "Гуаш", "wet", "Вологі пензлі", "gouache", 30, 72, 0.86, 0.2),
    BrushPreset("oil_bristle", "Олійна щетина", "wet", "Вологі пензлі", "bristle", 34, 68, 0.82, 0.22),
    BrushPreset("airbrush", "Аерограф", "effects", "Спеціальні пензлі", "airbrush", 56, 5, 0.26, 0.14),
    BrushPreset("grass", "Трава", "effects", "Спеціальні пензлі", "grass", 24, 75, 0.78, 0.35),
    BrushPreset("leaves", "Листя", "effects", "Спеціальні пензлі", "leaves", 32, 64, 0.72, 0.32),
)

DEFAULT_BRUSH_PRESET_ID = "hard_round"


def brush_preset_by_id(preset_id: str) -> BrushPreset:
    return next(
        (preset for preset in BRUSH_PRESETS if preset.id == preset_id),
        BRUSH_PRESETS[0],
    )
