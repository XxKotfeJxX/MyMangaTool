from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4


class LayerStyleKind(StrEnum):
    STROKE = "stroke"
    COLOR_OVERLAY = "color_overlay"
    GRADIENT_OVERLAY = "gradient_overlay"
    INNER_GLOW = "inner_glow"
    OUTER_GLOW = "outer_glow"
    DROP_SHADOW = "drop_shadow"


STYLE_LABELS: dict[LayerStyleKind, str] = {
    LayerStyleKind.STROKE: "Обведення",
    LayerStyleKind.COLOR_OVERLAY: "Перекриття кольором",
    LayerStyleKind.GRADIENT_OVERLAY: "Перекриття градієнтом",
    LayerStyleKind.INNER_GLOW: "Внутрішнє свічення",
    LayerStyleKind.OUTER_GLOW: "Зовнішнє свічення",
    LayerStyleKind.DROP_SHADOW: "Тінь",
}


MAX_STYLES_PER_KIND = 3


@dataclass
class LayerStyle:
    kind: LayerStyleKind
    enabled: bool = False
    visible: bool = True
    settings: dict[str, object] = field(default_factory=dict)
    psd_descriptor: object | None = field(default=None, repr=False, compare=False)
    psd_root_key: bytes | None = field(default=None, repr=False, compare=False)
    psd_original_settings: dict[str, object] = field(default_factory=dict, repr=False, compare=False)
    psd_original_enabled: bool | None = field(default=None, repr=False, compare=False)
    id: str = field(default_factory=lambda: uuid4().hex)

    @property
    def label(self) -> str:
        return STYLE_LABELS[self.kind]


@dataclass
class LayerStyleCollection:
    visible: bool = True
    styles: list[LayerStyle] = field(default_factory=list)
    scale_percent: float = 100.0
    psd_descriptor: object | None = field(default=None, repr=False, compare=False)
    psd_tag: bytes | None = field(default=None, repr=False, compare=False)

    @property
    def has_styles(self) -> bool:
        return bool(self.styles)

    def by_id(self, style_id: str) -> LayerStyle | None:
        return next((style for style in self.styles if style.id == style_id), None)

    def by_kind(self, kind: LayerStyleKind) -> list[LayerStyle]:
        return [style for style in self.styles if style.kind == kind]

    def count_kind(self, kind: LayerStyleKind) -> int:
        return len(self.by_kind(kind))

    def can_add(self, kind: LayerStyleKind) -> bool:
        return self.count_kind(kind) < MAX_STYLES_PER_KIND
