from __future__ import annotations

import os
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from psd_tools.constants import Tag
from psd_tools.psd.tagged_blocks import TaggedBlock
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.services.psd_exporter import PsdExporter
from my_manga_tool.services.psd_loader import PsdLoader

from psd_fixture_factory import generated_styled_psd_bytes


_APP = QApplication.instance() or QApplication([])


class PixelizedSourceMetadataTests(unittest.TestCase):
    def test_pixel_replacement_keeps_only_safe_source_metadata(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.psd"
            source.write_bytes(generated_styled_psd_bytes())
            document = PsdLoader().load(source)

        model = document.layers[0]
        source_record = model.psd.source_record
        self.assertIsNotNone(source_record)
        assert source_record is not None
        source_record.flags.transparency_protected = True

        # These tags are deliberately malformed payloads. They must never be
        # copied to the replacement PixelLayer, where they would falsely make
        # it a type/smart-object/vector layer.
        semantic_tags = (
            Tag.TYPE_TOOL_OBJECT_SETTING,
            Tag.SMART_OBJECT_LAYER_DATA1,
            Tag.PLACED_LAYER2,
            Tag.VECTOR_MASK_SETTING1,
        )
        for tag in semantic_tags:
            source_record.tagged_blocks[tag.value] = TaggedBlock(
                key=tag.value,
                data=b"semantic payload",
            )

        # Rotation forces rasterization even though the source layer itself is
        # otherwise still available for cloning.
        model.transform.rotation_degrees = 9.0
        rebuilt = PsdExporter()._build_document(document)
        replacement = rebuilt[0]

        self.assertEqual("pixel", replacement.kind)
        self.assertIn(Tag.SHEET_COLOR_SETTING, replacement.tagged_blocks)
        self.assertIn(Tag.PROTECTED_SETTING, replacement.tagged_blocks)
        self.assertTrue(replacement._record.flags.transparency_protected)
        self.assertEqual(
            source_record.blending_ranges,
            replacement._record.blending_ranges,
        )
        for tag in semantic_tags:
            self.assertNotIn(tag, replacement.tagged_blocks)


class MergedPreviewIntegrityTests(unittest.TestCase):
    def test_source_preview_is_reused_only_while_visual_state_is_unchanged(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.psd"
            source.write_bytes(generated_styled_psd_bytes())
            document = PsdLoader().load(source)

        exporter = PsdExporter()
        self.assertTrue(exporter._source_preview_is_current(document))
        document.layers[0].opacity = 0.25
        self.assertFalse(exporter._source_preview_is_current(document))

    def test_preview_is_rendered_above_cap_and_encoded_at_16_bit(self) -> None:
        image = QImage(2, 1, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(255, 0, 0, 255))
        layer = LayerModel.from_image("red", image)
        document = DocumentModel(None, 2, 1, "PSD", [layer])
        psd = PSDImage.new("RGBA", (2, 1), (0, 0, 0, 0), depth=16)

        exporter = PsdExporter()
        exporter._MAX_PREVIEW_PIXELS = 0
        exporter._write_merged_preview(psd, document)

        channels = psd._record.image_data.get_data(psd._record.header)
        self.assertEqual(4, len(channels))
        self.assertEqual(b"\xff\xff\xff\xff", channels[0])
        self.assertEqual(b"\x00\x00\x00\x00", channels[1])
        self.assertEqual(b"\x00\x00\x00\x00", channels[2])
        self.assertEqual(b"\xff\xff\xff\xff", channels[3])

    def test_preview_channels_use_big_endian_float_for_32_bit(self) -> None:
        image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(128, 64, 0, 255))
        layer = LayerModel.from_image("color", image)
        document = DocumentModel(None, 1, 1, "PSD", [layer])
        psd = PSDImage.new("RGBA", (1, 1), (0, 0, 0, 0), depth=32)

        PsdExporter()._write_merged_preview(psd, document)
        channels = psd._record.image_data.get_data(psd._record.header)

        self.assertAlmostEqual(128.0 / 255.0, struct.unpack(">f", channels[0])[0])
        self.assertAlmostEqual(64.0 / 255.0, struct.unpack(">f", channels[1])[0])
        self.assertAlmostEqual(0.0, struct.unpack(">f", channels[2])[0])
        self.assertAlmostEqual(1.0, struct.unpack(">f", channels[3])[0])


class EmptyGroupOrderingTests(unittest.TestCase):
    def test_rebuild_preserves_empty_group_interleaving_recursively(self) -> None:
        with TemporaryDirectory() as directory:
            source_path = Path(directory) / "empty-groups.psd"
            source = PSDImage.new("RGBA", (20, 14), (0, 0, 0, 0))
            _append_pixel(source, "bottom")
            Group.new(source, "empty-between")
            _append_pixel(source, "middle")
            container = Group.new(source, "container")
            Group.new(container, "nested-empty-bottom")
            _append_pixel(container, "nested-pixel")
            Group.new(container, "nested-empty-top")
            _append_pixel(source, "top")
            source.save(source_path, encoding="utf-8")

            native = PSDImage.open(source_path, encoding="utf-8")
            expected = _tree_signature(native)
            document = PsdLoader().load(source_path)
            rebuilt = PsdExporter()._build_document(document)

        self.assertEqual(expected, _tree_signature(rebuilt))

    def test_reordered_16_bit_layers_keep_exact_raw_channels(self) -> None:
        with TemporaryDirectory() as directory:
            source_path = Path(directory) / "source-16.psd"
            target_path = Path(directory) / "reordered-16.psd"
            source = PSDImage.new("RGBA", (8, 6), (0, 0, 0, 0), depth=16)
            bottom = _append_pixel(source, "bottom-16")
            top = _append_pixel(source, "top-16")
            _set_16bit_layer_channels(bottom, 0x1234)
            _set_16bit_layer_channels(top, 0xABCD)
            source._updated = False
            source.save(source_path, encoding="utf-8")

            native_source = PSDImage.open(source_path, encoding="utf-8")
            expected_channels = {
                layer.name: _raw_layer_channels(layer, 16) for layer in native_source
            }
            document = PsdLoader().load(source_path)
            document.layers.reverse()
            PsdExporter().save(document, target_path)
            reopened = PSDImage.open(target_path, encoding="utf-8")

        self.assertEqual(16, reopened.depth)
        self.assertEqual(["top-16", "bottom-16"], [layer.name for layer in reopened])
        for layer in reopened:
            self.assertEqual(expected_channels[layer.name], _raw_layer_channels(layer, 16))


def _append_pixel(parent, name: str) -> PixelLayer:
    layer = PixelLayer.frompil(
        Image.new("RGBA", (3, 2), (80, 120, 160, 255)),
        parent,
        name=name,
        top=1,
        left=2,
    )
    parent.append(layer)
    return layer


def _tree_signature(parent) -> list[tuple[str, str, object]]:
    signature: list[tuple[str, str, object]] = []
    for item in parent:
        children = _tree_signature(item) if item.is_group() else None
        signature.append((item.kind, item.name, children))
    return signature


def _set_16bit_layer_channels(layer: PixelLayer, color_value: int) -> None:
    width, height = layer.size
    version = layer._psd._record.header.version
    pixel_count = width * height
    values = (0xFFFF, color_value, color_value // 2, 0x0101)
    for info, channel, value in zip(
        layer._record.channel_info,
        layer._channels,
        values,
        strict=True,
    ):
        raw = int(value).to_bytes(2, "big") * pixel_count
        info.length = channel.set_data(raw, width, height, 16, version) + 2


def _raw_layer_channels(layer, depth: int) -> tuple[bytes, ...]:
    return tuple(
        channel.get_data(layer.width, layer.height, depth, layer._psd._record.header.version)
        for channel in layer._channels
    )


if __name__ == "__main__":
    unittest.main()
