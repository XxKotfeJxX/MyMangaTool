from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from ..models.document import DocumentModel
from ..models.layer import LayerModel
from ..models.psd import PsdDocumentMetadata, PsdGroup, PsdLayerMetadata
from ..utils.qt_image import pil_to_qimage
from .exceptions import ImageLoadError
from .psd_effect_codec import decode_layer_styles
from .psd_metadata_codec import (
    decode_blend_mode,
    decode_layer_mask,
    decode_text_layer,
    qimage_digest,
)
from .psd_private_metadata import (
    apply_private_metadata,
    read_private_metadata,
    text_model_digest,
)


class PsdLoader:
    # UTF-8 first keeps files previously written by PicsForge readable. A
    # normal Photoshop PSD carries `luni`, so its Unicode name is unaffected.
    # For legacy Pascal names, cp1251 must be attempted before MacRoman: the
    # latter accepts every byte sequence and would otherwise silently turn a
    # Cyrillic name into mojibake instead of allowing the fallback to run.
    _ENCODINGS = ("utf-8", "cp1251", "macroman", None)

    def load(self, path: Path) -> DocumentModel:
        try:
            from psd_tools import PSDImage
        except ImportError as exc:
            raise ImageLoadError(
                "Для PSD/PSB потрібен psd-tools. Встанови залежності з requirements.txt."
            ) from exc

        try:
            psd = self._open_with_encoding_fallback(PSDImage, path)
        except Exception as exc:  # psd-tools raises several format-specific errors.
            raise ImageLoadError(f"Не вдалося прочитати документ Photoshop: {exc}") from exc

        layers, groups = self._extract_layers(psd)
        if not layers:
            fallback = self._document_composite(psd)
            if fallback is None:
                fallback = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
                fallback.fill(Qt.GlobalColor.transparent)
            layers = [LayerModel.from_image("Композиція", fallback)]

        metadata = self._document_metadata(psd)
        metadata.source_leaf_count = len(layers)
        metadata.source_group_count = len(groups)
        color_mode = metadata.color_mode
        return DocumentModel(
            path=path,
            canvas_width=int(getattr(psd, "width", 1)),
            canvas_height=int(getattr(psd, "height", 1)),
            format_name=path.suffix.upper().lstrip("."),
            layers=layers,
            color_mode=color_mode,
            selected_layer_id=layers[0].id if layers else None,
            psd_groups=groups,
            psd=metadata,
        )

    def _open_with_encoding_fallback(self, psd_image_class, path: Path):
        last_error: Exception | None = None
        for encoding in self._ENCODINGS:
            try:
                if encoding is None:
                    return psd_image_class.open(path)
                return psd_image_class.open(path, encoding=encoding)
            except (UnicodeError, LookupError) as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        return psd_image_class.open(path)

    def _extract_layers(self, psd) -> tuple[list[LayerModel], list[PsdGroup]]:
        layers: list[LayerModel] = []
        groups: list[PsdGroup] = []

        source_flat_index = 0

        def walk(
            items,
            group_path: tuple[PsdGroup, ...] = (),
            tree_path: tuple[int, ...] = (),
        ) -> None:
            nonlocal source_flat_index
            try:
                iterable = list(items)
            except TypeError:
                return
            for order_index, item in enumerate(iterable):
                if self._is_group(item):
                    group = self._group_metadata(
                        item,
                        group_path,
                        order_index,
                        tree_path + (order_index,),
                    )
                    groups.append(group)
                    walk(item, group_path + (group,), tree_path + (order_index,))
                    continue

                layer = self._decode_layer(
                    item,
                    group_path,
                    order_index,
                    tree_path + (order_index,),
                    source_flat_index,
                )
                if layer is not None:
                    layers.append(layer)
                    source_flat_index += 1

        walk(psd)
        # psd-tools stores/iterates bottom-to-top. PicsForge's layer panel is
        # Photoshop-like top-first.
        return list(reversed(layers)), groups

    def _decode_layer(
        self,
        item,
        group_path: tuple[PsdGroup, ...],
        order_index: int,
        tree_path: tuple[int, ...],
        source_flat_index: int,
    ) -> LayerModel | None:
        name = str(getattr(item, "name", "Шар") or "Шар")
        layer_image, fallback_preview = self._layer_image(item)
        if layer_image is None or layer_image.isNull():
            layer_image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
            layer_image.fill(Qt.GlobalColor.transparent)
            fallback_preview = True

        left, top = self._layer_offset(item)
        opacity = _byte_fraction(getattr(item, "opacity", 255))
        fill_opacity = _byte_fraction(getattr(item, "fill_opacity", 255))
        source_kind = str(getattr(item, "kind", "pixel") or "pixel")
        mask = decode_layer_mask(item)
        text = decode_text_layer(item, layer_image) if source_kind == "type" else None
        kind = "text" if text is not None else "pixel"

        source_transform = (
            left + layer_image.width() / 2.0,
            top + layer_image.height() / 2.0,
            float(layer_image.width()),
            float(layer_image.height()),
            0.0,
        )
        source_id = getattr(item, "layer_id", -1)
        try:
            source_id = int(source_id)
        except (TypeError, ValueError):
            source_id = -1
        psd_metadata = PsdLayerMetadata(
            source_kind=source_kind,
            source_layer_id=source_id,
            order_index=order_index,
            pixels_are_fallback_preview=fallback_preview,
            raw_tagged_blocks=getattr(item, "tagged_blocks", None),
            source_layer_class=type(item),
            source_record=getattr(item, "_record", None),
            source_channels=getattr(item, "_channels", None),
            source_image_digest=qimage_digest(layer_image),
            source_mask_digest=qimage_digest(mask.image) if mask is not None else "",
            source_mask_settings=_mask_settings(mask),
            source_text=text.content.text if text is not None else None,
            source_transform=source_transform,
            source_tree_path=tree_path,
            source_flat_index=source_flat_index,
        )
        layer = LayerModel.from_image(
            name=name,
            image=layer_image,
            left=left,
            top=top,
            # Use the layer's own eye state. Parent visibility is retained on
            # PsdGroup instead of destructively folding it into every child.
            visible=bool(getattr(item, "visible", True)),
            opacity=opacity,
            kind=kind,
            depth=len(group_path),
            blend_mode=decode_blend_mode(getattr(item, "blend_mode", None)),
            fill_opacity=fill_opacity,
            clipping=bool(getattr(item, "clipping", False)),
            mask=mask,
            group_path=group_path,
            psd=psd_metadata,
        )
        layer.text = text
        layer.styles = decode_layer_styles(item)
        apply_private_metadata(layer, read_private_metadata(item))
        if layer.text is not None:
            layer.psd.source_text = layer.text.content.text
            layer.psd.source_text_signature = text_model_digest(layer.text)
        layer.psd.source_transform = (
            layer.transform.center_x,
            layer.transform.center_y,
            layer.transform.width,
            layer.transform.height,
            layer.transform.rotation_degrees,
        )
        return layer

    def _group_metadata(
        self,
        item,
        group_path: tuple[PsdGroup, ...],
        order_index: int,
        tree_path: tuple[int, ...],
    ) -> PsdGroup:
        try:
            open_folder = bool(item.open_folder)
        except Exception:
            open_folder = True
        return PsdGroup(
            name=str(getattr(item, "name", "Група") or "Група"),
            parent_id=group_path[-1].id if group_path else None,
            order_index=order_index,
            visible=bool(getattr(item, "visible", True)),
            opacity=_byte_fraction(getattr(item, "opacity", 255)),
            fill_opacity=_byte_fraction(getattr(item, "fill_opacity", 255)),
            blend_mode=decode_blend_mode(getattr(item, "blend_mode", None), "pass_through"),
            clipping=bool(getattr(item, "clipping", False)),
            open_folder=open_folder,
            raw_tagged_blocks=getattr(item, "tagged_blocks", None),
            source_record=getattr(item, "_record", None),
            source_channels=getattr(item, "_channels", None),
            source_bounding_record=getattr(item, "_bounding_record", None),
            source_bounding_channels=getattr(item, "_bounding_channels", None),
            source_tree_path=tree_path,
        )

    def _layer_image(self, item) -> tuple[QImage | None, bool]:
        # topil() returns unmodified layer channels: no layer opacity, masks,
        # clipping stack or layer effects are baked into the stored pixels.
        try:
            pil_image = item.topil()
        except Exception:
            pil_image = None
        if pil_image is not None:
            return pil_to_qimage(pil_image), False

        # Adjustment/fill/vector-only layers may not own pixel channels. Keep
        # a raster preview for PicsForge while their source record/channels are
        # retained for opaque pass-through on export.
        try:
            pil_image = item.composite()
        except Exception:
            pil_image = None
        if pil_image is None:
            return None, True
        return pil_to_qimage(pil_image), True

    def _document_composite(self, psd) -> QImage | None:
        try:
            image = psd.composite()
        except Exception:
            image = None
        return pil_to_qimage(image) if image is not None else None

    def _layer_offset(self, item) -> tuple[int, int]:
        left = getattr(item, "left", None)
        top = getattr(item, "top", None)
        if left is not None and top is not None:
            return int(left), int(top)
        bbox = getattr(item, "bbox", None)
        if bbox is None:
            return 0, 0
        try:
            return int(bbox[0]), int(bbox[1])
        except (TypeError, IndexError):
            return int(getattr(bbox, "x1", 0)), int(getattr(bbox, "y1", 0))

    def _document_metadata(self, psd) -> PsdDocumentMetadata:
        record = getattr(psd, "_record", None)
        header = getattr(record, "header", None)
        color_mode = getattr(getattr(psd, "color_mode", None), "name", None)
        if not color_mode:
            color_mode = getattr(getattr(header, "color_mode", None), "name", "RGB")
        layer_and_mask = getattr(record, "layer_and_mask_information", None)
        return PsdDocumentMetadata(
            depth=int(getattr(header, "depth", 8)),
            version=int(getattr(header, "version", 1)),
            color_mode=str(color_mode),
            compatibility_mode=getattr(psd, "compatibility_mode", None),
            image_resources=getattr(record, "image_resources", None),
            color_mode_data=getattr(record, "color_mode_data", None),
            global_layer_mask_info=getattr(layer_and_mask, "global_layer_mask_info", None),
            global_tagged_blocks=getattr(layer_and_mask, "tagged_blocks", None),
            source_image_data=getattr(record, "image_data", None),
            source_record=record,
        )

    def _is_group(self, item) -> bool:
        method = getattr(item, "is_group", None)
        try:
            return bool(method()) if callable(method) else False
        except Exception:
            return False


def _byte_fraction(value: object) -> float:
    try:
        return max(0.0, min(1.0, float(value) / 255.0))
    except (TypeError, ValueError):
        return 1.0


def _mask_settings(mask) -> tuple[object, ...]:
    if mask is None:
        return ()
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
