from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from psd_tools import PSDImage
from psd_tools.constants import Tag
from psd_tools.psd.descriptor import Descriptor
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.layer import LayerModel
from my_manga_tool.models.layer_style import (
    LayerStyle,
    LayerStyleCollection,
    LayerStyleKind,
)
from my_manga_tool.models.psd import PsdLayerMask
from my_manga_tool.models.save_options import SaveOptions
from my_manga_tool.models.text import (
    OpenTypeFeatures,
    TextAlignment,
    TextAntiAliasMode,
    TextDirection,
    TextGeometry,
    TextLayoutEngineKind,
    TextLayoutPreferences,
    TextStyle,
)
from my_manga_tool.services.document_renderer import DocumentRenderer
from my_manga_tool.services.document_saver import DocumentSaver
from my_manga_tool.services.psd_loader import PsdLoader
from my_manga_tool.services.psd_private_metadata import read_private_metadata
from my_manga_tool.services.text_engine import TextEngine


_APP = QApplication.instance() or QApplication([])


class NewPicsForgeTextPsdRoundTripTests(unittest.TestCase):
    def test_raster_psd_layer_recovers_editable_text_from_private_shmd_metadata(self) -> None:
        text_style = TextStyle(
            font_family="DejaVu Sans",
            font_path=Path("C:/PicsForge-test-fonts/custom-font.otf"),
            font_style="Bold Italic",
            font_size=27.5,
            color=QColor(12, 34, 56, 199),
            tracking=123.5,
            leading=41.25,
            vertical_scale=87.5,
            horizontal_scale=112.25,
            baseline_shift=-3.75,
            bold=True,
            italic=True,
            underline=True,
            strikeout=True,
            capitalization="small_caps",
            script="subscript",
            anti_alias=TextAntiAliasMode.STRONG,
        )
        geometry = TextGeometry(
            QRectF(0.0, 0.0, 156.0, 78.0),
            alignment=TextAlignment.JUSTIFY,
            direction=TextDirection.RIGHT_TO_LEFT,
            padding=6.5,
            indent_left=9.25,
            indent_right=4.5,
            first_line_indent=7.75,
            space_before=3.25,
            space_after=8.5,
            paragraph_mode="justify_right",
        )
        layout = TextLayoutPreferences(
            engine=TextLayoutEngineKind.LEGACY_REGIONAL,
            language="uk-UA",
            hyphenation=True,
            kerning_mode="numeric",
            kerning_value=37.5,
            features=OpenTypeFeatures(
                ligatures=False,
                kerning=False,
                contextual_alternates=False,
            ),
        )
        layer = TextEngine().create_text_layer(
            "Привіт, 漫画!\nEditable text",
            QRectF(17.0, 23.0, 156.0, 78.0),
            style=text_style,
            layout=layout,
            geometry=geometry,
            name="Редагований текст",
        )
        layer.transform.center_x = 95.25
        layer.transform.center_y = 64.75
        layer.transform.width = 151.5
        layer.transform.height = 74.25
        layer.transform.rotation_degrees = 17.5
        document = DocumentModel(None, 220, 140, "PSD", [layer])

        with TemporaryDirectory() as directory:
            target = DocumentSaver().save_as(
                document,
                SaveOptions(Path(directory) / "new-text.psd", "PSD", 100),
            )
            native = PSDImage.open(target, encoding="utf-8")
            self.assertEqual(1, len(native))
            native_layer = native[0]

            # PicsForge currently rasterizes newly-authored text for broad PSD
            # compatibility, but the shmd block must keep the full editor model.
            self.assertEqual("pixel", native_layer.kind)
            self.assertIn(Tag.METADATA_SETTING, native_layer.tagged_blocks)
            payload = read_private_metadata(native_layer)
            self.assertIsNotNone(payload)
            assert payload is not None
            self.assertEqual("text", payload["kind"])
            self.assertEqual("Привіт, 漫画!\nEditable text", payload["text"]["content"])

            reloaded = PsdLoader().load(target)

        self.assertEqual(1, len(reloaded.layers))
        restored = reloaded.layers[0]
        self.assertEqual("text", restored.kind)
        self.assertIsNotNone(restored.text)
        assert restored.text is not None
        self.assertEqual("Привіт, 漫画!\nEditable text", restored.text.content.text)
        self.assertEqual(0, restored.text.content.revision)

        restored_style = restored.text.style
        self.assertEqual(text_style.font_family, restored_style.font_family)
        self.assertEqual(text_style.font_path, restored_style.font_path)
        self.assertEqual(text_style.font_style, restored_style.font_style)
        self.assertAlmostEqual(text_style.font_size, restored_style.font_size)
        self.assertEqual(text_style.color.rgba(), restored_style.color.rgba())
        self.assertAlmostEqual(text_style.tracking, restored_style.tracking)
        self.assertAlmostEqual(text_style.leading, restored_style.leading)
        self.assertAlmostEqual(text_style.vertical_scale, restored_style.vertical_scale)
        self.assertAlmostEqual(text_style.horizontal_scale, restored_style.horizontal_scale)
        self.assertAlmostEqual(text_style.baseline_shift, restored_style.baseline_shift)
        self.assertTrue(restored_style.bold)
        self.assertTrue(restored_style.italic)
        self.assertTrue(restored_style.underline)
        self.assertTrue(restored_style.strikeout)
        self.assertEqual("small_caps", restored_style.capitalization)
        self.assertEqual("subscript", restored_style.script)
        self.assertEqual(TextAntiAliasMode.STRONG, restored_style.anti_alias)

        restored_geometry = restored.text.geometry
        self.assertEqual(QRectF(0.0, 0.0, 156.0, 78.0), restored_geometry.box)
        self.assertEqual(TextAlignment.JUSTIFY, restored_geometry.alignment)
        self.assertEqual(TextDirection.RIGHT_TO_LEFT, restored_geometry.direction)
        self.assertAlmostEqual(6.5, restored_geometry.padding)
        self.assertAlmostEqual(9.25, restored_geometry.indent_left)
        self.assertAlmostEqual(4.5, restored_geometry.indent_right)
        self.assertAlmostEqual(7.75, restored_geometry.first_line_indent)
        self.assertAlmostEqual(3.25, restored_geometry.space_before)
        self.assertAlmostEqual(8.5, restored_geometry.space_after)
        self.assertEqual("justify_right", restored_geometry.paragraph_mode)

        restored_layout = restored.text.layout
        self.assertEqual(TextLayoutEngineKind.LEGACY_REGIONAL, restored_layout.engine)
        self.assertEqual("uk-UA", restored_layout.language)
        self.assertTrue(restored_layout.hyphenation)
        self.assertEqual("numeric", restored_layout.kerning_mode)
        self.assertAlmostEqual(37.5, restored_layout.kerning_value)
        self.assertFalse(restored_layout.features.ligatures)
        self.assertFalse(restored_layout.features.kerning)
        self.assertFalse(restored_layout.features.contextual_alternates)

        self.assertAlmostEqual(95.25, restored.transform.center_x)
        self.assertAlmostEqual(64.75, restored.transform.center_y)
        self.assertAlmostEqual(151.5, restored.transform.width)
        self.assertAlmostEqual(74.25, restored.transform.height)
        self.assertAlmostEqual(17.5, restored.transform.rotation_degrees)


class NewPicsForgeStylePsdRoundTripTests(unittest.TestCase):
    def test_new_pixel_styles_are_native_lfx2_and_reimport_as_editable_styles(self) -> None:
        image = QImage(12, 9, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(42, 90, 180, 230))
        layer = LayerModel.from_image("Styled pixel", image, left=7, top=5)
        layer.styles = LayerStyleCollection(
            visible=True,
            scale_percent=86.0,
            styles=[
                LayerStyle(
                    kind=LayerStyleKind.STROKE,
                    enabled=True,
                    settings={
                        "opacity": 73.0,
                        "blend_mode": "multiply",
                        "size": 6.0,
                        "position": "outside",
                        "fill_type": "solid",
                        "color": "#123456",
                        "overprint": True,
                    },
                ),
                LayerStyle(
                    kind=LayerStyleKind.COLOR_OVERLAY,
                    enabled=True,
                    settings={
                        "opacity": 61.0,
                        "blend_mode": "screen",
                        "color": "#c04070",
                    },
                ),
            ],
        )
        document = DocumentModel(None, 40, 30, "PSD", [layer])

        with TemporaryDirectory() as directory:
            target = DocumentSaver().save_as(
                document,
                SaveOptions(Path(directory) / "new-styles.psd", "PSD", 100),
            )
            native = PSDImage.open(target, encoding="utf-8")
            native_layer = native[0]

            self.assertIn(
                Tag.OBJECT_BASED_EFFECTS_LAYER_INFO,
                native_layer.tagged_blocks,
            )
            descriptor = native_layer.tagged_blocks.get_data(
                Tag.OBJECT_BASED_EFFECTS_LAYER_INFO
            )
            self.assertIsInstance(descriptor, Descriptor)
            self.assertEqual(86.0, native_layer.effects.scale)
            self.assertEqual(
                ["Stroke", "ColorOverlay"],
                [effect.name for effect in native_layer.effects],
            )
            native_stroke = next(
                effect for effect in native_layer.effects if effect.name == "Stroke"
            )
            self.assertEqual(6.0, native_stroke.size)
            self.assertEqual(b"OutF", native_stroke.position)

            reloaded = PsdLoader().load(target)

        restored = reloaded.layers[0]
        self.assertEqual(
            [LayerStyleKind.STROKE, LayerStyleKind.COLOR_OVERLAY],
            [style.kind for style in restored.styles.styles],
        )
        self.assertAlmostEqual(86.0, restored.styles.scale_percent)

        stroke = restored.styles.by_kind(LayerStyleKind.STROKE)[0]
        self.assertTrue(stroke.enabled)
        self.assertEqual("multiply", stroke.settings["blend_mode"])
        self.assertAlmostEqual(73.0, stroke.settings["opacity"])
        self.assertAlmostEqual(6.0, stroke.settings["size"])
        self.assertEqual("outside", stroke.settings["position"])
        self.assertEqual("solid", stroke.settings["fill_type"])
        self.assertEqual("#123456", stroke.settings["color"])
        self.assertTrue(stroke.settings["overprint"])

        overlay = restored.styles.by_kind(LayerStyleKind.COLOR_OVERLAY)[0]
        self.assertTrue(overlay.enabled)
        self.assertEqual("screen", overlay.settings["blend_mode"])
        self.assertAlmostEqual(61.0, overlay.settings["opacity"])
        self.assertEqual("#c04070", overlay.settings["color"])


class PsdMaskAndClippingRenderTests(unittest.TestCase):
    def test_masked_clipping_layer_keeps_rendering_semantics_after_psd_roundtrip(self) -> None:
        base_image = QImage(6, 6, QImage.Format.Format_ARGB32_Premultiplied)
        base_image.fill(QColor("#d03020"))
        base = LayerModel.from_image("Clipping base", base_image, left=2, top=2)

        clipped_image = QImage(6, 6, QImage.Format.Format_ARGB32_Premultiplied)
        clipped_image.fill(QColor("#2050d0"))
        clipped = LayerModel.from_image("Clipped color", clipped_image, left=2, top=2)
        clipped.clipping = True

        mask_image = QImage(6, 6, QImage.Format.Format_ARGB32_Premultiplied)
        mask_image.fill(Qt.GlobalColor.transparent)
        for y in range(3):
            for x in range(6):
                mask_image.setPixelColor(x, y, QColor("#ffffff"))
        clipped.mask = PsdLayerMask(
            image=mask_image,
            offset_x=2,
            offset_y=2,
            background_color=0,
        )

        document = DocumentModel(None, 10, 10, "PSD", [clipped, base])
        before = DocumentRenderer().render_composite(document)
        self._assert_masked_clipping_samples(before)

        with TemporaryDirectory() as directory:
            target = DocumentSaver().save_as(
                document,
                SaveOptions(Path(directory) / "mask-and-clipping.psd", "PSD", 100),
            )
            native = PSDImage.open(target, encoding="utf-8")
            native_clipped = native[1]
            self.assertTrue(native_clipped.clipping)
            self.assertTrue(native_clipped.has_mask())
            self.assertEqual((2, 2, 8, 8), tuple(native_clipped.mask.bbox))

            reloaded = PsdLoader().load(target)

        self.assertEqual(["Clipped color", "Clipping base"], [x.name for x in reloaded.layers])
        self.assertTrue(reloaded.layers[0].clipping)
        self.assertIsNotNone(reloaded.layers[0].mask)
        after = DocumentRenderer().render_composite(reloaded)
        self._assert_masked_clipping_samples(after)

    def _assert_masked_clipping_samples(self, image: QImage) -> None:
        self.assertEqual(QColor("#2050d0").rgb(), image.pixelColor(3, 3).rgb())
        self.assertEqual(QColor("#d03020").rgb(), image.pixelColor(3, 6).rgb())
        self.assertEqual(QColor("#ffffff").rgb(), image.pixelColor(8, 3).rgb())


if __name__ == "__main__":
    unittest.main()
