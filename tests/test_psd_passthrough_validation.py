from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer
from psd_tools.constants import Tag
from psd_tools.psd.descriptor import DescriptorBlock, String
from psd_tools.psd.tagged_blocks import TaggedBlock
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.services.psd_exporter import PsdExporter
from my_manga_tool.services.psd_loader import PsdLoader


_APP = QApplication.instance() or QApplication([])
_UNKNOWN_TAG = b"pFzz"
_UNKNOWN_PAYLOAD = b"PicsForge opaque payload"


class HighBitPassthroughTests(unittest.TestCase):
    def test_untouched_16_bit_channels_survive_two_open_save_cycles(self) -> None:
        expected_channels = {
            -1: bytes.fromhex("abcd11112222333344445555"),
            0: bytes.fromhex("12340102030405060708090a"),
            1: bytes.fromhex("5678102030405060708090a0"),
            2: bytes.fromhex("9abc135724686421aaaa0001"),
        }
        unicode_name = "\u041f\u0440\u0438\u0445\u043e\u0432\u0430\u043d\u0438\u0439 \u6f2b\u753b"

        with TemporaryDirectory() as directory:
            source_path = Path(directory) / "source-16.psd"
            first_path = Path(directory) / "first-16.psd"
            second_path = Path(directory) / "second-16.psd"
            _write_16_bit_fixture(
                source_path,
                expected_channels,
                unicode_name,
            )

            source = PSDImage.open(source_path, encoding="utf-8")
            expected_preview = source._record.image_data.get_data(source._record.header)
            self.assertEqual(expected_channels, _layer_channels(source, source[0]))

            document = PsdLoader().load(source_path)
            self.assertEqual(16, document.psd.depth)
            self.assertEqual(unicode_name, document.layers[0].name)
            self.assertFalse(document.layers[0].visible)
            PsdExporter().save(document, first_path)

            first = PSDImage.open(first_path, encoding="utf-8")
            self._assert_high_bit_result(
                first,
                expected_channels,
                expected_preview,
                unicode_name,
            )

            reopened = PsdLoader().load(first_path)
            PsdExporter().save(reopened, second_path)
            second = PSDImage.open(second_path, encoding="utf-8")
            self._assert_high_bit_result(
                second,
                expected_channels,
                expected_preview,
                unicode_name,
            )

    def _assert_high_bit_result(
        self,
        psd: PSDImage,
        expected_channels: dict[int, bytes],
        expected_preview: list[bytes],
        unicode_name: str,
    ) -> None:
        self.assertEqual(1, psd._record.header.version)
        self.assertEqual(16, psd.depth)
        self.assertEqual(unicode_name, psd[0].name)
        self.assertFalse(psd[0].visible)
        self.assertEqual(expected_channels, _layer_channels(psd, psd[0]))
        self.assertEqual(
            expected_preview,
            psd._record.image_data.get_data(psd._record.header),
        )
        self.assertEqual(_UNKNOWN_PAYLOAD, psd[0].tagged_blocks[_UNKNOWN_TAG].data)


class PsbRoundtripTests(unittest.TestCase):
    def test_new_psb_and_reexport_keep_version_unicode_visibility_and_pixels(self) -> None:
        unicode_name = "\u041f\u0421\u0411 \u30ec\u30a4\u30e4\u30fc"
        image = QImage(3, 2, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(17, 63, 129, 255))
        layer = LayerModel.from_image(unicode_name, image, visible=False)
        document = DocumentModel(None, 5, 4, "PSB", [layer])

        with TemporaryDirectory() as directory:
            first_path = Path(directory) / "first.psb"
            second_path = Path(directory) / "second.psb"
            PsdExporter().save(document, first_path)
            self.assertEqual(b"8BPS\x00\x02", first_path.read_bytes()[:6])

            first = PSDImage.open(first_path, encoding="utf-8")
            self._assert_psb_result(first, unicode_name)

            reopened = PsdLoader().load(first_path)
            self.assertEqual(2, reopened.psd.version)
            self.assertEqual("PSB", reopened.format_name)
            PsdExporter().save(reopened, second_path)
            self.assertEqual(b"8BPS\x00\x02", second_path.read_bytes()[:6])

            second = PSDImage.open(second_path, encoding="utf-8")
            self._assert_psb_result(second, unicode_name)

    def _assert_psb_result(self, psd: PSDImage, unicode_name: str) -> None:
        self.assertEqual(2, psd._record.header.version)
        self.assertEqual(unicode_name, psd[0].name)
        self.assertFalse(psd[0].visible)
        self.assertEqual((17, 63, 129, 255), psd[0].topil().getpixel((0, 0)))


class SemanticLayerPassthroughTests(unittest.TestCase):
    def test_type_shape_and_unknown_tags_survive_two_open_save_cycles(self) -> None:
        unicode_text = "\u041f\u0440\u0438\u0432\u0456\u0442\r\u4e16\u754c"

        with TemporaryDirectory() as directory:
            source_path = Path(directory) / "semantic-source.psd"
            first_path = Path(directory) / "semantic-first.psd"
            second_path = Path(directory) / "semantic-second.psd"
            _write_semantic_fixture(source_path, unicode_text)

            source = PSDImage.open(source_path, encoding="utf-8")
            expected_type = _tag_bytes(source[0], Tag.TYPE_TOOL_OBJECT_SETTING)
            expected_shape = _tag_bytes(source[1], Tag.VECTOR_MASK_SETTING1)
            self._assert_semantic_result(
                source,
                expected_type,
                expected_shape,
                unicode_text,
            )

            document = PsdLoader().load(source_path)
            self.assertEqual(
                {"type", "shape", "pixel"},
                {layer.psd.source_kind for layer in document.layers},
            )
            PsdExporter().save(document, first_path)
            first = PSDImage.open(first_path, encoding="utf-8")
            self._assert_semantic_result(
                first,
                expected_type,
                expected_shape,
                unicode_text,
            )

            reopened = PsdLoader().load(first_path)
            PsdExporter().save(reopened, second_path)
            second = PSDImage.open(second_path, encoding="utf-8")
            self._assert_semantic_result(
                second,
                expected_type,
                expected_shape,
                unicode_text,
            )

    def _assert_semantic_result(
        self,
        psd: PSDImage,
        expected_type: bytes,
        expected_shape: bytes,
        unicode_text: str,
    ) -> None:
        self.assertEqual(["type", "shape", "pixel"], [layer.kind for layer in psd])
        self.assertEqual(unicode_text, psd[0].text)
        self.assertEqual(expected_type, _tag_bytes(psd[0], Tag.TYPE_TOOL_OBJECT_SETTING))
        self.assertEqual(expected_shape, _tag_bytes(psd[1], Tag.VECTOR_MASK_SETTING1))
        self.assertEqual(_UNKNOWN_PAYLOAD, psd[2].tagged_blocks[_UNKNOWN_TAG].data)


def _write_16_bit_fixture(
    target: Path,
    channels: dict[int, bytes],
    unicode_name: str,
) -> None:
    psd = PSDImage.new("RGBA", (8, 6), (0, 0, 0, 0), depth=16)
    # psd-tools initializes ``PSDImage.new(..., depth=16)`` with an 8-bit
    # merged-image payload. Supply valid 16-bit preview channels so the
    # fixture itself is standards-consistent before testing pass-through.
    preview_plane = b"\x00\x00" * (psd.width * psd.height)
    psd._record.image_data.set_data([preview_plane] * 4, psd._record.header)
    layer = PixelLayer.frompil(
        Image.new("RGBA", (3, 2), (12, 34, 56, 78)),
        psd,
        name="high-bit",
        top=1,
        left=2,
    )
    psd.append(layer)
    layer.name = unicode_name
    layer.visible = False
    layer.tagged_blocks[_UNKNOWN_TAG] = TaggedBlock(
        key=_UNKNOWN_TAG,
        data=_UNKNOWN_PAYLOAD,
    )
    for info, channel in zip(layer._record.channel_info, layer._channels, strict=True):
        channel.set_data(
            channels[int(info.id)],
            layer.width,
            layer.height,
            16,
            1,
        )
        info.length = channel._length
    # Keep the explicitly supplied high-bit merged channels. The optional
    # psd-tools compositor otherwise regenerates them as 8-bit data on save.
    psd._updated = False
    psd.save(target, encoding="utf-8")


def _write_semantic_fixture(target: Path, unicode_text: str) -> None:
    psd = PSDImage.new("RGBA", (12, 8), (0, 0, 0, 0))

    type_layer = PixelLayer.frompil(
        Image.new("RGBA", (3, 2), (30, 40, 50, 255)),
        psd,
        name="Editable type",
    )
    psd.append(type_layer)
    type_layer.tagged_blocks.set_data(
        Tag.TYPE_TOOL_OBJECT_SETTING,
        version=1,
        transform=(1.0, 0.0, 0.0, 1.0, 2.0, 1.0),
        text_version=50,
        text_data=DescriptorBlock(
            name="Text",
            classID=b"TxLr",
            items={b"Txt ": String(unicode_text)},
        ),
        warp_version=1,
        warp=DescriptorBlock(name="Warp", classID=b"warp", items={}),
        left=0,
        top=0,
        right=3,
        bottom=2,
    )

    shape_layer = PixelLayer.frompil(
        Image.new("RGBA", (4, 3), (100, 50, 20, 255)),
        psd,
        name="Vector shape",
        left=4,
        top=2,
    )
    psd.append(shape_layer)
    shape_layer.tagged_blocks.set_data(
        Tag.VECTOR_MASK_SETTING1,
        version=3,
        flags=5,
        path=None,
    )
    shape_layer._record.flags.pixel_data_irrelevant = True

    unknown_layer = PixelLayer.frompil(
        Image.new("RGBA", (2, 2), (1, 2, 3, 255)),
        psd,
        name="Opaque metadata",
    )
    psd.append(unknown_layer)
    unknown_layer.tagged_blocks[_UNKNOWN_TAG] = TaggedBlock(
        key=_UNKNOWN_TAG,
        data=_UNKNOWN_PAYLOAD,
    )
    psd.save(target, encoding="utf-8")


def _layer_channels(psd: PSDImage, layer) -> dict[int, bytes]:
    return {
        int(info.id): channel.get_data(
            layer.width,
            layer.height,
            psd.depth,
            psd._record.header.version,
        )
        for info, channel in zip(layer._record.channel_info, layer._channels, strict=True)
    }


def _tag_bytes(layer, tag: Tag) -> bytes:
    return layer.tagged_blocks[tag].data.tobytes()


if __name__ == "__main__":
    unittest.main()
