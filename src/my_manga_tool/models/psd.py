from __future__ import annotations

from dataclasses import dataclass, field
from uuid import uuid4

from PySide6.QtGui import QImage


@dataclass
class PsdLayerMask:
    """Editable PSD layer-mask data kept separately from layer pixels.

    ``image`` contains the original user-mask channel (mask values are stored
    in its alpha channel). ``effective_image`` is an optional layer-sized
    preview with vector masks, density and feathering already applied.  The
    distinction prevents import from baking masks into the source pixels while
    still allowing an accurate canvas preview.
    """

    image: QImage = field(default_factory=QImage)
    effective_image: QImage = field(default_factory=QImage)
    offset_x: int = 0
    offset_y: int = 0
    background_color: int = 0
    disabled: bool = False
    invert: bool = False
    relative_to_layer: bool = False
    user_density: float = 100.0
    user_feather: float = 0.0
    vector_density: float = 100.0
    vector_feather: float = 0.0
    has_user_mask: bool = True
    has_vector_mask: bool = False

    def preview_image(self) -> QImage:
        if not self.effective_image.isNull():
            return self.effective_image
        return self.image


@dataclass
class PsdGroup:
    """One Photoshop folder in the source hierarchy."""

    name: str
    parent_id: str | None = None
    order_index: int = 0
    visible: bool = True
    opacity: float = 1.0
    fill_opacity: float = 1.0
    blend_mode: str = "pass_through"
    clipping: bool = False
    open_folder: bool = True
    raw_tagged_blocks: object | None = field(default=None, repr=False, compare=False)
    source_record: object | None = field(default=None, repr=False, compare=False)
    source_channels: object | None = field(default=None, repr=False, compare=False)
    source_bounding_record: object | None = field(default=None, repr=False, compare=False)
    source_bounding_channels: object | None = field(default=None, repr=False, compare=False)
    source_tree_path: tuple[int, ...] = field(default_factory=tuple, repr=False, compare=False)
    id: str = field(default_factory=lambda: uuid4().hex)


@dataclass
class PsdLayerMetadata:
    """PSD-only information which has no native PicsForge editor control yet."""

    source_kind: str = "pixel"
    source_layer_id: int = -1
    order_index: int = 0
    pixels_are_fallback_preview: bool = False
    raw_tagged_blocks: object | None = field(default=None, repr=False, compare=False)
    source_layer_class: object | None = field(default=None, repr=False, compare=False)
    source_record: object | None = field(default=None, repr=False, compare=False)
    source_channels: object | None = field(default=None, repr=False, compare=False)
    source_image_digest: str = ""
    source_mask_digest: str = ""
    source_mask_settings: tuple[object, ...] = field(default_factory=tuple)
    source_text: str | None = None
    source_text_signature: str = ""
    source_transform: tuple[float, float, float, float, float] | None = None
    source_tree_path: tuple[int, ...] = field(default_factory=tuple)
    source_flat_index: int = -1


@dataclass
class PsdDocumentMetadata:
    """Document-level Photoshop resources retained for loss-minimising export."""

    depth: int = 8
    version: int = 1
    color_mode: str = "RGB"
    compatibility_mode: object | None = field(default=None, repr=False, compare=False)
    image_resources: object | None = field(default=None, repr=False, compare=False)
    color_mode_data: object | None = field(default=None, repr=False, compare=False)
    global_layer_mask_info: object | None = field(default=None, repr=False, compare=False)
    global_tagged_blocks: object | None = field(default=None, repr=False, compare=False)
    source_image_data: object | None = field(default=None, repr=False, compare=False)
    source_record: object | None = field(default=None, repr=False, compare=False)
    source_leaf_count: int = 0
    source_group_count: int = 0
