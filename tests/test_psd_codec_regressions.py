from __future__ import annotations

from io import BytesIO
import unittest

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from psd_tools import PSDImage
from psd_tools.constants import ChannelID, Tag
from psd_tools.psd.descriptor import Bool, Descriptor, Enumerated, Integer, String
from psd_tools.terminology import Enum, Key, Type

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.layer_style import LayerStyleKind
from my_manga_tool.models.gradient import GradientValue
from my_manga_tool.models.psd import PsdDocumentMetadata
from my_manga_tool.services.document_renderer import DocumentRenderer
from my_manga_tool.services.psd_exporter import PsdExporter
from my_manga_tool.services.psd_effect_codec import (
    decode_layer_styles,
    encode_layer_styles,
)
from my_manga_tool.services.psd_metadata_codec import qimage_digest
from my_manga_tool.utils.qt_image import qimage_to_pil

from tests.psd_fixture_factory import generated_styled_psd_bytes


class PsdCodecRegressionTests(unittest.TestCase):
    def test_gradient_center_outside_layer_is_not_clamped(self) -> None:
        value = GradientValue.from_dict({"center_x": 140.0, "center_y": -25.0})
        self.assertEqual(140.0, value.to_dict()["center_x"])
        self.assertEqual(-25.0, value.to_dict()["center_y"])

    def test_unsupported_effect_participates_in_num_modifying_fx(self) -> None:
        psd = PSDImage.open(
            BytesIO(generated_styled_psd_bytes(duplicate_stroke=True)),
            encoding="utf-8",
        )
        layer = psd[0]
        root = layer.tagged_blocks.get_data(Tag.OBJECT_BASED_EFFECTS_LAYER_INFO)
        root[b"IrSh"] = Descriptor(
            name="Unsupported inner shadow",
            classID=b"IrSh",
            items={Key.Enabled.value: Bool(True)},
        )
        root[b"numModifyingFX"] = Integer(999)

        encode_layer_styles(layer, decode_layer_styles(layer))

        merged = layer.tagged_blocks.get_data(Tag.OBJECT_BASED_EFFECTS_LAYER_INFO)
        self.assertIn(b"IrSh", merged)
        self.assertEqual(8, merged[b"numModifyingFX"].value)

    def test_edited_gradient_center_updates_native_psd_offset(self) -> None:
        psd = PSDImage.open(
            BytesIO(generated_styled_psd_bytes()),
            encoding="utf-8",
        )
        layer = psd[0]
        styles = decode_layer_styles(layer)
        overlay = styles.by_kind(LayerStyleKind.GRADIENT_OVERLAY)[0]
        gradient = dict(overlay.settings["gradient"])
        gradient["center_x"] = 72.0
        gradient["center_y"] = 31.0
        overlay.settings["gradient"] = gradient

        encode_layer_styles(layer, styles)

        merged = layer.tagged_blocks.get_data(Tag.OBJECT_BASED_EFFECTS_LAYER_INFO)
        native = merged[b"GrFl"][Key.Offset.value]
        self.assertEqual(22.0, native[Key.Horizontal.value].value)
        self.assertEqual(-19.0, native[Key.Vertical.value].value)

    def test_spatial_gradient_edit_preserves_raw_gradient_payload_and_type(self) -> None:
        psd = PSDImage.open(
            BytesIO(generated_styled_psd_bytes()),
            encoding="utf-8",
        )
        layer = psd[0]
        root = layer.tagged_blocks.get_data(Tag.OBJECT_BASED_EFFECTS_LAYER_INFO)
        native_overlay = root[b"GrFl"]
        native_overlay[Key.Type.value] = Enumerated(
            Type.GradientType.value,
            Enum.Reflected.value,
        )
        native_overlay[Key.Gradient.value][b"pfGradientUnknown"] = String("keep")
        styles = decode_layer_styles(layer)
        overlay = styles.by_kind(LayerStyleKind.GRADIENT_OVERLAY)[0]
        gradient = dict(overlay.settings["gradient"])
        gradient["angle"] = float(gradient["angle"]) + 12.0
        overlay.settings["gradient"] = gradient

        encode_layer_styles(layer, styles)

        merged = layer.tagged_blocks.get_data(Tag.OBJECT_BASED_EFFECTS_LAYER_INFO)
        encoded = merged[b"GrFl"]
        self.assertEqual("keep", encoded[Key.Gradient.value][b"pfGradientUnknown"].value)
        self.assertEqual(Enum.Reflected.value, encoded[Key.Type.value].enum)

    def test_hidden_clipping_base_hides_visible_clipped_layer(self) -> None:
        base_image = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
        base_image.fill(QColor("#e03020"))
        base = LayerModel.from_image("Hidden base", base_image, left=0, top=0)
        base.visible = False

        clipped_image = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
        clipped_image.fill(QColor("#2050e0"))
        clipped = LayerModel.from_image("Visible clip", clipped_image, left=0, top=0)
        clipped.clipping = True

        document = DocumentModel(None, 4, 4, "PSD", [clipped, base])
        result = DocumentRenderer().render_composite(document)

        self.assertEqual(QColor("#ffffff").rgb(), result.pixelColor(2, 2).rgb())

    def test_qimage_to_pil_keeps_rgba_without_png_roundtrip(self) -> None:
        image = QImage(3, 2, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        image.setPixelColor(0, 0, QColor(12, 34, 56, 78))
        image.setPixelColor(2, 1, QColor(210, 190, 170, 150))

        converted = qimage_to_pil(image)

        self.assertEqual(image.pixelColor(0, 0).getRgb(), converted.getpixel((0, 0)))
        self.assertEqual(image.pixelColor(2, 1).getRgb(), converted.getpixel((2, 1)))
        first_digest = qimage_digest(image)
        image.setPixelColor(1, 1, QColor(1, 2, 3, 4))
        self.assertNotEqual(first_digest, qimage_digest(image))

    def test_rgb_rebuild_keeps_pixel_alpha_as_transparency_not_user_mask(self) -> None:
        source = PSDImage.new("RGB", (2, 2), 0)
        image = QImage(2, 2, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(20, 40, 60, 90))
        layer = LayerModel.from_image("alpha", image)
        document = DocumentModel(
            None,
            2,
            2,
            "PSD",
            [layer],
            psd=PsdDocumentMetadata(
                depth=8,
                version=1,
                color_mode="RGB",
                source_record=source._record,
            ),
        )

        rebuilt = PsdExporter()._build_document(document)
        native = rebuilt[0]
        channel_ids = [info.id for info in native._record.channel_info]

        self.assertIn(ChannelID.TRANSPARENCY_MASK, channel_ids)
        self.assertNotIn(ChannelID.USER_LAYER_MASK, channel_ids)
        self.assertFalse(native.has_mask())
        self.assertEqual(image.pixelColor(0, 0).alpha(), native.topil().getpixel((0, 0))[3])

    def test_cmyk_and_lab_preview_with_alpha_match_header_channel_count(self) -> None:
        image = QImage(2, 1, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(120, 80, 40, 160))
        document = DocumentModel(
            None,
            2,
            1,
            "PSD",
            [LayerModel.from_image("color", image)],
        )
        for mode in ("CMYKA", "LABA"):
            with self.subTest(mode=mode):
                native = PSDImage.new(mode, (2, 1), 0, depth=16)
                PsdExporter()._write_merged_preview(native, document)
                channels = native._record.image_data.get_data(native._record.header)
                self.assertEqual(native._record.header.channels, len(channels))
                self.assertTrue(all(len(channel) == 4 for channel in channels))
                if mode == "CMYKA":
                    expected = qimage_to_pil(
                        DocumentRenderer().render_composite(document)
                    ).convert("CMYK").getpixel((0, 0))
                    self.assertEqual(expected, native.topil().getpixel((0, 0)))


if __name__ == "__main__":
    unittest.main()
