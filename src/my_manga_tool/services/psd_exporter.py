from __future__ import annotations

import sys
from array import array
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from psd_tools.constants import BlendMode, ChannelID, Resource, Tag
from psd_tools.psd.descriptor import Descriptor, List as DescriptorList
from psd_tools.psd.layer_and_mask import MaskParameters
from psd_tools.terminology import Klass, Key

from ..models.document import DocumentModel
from ..models.layer import LayerModel
from ..models.layer_style import LayerStyleCollection
from ..models.psd import PsdGroup, PsdLayerMask
from ..utils.qt_image import qimage_to_pil, qimage_to_pil_mask
from .document_renderer import DocumentRenderer
from .psd_effect_codec import encode_layer_styles
from .psd_metadata_codec import encode_blend_mode, qimage_digest
from .psd_private_metadata import text_model_digest, write_private_metadata


class PsdExporter:
    """Native PSD writer with source-preserving paths for advanced layers."""

    _MAX_PREVIEW_PIXELS = 64_000_000
    _SUPPORTED_EFFECT_CLASSES = frozenset(
        {
            Klass.FrameFX.value,
            Klass.SolidFill.value,
            b"GrFl",
            Klass.InnerGlow.value,
            Klass.OuterGlow.value,
            Klass.DropShadow.value,
        }
    )
    # Only class-neutral layer metadata is safe after a Type/Smart Object/
    # vector layer has been rasterized.  In particular, copying TySh, SoLd,
    # PlLd or vmsk onto a PixelLayer makes Photoshop classify the replacement
    # as the old semantic layer even though its backing payload is gone.
    _SAFE_PIXEL_TAGS = frozenset(
        {
            Tag.ANNOTATIONS.value,
            Tag.BLEND_CLIPPING_ELEMENTS.value,
            Tag.BLEND_INTERIOR_ELEMENTS.value,
            Tag.CHANNEL_BLENDING_RESTRICTIONS_SETTING.value,
            Tag.COMPOSITOR_INFO.value,
            Tag.CONTENT_GENERATOR_EXTRA_DATA.value,
            Tag.EFFECTS_LAYER.value,
            Tag.EXPORT_SETTING1.value,
            Tag.EXPORT_SETTING2.value,
            Tag.FOREIGN_EFFECT_ID.value,
            Tag.KNOCKOUT_SETTING.value,
            Tag.LAYER_ID.value,
            Tag.LAYER_NAME_SOURCE_SETTING.value,
            Tag.LAYER_VERSION.value,
            Tag.METADATA_SETTING.value,
            Tag.OBJECT_BASED_EFFECTS_LAYER_INFO.value,
            Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V0.value,
            Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V1.value,
            Tag.PATTERN_DATA.value,
            Tag.PATTERNS1.value,
            Tag.PATTERNS2.value,
            Tag.PATTERNS3.value,
            Tag.PROTECTED_SETTING.value,
            Tag.REFERENCE_POINT.value,
            Tag.SHEET_COLOR_SETTING.value,
            Tag.TRANSPARENCY_SHAPES_LAYER.value,
            Tag.UNICODE_LAYER_NAME.value,
            Tag.USING_ALIGNED_RENDERING.value,
        }
    )

    def __init__(self, renderer: DocumentRenderer | None = None) -> None:
        self._renderer = renderer or DocumentRenderer()
        self._target_version = 1

    def save(self, document: DocumentModel, target: Path) -> None:
        self._target_version = 2 if target.suffix.lower() == ".psb" else 1
        patch_source = self._can_patch_source_document(document)
        preserve_source_preview = patch_source and self._source_preview_is_current(document)
        if patch_source:
            psd = PSDImage(deepcopy(document.psd.source_record))
            self._patch_source_tree(psd, document)
        else:
            psd = self._build_document(document)

        self._write_merged_preview(
            psd,
            document,
            preserve_existing=preserve_source_preview,
        )
        # `psd-tools` otherwise composites the document again during save.
        # Its optional compositor is unavailable in the base install and does
        # not reproduce every Photoshop effect. We already wrote one preview.
        psd._updated = False
        psd.save(target, encoding="utf-8")

    def _can_patch_source_document(self, document: DocumentModel) -> bool:
        metadata = document.psd
        if metadata is None or metadata.source_record is None:
            return False
        if metadata.version != self._target_version:
            return False
        if len(document.layers) != metadata.source_leaf_count:
            return False
        if len(document.psd_groups) != metadata.source_group_count:
            return False
        indexes = [layer.psd.source_flat_index for layer in document.layers]
        if indexes != list(reversed(range(metadata.source_leaf_count))):
            return False
        if any(not layer.psd.source_tree_path for layer in document.layers):
            return False
        if any(not group.source_tree_path for group in document.psd_groups):
            return False
        # Replacing a 16/32-bit source channel from QImage would silently lower
        # precision. Keep the high-bit source path only while pixels are raw.
        if metadata.depth > 8 and any(
            not self._source_pixels_unchanged(layer) for layer in document.layers
        ):
            return False
        return True

    def _patch_source_tree(self, psd: PSDImage, document: DocumentModel) -> None:
        for group_model in document.psd_groups:
            target = self._tree_item(psd, group_model.source_tree_path)
            if isinstance(target, Group):
                self._patch_group(target, group_model)

        # Paths remain stable because a changed layer is replaced at the same
        # parent index.
        for model in sorted(document.layers, key=lambda layer: len(layer.psd.source_tree_path)):
            target = self._tree_item(psd, model.psd.source_tree_path)
            if self._source_pixels_unchanged(model):
                psd_layer = target
            else:
                parent = target.parent
                if parent is None:
                    continue
                index = parent.index(target)
                parent.remove(target)
                psd_layer = self._create_pixel_layer(parent, model)
                parent.remove(psd_layer)
                parent.insert(index, psd_layer)
            self._patch_layer(psd_layer, model)

    def _build_document(self, document: DocumentModel) -> PSDImage:
        mode, depth = self._document_storage_format(document)
        psd = PSDImage.new(
            mode,
            (document.canvas_width, document.canvas_height),
            0,
            depth=depth,
        )
        if self._target_version == 2:
            # Set before creating layer channels: PSB RLE row lengths use a
            # different width from PSD.
            psd._record.header.version = 2
        self._copy_document_resources(psd, document)

        created_groups: dict[str, Group] = {}
        placed_layers: set[str] = set()
        placed_groups: set[str] = set()
        self._append_source_order(
            psd,
            document,
            None,
            (),
            created_groups,
            placed_layers,
            placed_groups,
        )

        # Newly-authored or explicitly reparented layers do not have a valid
        # source slot. Keep their editor order while retaining every original
        # item's exact source interleaving above.
        for model in reversed(document.layers):
            if model.id in placed_layers:
                continue
            parent = self._ensure_group_path(psd, model.group_path, created_groups)
            self._append_layer(parent, document, model)
            placed_layers.add(model.id)

        # New/reparented empty folders have no source slot, but must still be
        # emitted. Source-backed empty folders were already inserted in their
        # exact position by _append_source_order().
        by_id = {group.id: group for group in document.psd_groups}
        for group_model in document.psd_groups:
            if group_model.id in placed_groups or group_model.id in created_groups:
                continue
            path: list[PsdGroup] = []
            cursor: PsdGroup | None = group_model
            while cursor is not None:
                path.append(cursor)
                cursor = by_id.get(cursor.parent_id) if cursor.parent_id else None
            self._ensure_group_path(psd, tuple(reversed(path)), created_groups)
        return psd

    def _document_storage_format(self, document: DocumentModel) -> tuple[str, int]:
        metadata = document.psd
        source_record = metadata.source_record if metadata is not None else None
        source_header = getattr(source_record, "header", None)
        if metadata is None or source_header is None or metadata.depth not in (8, 16, 32):
            return "RGBA", 8

        color_mode = str(metadata.color_mode).upper()
        base_modes = {
            "GRAYSCALE": ("L", 1),
            "RGB": ("RGB", 3),
            "CMYK": ("CMYK", 4),
            "LAB": ("LAB", 3),
        }
        mode_info = base_modes.get(color_mode)
        if mode_info is None:
            return "RGBA", 8
        mode, color_channels = mode_info
        channel_count = int(getattr(source_header, "channels", color_channels))
        if channel_count == color_channels + 1:
            mode += "A"
        elif channel_count != color_channels:
            # PSD can contain multiple spot/alpha channels, which Pillow mode
            # strings cannot express. Falling back avoids creating a header
            # whose channel count disagrees with its merged image payload.
            return "RGBA", 8
        return mode, int(metadata.depth)

    def _append_source_order(
        self,
        parent,
        document: DocumentModel,
        parent_group_id: str | None,
        parent_source_path: tuple[int, ...],
        created_groups: dict[str, Group],
        placed_layers: set[str],
        placed_groups: set[str],
    ) -> None:
        """Append source-backed direct children in their original tree order.

        ``DocumentModel.layers`` is intentionally flat/top-first, so it cannot
        by itself express an empty folder between two leaves. Source tree paths
        can, and remain valid even when a layer must be pixelized for export.
        """

        entries: list[tuple[int, int, object]] = []

        for group_model in document.psd_groups:
            if group_model.parent_id != parent_group_id:
                continue
            path = group_model.source_tree_path
            if not path or path[:-1] != parent_source_path:
                continue
            entries.append((int(path[-1]), 0, group_model))

        source_layers: list[LayerModel] = []
        source_slots: list[int] = []
        for model in document.layers:
            actual_parent_id = model.group_path[-1].id if model.group_path else None
            if actual_parent_id != parent_group_id:
                continue
            path = model.psd.source_tree_path
            if not path or path[:-1] != parent_source_path:
                continue
            source_layers.append(model)
            source_slots.append(int(path[-1]))

        # The editor list is top-first, while PSD siblings are bottom-first.
        # Reassign the current leaf order to the original leaf slots so layer
        # reordering is honored without moving interleaved empty groups.
        source_layer_ids = {model.id for model in source_layers}
        current_bottom_first = [
            model
            for model in reversed(document.layers)
            if model.id in source_layer_ids
        ]
        for slot, model in zip(sorted(source_slots), current_bottom_first, strict=True):
            entries.append((slot, 1, model))

        # A valid PSD tree has unique sibling indices. The secondary key only
        # makes malformed/hand-built metadata deterministic.
        for _index, entry_kind, entry in sorted(entries, key=lambda item: item[:2]):
            if entry_kind == 0:
                group_model = entry
                if not isinstance(group_model, PsdGroup):
                    continue
                group = self._clone_or_create_group(parent, group_model)
                created_groups[group_model.id] = group
                placed_groups.add(group_model.id)
                self._append_source_order(
                    group,
                    document,
                    group_model.id,
                    group_model.source_tree_path,
                    created_groups,
                    placed_layers,
                    placed_groups,
                )
            else:
                model = entry
                if not isinstance(model, LayerModel):
                    continue
                self._append_layer(parent, document, model)
                placed_layers.add(model.id)

    def _append_layer(self, parent, document: DocumentModel, model: LayerModel):
        if self._can_clone_source_layer(document, model):
            psd_layer = self._clone_source_layer(parent, model)
        else:
            psd_layer = self._create_pixel_layer(parent, model)
        self._patch_layer(psd_layer, model)
        return psd_layer

    def _copy_document_resources(self, psd: PSDImage, document: DocumentModel) -> None:
        metadata = document.psd
        if metadata is None:
            return
        record = psd._record
        source_header = getattr(metadata.source_record, "header", None)
        same_color_mode = bool(
            source_header is not None
            and getattr(source_header, "color_mode", None)
            == getattr(record.header, "color_mode", None)
        )
        if metadata.image_resources is not None:
            record.image_resources = deepcopy(metadata.image_resources)
            if not same_color_mode:
                record.image_resources.pop(Resource.ICC_PROFILE, None)
        if metadata.color_mode_data is not None and same_color_mode:
            record.color_mode_data = deepcopy(metadata.color_mode_data)
        layer_and_mask = record.layer_and_mask_information
        if metadata.global_layer_mask_info is not None:
            layer_and_mask.global_layer_mask_info = deepcopy(metadata.global_layer_mask_info)
        if metadata.global_tagged_blocks is not None:
            layer_and_mask.tagged_blocks = deepcopy(metadata.global_tagged_blocks)
        if metadata.compatibility_mode is not None:
            psd.compatibility_mode = metadata.compatibility_mode

    def _ensure_group_path(
        self,
        psd: PSDImage,
        path: tuple[PsdGroup, ...],
        created: dict[str, Group],
    ):
        parent = psd
        for model in path:
            group = created.get(model.id)
            if group is None:
                group = self._clone_or_create_group(parent, model)
                created[model.id] = group
            parent = group
        return parent

    def _clone_or_create_group(self, parent, model: PsdGroup) -> Group:
        if (
            model.source_record is not None
            and model.source_channels is not None
            and model.source_bounding_record is not None
            and model.source_bounding_channels is not None
        ):
            group = Group(parent, deepcopy(model.source_record), deepcopy(model.source_channels))
            group._set_bounding_records(
                deepcopy(model.source_bounding_record),
                deepcopy(model.source_bounding_channels),
            )
            parent.append(group)
        else:
            group = Group.new(parent, model.name, model.open_folder)
        self._patch_group(group, model)
        return group

    def _patch_group(self, group: Group, model: PsdGroup) -> None:
        group.name = model.name
        group.visible = bool(model.visible)
        group.opacity = _opacity_byte(model.opacity)
        group.fill_opacity = _opacity_byte(model.fill_opacity)
        group.blend_mode = encode_blend_mode(model.blend_mode, BlendMode.PASS_THROUGH)
        if bool(group.clipping) != bool(model.clipping):
            group.clipping = bool(model.clipping)
        group.open_folder = bool(model.open_folder)

    def _can_clone_source_layer(self, document: DocumentModel, model: LayerModel) -> bool:
        metadata = document.psd
        return bool(
            metadata is not None
            and self._source_storage_matches_build(document)
            and metadata.version == self._target_version
            and model.psd.source_layer_class is not None
            and model.psd.source_record is not None
            and model.psd.source_channels is not None
            and self._source_pixels_unchanged(model)
        )

    def _source_storage_matches_build(self, document: DocumentModel) -> bool:
        metadata = document.psd
        source_record = metadata.source_record if metadata is not None else None
        header = getattr(source_record, "header", None)
        if metadata is None or header is None:
            return False
        mode, target_depth = self._document_storage_format(document)
        mode_to_color = {
            "L": "GRAYSCALE",
            "LA": "GRAYSCALE",
            "RGB": "RGB",
            "RGBA": "RGB",
            "CMYK": "CMYK",
            "CMYKA": "CMYK",
            "LAB": "LAB",
            "LABA": "LAB",
        }
        base_channels = {"GRAYSCALE": 1, "RGB": 3, "CMYK": 4, "LAB": 3}
        target_color = mode_to_color.get(mode)
        if target_color is None:
            return False
        target_channels = base_channels[target_color] + int(mode.endswith("A"))
        source_color = str(getattr(header.color_mode, "name", metadata.color_mode)).upper()
        return bool(
            source_color == target_color
            and int(getattr(header, "channels", -1)) == target_channels
            and int(getattr(header, "depth", -1)) == target_depth
        )

    def _clone_source_layer(self, parent, model: LayerModel):
        layer_class = model.psd.source_layer_class
        psd_layer = layer_class(
            parent,
            deepcopy(model.psd.source_record),
            deepcopy(model.psd.source_channels),
        )
        parent.append(psd_layer)
        return psd_layer

    def _source_pixels_unchanged(self, model: LayerModel) -> bool:
        source_transform = model.psd.source_transform
        current_transform = (
            model.transform.center_x,
            model.transform.center_y,
            model.transform.width,
            model.transform.height,
            model.transform.rotation_degrees,
        )
        if source_transform is None or any(
            abs(float(left) - float(right)) > 1e-6
            for left, right in zip(source_transform, current_transform, strict=True)
        ):
            return False
        if model.kind == "text" and model.text is not None:
            return bool(
                model.psd.source_text_signature
                and text_model_digest(model.text) == model.psd.source_text_signature
            )
        return bool(
            model.psd.source_image_digest
            and qimage_digest(model.image) == model.psd.source_image_digest
        )

    def _source_preview_is_current(self, document: DocumentModel) -> bool:
        """Whether the cloned source merged image still describes the model.

        This is deliberately conservative. Preserving an untouched preview is
        both faster and more faithful for Photoshop features PicsForge cannot
        render; as soon as a preview-affecting property differs, a fresh merged
        image is mandatory to avoid stale thumbnails.
        """

        metadata = document.psd
        if metadata is None or metadata.source_image_data is None:
            return False
        for model in document.layers:
            source = model.psd.source_record
            if source is None or not self._source_pixels_unchanged(model):
                return False
            if not self._basic_layer_rendering_matches_source(model, source):
                return False
            current_mask_settings = _mask_settings(model.mask) if model.mask is not None else ()
            current_mask_digest = (
                qimage_digest(model.mask.image) if model.mask is not None else ""
            )
            if current_mask_settings != model.psd.source_mask_settings:
                return False
            if current_mask_digest != model.psd.source_mask_digest:
                return False
            if not self._styles_match_source(model.styles):
                return False

        for group in document.psd_groups:
            source = group.source_record
            if source is None:
                return False
            if bool(getattr(source.flags, "visible", True)) != bool(group.visible):
                return False
            if int(getattr(source, "opacity", 255)) != _opacity_byte(group.opacity):
                return False
            if _source_fill_opacity(source) != _opacity_byte(group.fill_opacity):
                return False
            if getattr(source, "blend_mode", None) != encode_blend_mode(
                group.blend_mode,
                BlendMode.PASS_THROUGH,
            ):
                return False
            if bool(getattr(source, "clipping", False)) != bool(group.clipping):
                return False
        return True

    def _basic_layer_rendering_matches_source(self, model: LayerModel, source) -> bool:
        if bool(getattr(source.flags, "visible", True)) != bool(model.visible):
            return False
        if int(getattr(source, "opacity", 255)) != _opacity_byte(model.opacity):
            return False
        if _source_fill_opacity(source) != _opacity_byte(model.fill_opacity):
            return False
        if getattr(source, "blend_mode", None) != encode_blend_mode(model.blend_mode):
            return False
        return bool(getattr(source, "clipping", False)) == bool(model.clipping)

    def _styles_match_source(self, collection: LayerStyleCollection) -> bool:
        root = collection.psd_descriptor
        if root is None:
            return not collection.styles
        if not isinstance(root, Descriptor):
            return False
        if bool(_descriptor_value(root.get(b"masterFXSwitch"), True)) != bool(
            collection.visible
        ):
            return False
        try:
            source_scale = float(_descriptor_value(root.get(Key.Scale.value), 100.0))
        except (TypeError, ValueError):
            return False
        if abs(source_scale - float(collection.scale_percent)) > 1e-6:
            return False

        source_count = 0
        for value in root.values():
            values = value if isinstance(value, DescriptorList) else (value,)
            source_count += sum(
                isinstance(effect, Descriptor)
                and bytes(effect.classID) in self._SUPPORTED_EFFECT_CLASSES
                for effect in values
            )
        if source_count != len(collection.styles):
            return False
        return all(
            style.psd_descriptor is not None
            and style.psd_original_enabled is not None
            and bool(style.enabled) == bool(style.psd_original_enabled)
            and style.settings == style.psd_original_settings
            for style in collection.styles
        )

    def _create_pixel_layer(self, parent, model: LayerModel):
        pil_image, left, top = self._source_pixels_for_export(model, parent._psd)
        psd_layer = PixelLayer.frompil(
            pil_image,
            parent,
            name=model.name,
            top=top,
            left=left,
        )
        self._promote_implicit_alpha_mask(psd_layer, pil_image)
        self._upconvert_pixel_channels(psd_layer)
        # frompil's Pascal name is encoding-limited; the setter adds `luni`.
        psd_layer.name = model.name
        self._copy_safe_pixel_metadata(psd_layer, model)
        return psd_layer

    def _promote_implicit_alpha_mask(self, psd_layer, source_image) -> None:
        """Keep layer transparency distinct from an editable user mask.

        psd-tools represents RGBA input as a user mask whenever the document
        merged mode itself has no alpha band (for example RGB, CMYK or Lab).
        Photoshop layers still have a native -1 transparency channel. Promote
        that automatically-created channel so a real imported user mask can
        coexist with it and `_patch_mask` does not delete source alpha.
        """

        if "A" not in source_image.getbands() or "A" in psd_layer._psd.pil_mode:
            return
        if source_image.getchannel("A").getextrema() == (255, 255):
            # The temporary all-white mask can be reused by `_patch_mask` or
            # removed there; it is not meaningful layer transparency.
            return
        record = psd_layer._record
        user_index = next(
            (
                index
                for index, info in enumerate(record.channel_info)
                if info.id == ChannelID.USER_LAYER_MASK
            ),
            None,
        )
        if user_index is None:
            return
        transparency_index = next(
            (
                index
                for index, info in enumerate(record.channel_info)
                if info.id == ChannelID.TRANSPARENCY_MASK
            ),
            None,
        )
        if transparency_index is None:
            record.channel_info[user_index].id = ChannelID.TRANSPARENCY_MASK
        else:
            # _build_layer_record_and_channels creates an opaque -1 channel
            # for RGB/CMYK/Lab input. Replace it with the alpha data that
            # frompil temporarily stored as -2.
            record.channel_info[transparency_index].length = record.channel_info[
                user_index
            ].length
            psd_layer._channels[transparency_index] = psd_layer._channels[user_index]
            record.channel_info.pop(user_index)
            psd_layer._channels.pop(user_index)
        record.mask_data = None
        if hasattr(psd_layer, "_mask"):
            delattr(psd_layer, "_mask")
        psd_layer._psd._mark_updated()

    def _upconvert_pixel_channels(self, psd_layer) -> None:
        depth = int(psd_layer._psd.depth)
        if depth == 8:
            return
        width = int(psd_layer.width)
        height = int(psd_layer.height)
        version = int(psd_layer._psd._record.header.version)
        for channel_info, channel_data in zip(
            psd_layer._record.channel_info,
            psd_layer._channels,
            strict=True,
        ):
            raw_8bit = channel_data.get_data(width, height, 8, version)
            raw_target = _encode_preview_channel(raw_8bit, depth)
            compressed_length = channel_data.set_data(
                raw_target,
                width,
                height,
                depth,
                version,
            )
            channel_info.length = compressed_length + 2

    def _copy_safe_pixel_metadata(self, psd_layer, model: LayerModel) -> None:
        source = model.psd.source_record
        if source is None:
            return

        # Blend-if ranges and the transparency lock remain meaningful on a
        # raster replacement. Other LayerRecord fields describe pixel bounds,
        # channels, masks or the old semantic payload and must come from the
        # freshly-created PixelLayer instead.
        source_ranges = getattr(source, "blending_ranges", None)
        if source_ranges is not None:
            psd_layer._record.blending_ranges = deepcopy(source_ranges)
        source_flags = getattr(source, "flags", None)
        if source_flags is not None:
            psd_layer._record.flags.transparency_protected = bool(
                getattr(source_flags, "transparency_protected", False)
            )

        source_blocks = getattr(source, "tagged_blocks", None)
        target_blocks = getattr(psd_layer, "tagged_blocks", None)
        if source_blocks is None or target_blocks is None:
            return
        for key in self._SAFE_PIXEL_TAGS:
            if key in source_blocks:
                target_blocks[key] = deepcopy(source_blocks[key])

    def _source_pixels_for_export(self, model: LayerModel, psd: PSDImage):
        direct = (
            model.kind != "text"
            and abs(model.transform.rotation_degrees) < 1e-9
            and abs(abs(model.transform.width) - model.image.width()) < 1e-6
            and abs(abs(model.transform.height) - model.image.height()) < 1e-6
            and model.transform.width >= 0
            and model.transform.height >= 0
        )
        if direct:
            left = round(model.transform.center_x - model.image.width() / 2.0)
            top = round(model.transform.center_y - model.image.height() / 2.0)
            return qimage_to_pil(model.image), left, top

        plain = replace(
            model,
            opacity=1.0,
            fill_opacity=1.0,
            blend_mode="normal",
            mask=None,
            styles=LayerStyleCollection(),
        )
        canvas = self._renderer.render_layer_canvas(
            DocumentModel(
                path=None,
                canvas_width=psd.width,
                canvas_height=psd.height,
                format_name="PSD",
                layers=[plain],
            ),
            plain,
        )
        return self._cropped_layer_image(qimage_to_pil(canvas))

    def _patch_layer(self, psd_layer, model: LayerModel) -> None:
        psd_layer.name = model.name
        psd_layer.visible = bool(model.visible)
        psd_layer.opacity = _opacity_byte(model.opacity)
        psd_layer.fill_opacity = _opacity_byte(model.fill_opacity)
        psd_layer.blend_mode = encode_blend_mode(model.blend_mode)
        psd_layer.clipping = bool(model.clipping)

        if model.styles.psd_descriptor is not None or model.styles.styles:
            encode_layer_styles(psd_layer, model.styles)
        self._patch_mask(psd_layer, model)
        write_private_metadata(psd_layer, model)

    def _patch_mask(self, psd_layer, model: LayerModel) -> None:
        mask = model.mask
        has_native_mask = bool(getattr(psd_layer, "has_mask", lambda: False)())
        if mask is None:
            if has_native_mask:
                psd_layer.remove_mask()
            return
        if not mask.has_user_mask or mask.image.isNull():
            return

        changed_pixels = qimage_digest(mask.image) != model.psd.source_mask_digest
        changed_settings = _mask_settings(mask) != model.psd.source_mask_settings
        if has_native_mask and not changed_pixels and not changed_settings:
            return
        pil_mask = qimage_to_pil_mask(mask.image)
        if has_native_mask:
            native_mask = psd_layer.mask
            if changed_pixels and native_mask is not None:
                native_mask = psd_layer.update_mask(
                    pil_mask,
                    top=int(mask.offset_y),
                    left=int(mask.offset_x),
                )
        else:
            native_mask = psd_layer.create_mask(
                pil_mask,
                top=int(mask.offset_y),
                left=int(mask.offset_x),
            )
        if native_mask is None:
            return

        data = native_mask.data
        data.top = int(mask.offset_y)
        data.left = int(mask.offset_x)
        data.bottom = data.top + pil_mask.height
        data.right = data.left + pil_mask.width
        data.background_color = max(0, min(255, int(mask.background_color)))
        data.flags.mask_disabled = bool(mask.disabled)
        data.flags.invert_mask = bool(mask.invert)
        data.flags.pos_relative_to_layer = bool(mask.relative_to_layer)
        data.parameters = MaskParameters(
            user_mask_density=_density_byte(mask.user_density),
            user_mask_feather=max(0.0, float(mask.user_feather)),
            vector_mask_density=(
                _density_byte(mask.vector_density) if mask.has_vector_mask else None
            ),
            vector_mask_feather=(
                max(0.0, float(mask.vector_feather)) if mask.has_vector_mask else None
            ),
        )
        data.flags.parameters_applied = any(
            value is not None
            for value in (
                data.parameters.user_mask_density,
                data.parameters.user_mask_feather,
                data.parameters.vector_mask_density,
                data.parameters.vector_mask_feather,
            )
        )
        psd_layer._psd._mark_updated()

    def _write_merged_preview(
        self,
        psd: PSDImage,
        document: DocumentModel,
        *,
        preserve_existing: bool = False,
    ) -> None:
        if preserve_existing:
            return
        # A blank merged image is not a valid performance fallback: consumers
        # that do not render PSD layer stacks (file browsers, previews, some
        # importers) would show an empty document. Large/new documents are
        # therefore rendered too. High-bit pass-through documents get channel
        # bytes in their actual header depth rather than accidental 8-bit data.
        composite = self._renderer.render_composite(document)
        rgba_image = qimage_to_pil(composite)
        pil_image = rgba_image.convert(psd.pil_mode)
        if pil_image.mode == "CMYK":
            # PSD stores CMYK channel values inverted relative to Pillow;
            # psd-tools applies the inverse operation again while reading.
            from PIL import ImageChops

            pil_image = ImageChops.invert(pil_image)
        split_channels = list(pil_image.split())
        expected_channels = int(psd._record.header.channels)
        if len(split_channels) + 1 == expected_channels:
            # Pillow exposes CMYKA/LABA documents as CMYK/LAB. Preserve the
            # document alpha channel explicitly instead of emitting an image
            # data section shorter than its PSD header declares.
            split_channels.append(rgba_image.getchannel("A"))
        if len(split_channels) != expected_channels:
            raise ValueError(
                "PSD preview channel count does not match the document header: "
                f"{len(split_channels)} != {expected_channels}"
            )
        channels = [
            _encode_preview_channel(channel.tobytes(), psd.depth)
            for channel in split_channels
        ]
        psd._record.image_data.set_data(
            channels,
            psd._record.header,
        )

    def _tree_item(self, root, path: tuple[int, ...]):
        item = root
        for index in path:
            item = item[index]
        return item

    def _cropped_layer_image(self, pil_image):
        from PIL import Image

        bbox = pil_image.getbbox()
        if bbox is None:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0, 0
        left, top, _right, _bottom = bbox
        return pil_image.crop(bbox), left, top


def _opacity_byte(value: object) -> int:
    try:
        return max(0, min(255, round(float(value) * 255.0)))
    except (TypeError, ValueError):
        return 255


def _density_byte(value: object) -> int:
    try:
        return max(0, min(255, round(float(value) * 255.0 / 100.0)))
    except (TypeError, ValueError):
        return 255


def _source_fill_opacity(source_record) -> int:
    blocks = getattr(source_record, "tagged_blocks", None)
    if blocks is None:
        return 255
    try:
        return int(blocks.get_data(Tag.BLEND_FILL_OPACITY, 255))
    except (TypeError, ValueError):
        return 255


def _descriptor_value(value: object, default: object) -> object:
    if value is None:
        return default
    return getattr(value, "value", value)


def _encode_preview_channel(data: bytes, depth: int) -> bytes:
    """Encode one rendered 8-bit channel for the PSD header's bit depth."""

    if depth == 8:
        return data
    if depth == 16:
        # 8 -> 16 full-range expansion: value * 257 has the same byte twice,
        # and PSD stores 16-bit channels in big-endian order.
        expanded = bytearray(len(data) * 2)
        expanded[0::2] = data
        expanded[1::2] = data
        return bytes(expanded)
    if depth == 32:
        # Photoshop's 32-bit channels are big-endian IEEE floats in [0, 1].
        expanded = array("f", (value / 255.0 for value in data))
        if sys.byteorder == "little":
            expanded.byteswap()
        return expanded.tobytes()
    if depth == 1:
        # Bitmap-mode data already arrives bit-packed from Pillow.
        return data
    raise ValueError(f"Unsupported PSD preview depth: {depth}")


def _mask_settings(mask: PsdLayerMask) -> tuple[object, ...]:
    return (
        mask.offset_x,
        mask.offset_y,
        mask.background_color,
        mask.disabled,
        mask.invert,
        mask.relative_to_layer,
        mask.user_density,
        mask.user_feather,
        mask.vector_density,
        mask.vector_feather,
        mask.has_user_mask,
        mask.has_vector_mask,
    )
