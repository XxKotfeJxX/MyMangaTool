from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .layer import LayerModel
from .psd import PsdDocumentMetadata, PsdGroup
from .selection import SelectionModel


@dataclass
class DocumentModel:
    path: Path | None
    canvas_width: int
    canvas_height: int
    format_name: str
    layers: list[LayerModel]
    color_mode: str = "RGBA"
    selected_layer_id: str | None = None
    selection: SelectionModel | None = None
    psd_groups: list[PsdGroup] = field(default_factory=list)
    psd: PsdDocumentMetadata | None = None

    @property
    def title(self) -> str:
        return self.path.name if self.path is not None else "Без назви"

    @property
    def width(self) -> int:
        return self.canvas_width

    @property
    def height(self) -> int:
        return self.canvas_height

    @property
    def dimensions_text(self) -> str:
        return f"{self.width} x {self.height}px"

    @property
    def selected_layer(self) -> LayerModel | None:
        if self.selected_layer_id is None:
            return None
        return self.layer_by_id(self.selected_layer_id)

    def layer_by_id(self, layer_id: str) -> LayerModel | None:
        return next((layer for layer in self.layers if layer.id == layer_id), None)

    def has_multiple_layers(self) -> bool:
        return len(self.layers) > 1
