from __future__ import annotations

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from psd_tools import PSDImage
from psd_tools.constants import BlendMode, ProtectedFlags, SheetColorType, Tag
from psd_tools.psd.descriptor import List as DescriptorList
from psd_tools.terminology import Key

from my_manga_tool.models.layer_style import LayerStyleKind
from my_manga_tool.models.save_options import SaveOptions
from my_manga_tool.services.document_saver import DocumentSaver
from my_manga_tool.services.psd_loader import PsdLoader

from tests.psd_fixture_factory import (
    EFFECT_SCALE_PERCENT,
    generated_group_mask_psd_bytes,
    generated_styled_psd_bytes,
)


EXPECTED_KINDS = (
    LayerStyleKind.STROKE,
    LayerStyleKind.STROKE,
    LayerStyleKind.COLOR_OVERLAY,
    LayerStyleKind.GRADIENT_OVERLAY,
    LayerStyleKind.OUTER_GLOW,
    LayerStyleKind.INNER_GLOW,
    LayerStyleKind.DROP_SHADOW,
)


class GeneratedPsdFixtureTests(unittest.TestCase):
    """Prove that fixtures exercise native PSD data after a real save/open."""

    def test_psd_tools_can_generate_every_supported_effect_and_duplicates(self) -> None:
        data = generated_styled_psd_bytes(duplicate_stroke=True)
        psd = PSDImage.open(BytesIO(data), encoding="utf-8")
        layer = psd[0]

        self.assertEqual("Стилізований 漫画 layer", layer.name)
        self.assertEqual((8, 6, 21, 17), tuple(layer.bbox))
        self.assertEqual(173, layer.opacity)
        self.assertEqual(121, layer.fill_opacity)
        self.assertEqual(BlendMode.MULTIPLY, layer.blend_mode)
        self.assertTrue(layer.clipping)
        self.assertEqual(SheetColorType.MAGENTA, layer.sheet_color)
        self.assertEqual(
            int(ProtectedFlags.TRANSPARENCY | ProtectedFlags.POSITION),
            layer.locks.value,
        )
        self.assertFalse(layer.effects.enabled)
        self.assertEqual(EFFECT_SCALE_PERCENT, layer.effects.scale)
        self.assertEqual(
            [
                "Stroke",
                "Stroke",
                "ColorOverlay",
                "GradientOverlay",
                "OuterGlow",
                "InnerGlow",
                "DropShadow",
            ],
            [effect.name for effect in layer.effects],
        )

        root = layer.tagged_blocks.get_data(Tag.OBJECT_BASED_EFFECTS_LAYER_INFO)
        self.assertIsInstance(root[b"FrFX"], DescriptorList)
        self.assertEqual(2, len(root[b"FrFX"]))
        self.assertEqual("preserve this unknown lfx2 value", root[b"pfRoot"].value)
        self.assertEqual(42.25, root[b"FrFX"][0][b"pfUnknown"].value)

        outer = next(effect for effect in layer.effects if effect.name == "OuterGlow")
        # This is deliberately read from the raw descriptor. psd-tools 1.17.4
        # has a known accessor bug where OuterGlow.spread returns ShdN/jitter.
        self.assertEqual(24.0, outer.descriptor[Key.ChokeMatte].value)
        self.assertEqual(11.0, outer.quality_jitter)
        self.assertEqual(11.0, outer.spread)

    def test_psd_tools_can_generate_nested_groups_and_offset_pixel_mask(self) -> None:
        data = generated_group_mask_psd_bytes()
        psd = PSDImage.open(BytesIO(data), encoding="utf-8")
        by_name = {item.name: item for item in psd.descendants()}

        group = by_name["Група верхня"]
        nested = by_name["Nested 漫画"]
        child = by_name["Masked child"]
        self.assertTrue(group.is_group())
        self.assertFalse(group.visible)
        self.assertEqual(201, group.opacity)
        self.assertEqual(BlendMode.PASS_THROUGH, group.blend_mode)
        self.assertTrue(nested.visible)
        self.assertFalse(nested.is_visible())
        self.assertEqual(BlendMode.MULTIPLY, nested.blend_mode)
        self.assertTrue(child.visible)
        self.assertFalse(child.is_visible())
        self.assertTrue(child.has_mask())
        self.assertEqual((13, 9, 18, 13), child.mask.bbox)
        self.assertFalse(child.mask.disabled)
        mask_image = child.mask.topil()
        self.assertIsNotNone(mask_image)
        assert mask_image is not None
        self.assertEqual(
            [
                0, 0, 0, 0, 0,
                0, 255, 255, 255, 0,
                0, 255, 255, 255, 0,
                0, 0, 0, 0, 0,
            ],
            list(mask_image.get_flattened_data()),
        )


class PsdImportStyleTests(unittest.TestCase):
    def test_import_preserves_raw_pixels_layer_metadata_and_all_effect_parameters(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "generated-styles.psd"
            source.write_bytes(generated_styled_psd_bytes(duplicate_stroke=True))
            document = PsdLoader().load(source)

        self.assertEqual((48, 36), (document.canvas_width, document.canvas_height))
        self.assertEqual(1, len(document.layers))
        layer = document.layers[0]
        self.assertEqual("Стилізований 漫画 layer", layer.name)
        self.assertEqual((13, 11), (layer.image.width(), layer.image.height()))
        self.assertAlmostEqual(14.5, layer.transform.center_x)
        self.assertAlmostEqual(11.5, layer.transform.center_y)
        self.assertAlmostEqual(173 / 255, layer.opacity)
        self.assertEqual("multiply", layer.blend_mode)
        self.assertAlmostEqual(121 / 255, layer.fill_opacity)
        self.assertTrue(layer.clipping)

        # Layer opacity and Fill Opacity belong to PSD metadata. They must not
        # be multiplied into the stored pixel alpha during import.
        translucent = layer.image.pixelColor(1, 1)
        opaque = layer.image.pixelColor(4, 3)
        self.assertEqual((220, 40, 70, 184), translucent.getRgb())
        self.assertEqual((20, 160, 230, 255), opaque.getRgb())

        self.assertFalse(layer.styles.visible)
        self.assertEqual(EFFECT_SCALE_PERCENT, layer.styles.scale_percent)
        self.assertEqual(EXPECTED_KINDS, tuple(style.kind for style in layer.styles.styles))
        self.assertTrue(all(style.visible for style in layer.styles.styles))
        self.assertEqual(
            (True, True, False, True),
            (
                layer.styles.styles[0].enabled,
                layer.styles.styles[0].visible,
                layer.styles.styles[2].enabled,
                layer.styles.styles[3].visible,
            ),
        )

        strokes = layer.styles.by_kind(LayerStyleKind.STROKE)
        self.assertEqual(2, len(strokes))
        self.assertEqual(
            {
                "opacity": 64.0,
                "blend_mode": "multiply",
                "size": 9.0,
                "position": "inside",
                "fill_type": "solid",
                "color": "#123456",
                "overprint": True,
            },
            _projection(
                strokes[0].settings,
                "opacity",
                "blend_mode",
                "size",
                "position",
                "fill_type",
                "color",
                "overprint",
            ),
        )
        self.assertEqual(3.0, strokes[1].settings["size"])
        self.assertEqual("outside", strokes[1].settings["position"])
        self.assertEqual("#fedcba", strokes[1].settings["color"])

        color_overlay = layer.styles.by_kind(LayerStyleKind.COLOR_OVERLAY)[0]
        self.assertEqual(
            {"opacity": 58.0, "blend_mode": "overlay", "color": "#c04070"},
            _projection(color_overlay.settings, "opacity", "blend_mode", "color"),
        )

        gradient_overlay = layer.styles.by_kind(LayerStyleKind.GRADIENT_OVERLAY)[0]
        self.assertEqual(81.0, gradient_overlay.settings["opacity"])
        self.assertEqual("screen", gradient_overlay.settings["blend_mode"])
        self.assertTrue(gradient_overlay.settings["psd_present"])
        self.assertFalse(gradient_overlay.settings["psd_show_in_dialog"])
        self.assertTrue(gradient_overlay.settings["dither"])
        self.assertFalse(gradient_overlay.settings["align_with_layer"])
        self.assertEqual(74.0, gradient_overlay.settings["scale"])
        _assert_custom_gradient(
            self,
            gradient_overlay.settings["gradient"],
            gradient_type="radial",
            angle=23.0,
            reverse=True,
            center=(67.0, 38.0),
        )

        outer = layer.styles.by_kind(LayerStyleKind.OUTER_GLOW)[0]
        self.assertEqual(
            {
                "opacity": 63.0,
                "blend_mode": "screen",
                "fill_type": "solid",
                "color": "#36c28f",
                "size": 18.0,
                "spread": 24.0,
                "noise": 7.0,
                "anti_aliased": False,
                "technique": "precise",
                "range": 64.0,
                "jitter": 11.0,
            },
            _projection(
                outer.settings,
                "opacity",
                "blend_mode",
                "fill_type",
                "color",
                "size",
                "spread",
                "noise",
                "anti_aliased",
                "technique",
                "range",
                "jitter",
            ),
        )
        _assert_contour(self, outer.settings["contour"])

        inner = layer.styles.by_kind(LayerStyleKind.INNER_GLOW)[0]
        self.assertEqual(
            {
                "opacity": 72.0,
                "blend_mode": "multiply",
                "fill_type": "gradient",
                "size": 14.0,
                "choke": 30.0,
                "noise": 5.0,
                "anti_aliased": True,
                "technique": "softer",
                "range": 70.0,
                "jitter": 9.0,
                "source": "center",
            },
            _projection(
                inner.settings,
                "opacity",
                "blend_mode",
                "fill_type",
                "size",
                "choke",
                "noise",
                "anti_aliased",
                "technique",
                "range",
                "jitter",
                "source",
            ),
        )
        _assert_custom_gradient(self, inner.settings["gradient"])
        _assert_contour(self, inner.settings["contour"])

        shadow = layer.styles.by_kind(LayerStyleKind.DROP_SHADOW)[0]
        self.assertEqual(
            {
                "opacity": 75.0,
                "blend_mode": "multiply",
                "color": "#102030",
                "distance": 13.0,
                "size": 17.0,
                "spread": 21.0,
                "noise": 6.0,
                "anti_aliased": True,
                "use_global_angle": False,
                "angle": 133.0,
                "layer_knocks_out": True,
            },
            _projection(
                shadow.settings,
                "opacity",
                "blend_mode",
                "color",
                "distance",
                "size",
                "spread",
                "noise",
                "anti_aliased",
                "use_global_angle",
                "angle",
                "layer_knocks_out",
            ),
        )
        _assert_contour(self, shadow.settings["contour"])

    def test_present_duplicate_effect_instances_are_not_collapsed(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "duplicates.psd"
            source.write_bytes(generated_styled_psd_bytes(duplicate_stroke=True))
            layer = PsdLoader().load(source).layers[0]

        self.assertEqual(2, len(layer.styles.by_kind(LayerStyleKind.STROKE)))
        self.assertEqual(
            [9.0, 3.0],
            [style.settings["size"] for style in layer.styles.by_kind(LayerStyleKind.STROKE)],
        )


class PsdGroupAndMaskRoundTripTests(unittest.TestCase):
    def test_import_preserves_group_tree_own_visibility_and_editable_mask(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "groups-and-mask.psd"
            source.write_bytes(generated_group_mask_psd_bytes())
            document = PsdLoader().load(source)

        self.assertEqual(["Masked child", "Root pixel"], [x.name for x in document.layers])
        self.assertEqual(2, len(document.psd_groups))
        groups = {group.name: group for group in document.psd_groups}
        outer = groups["Група верхня"]
        nested = groups["Nested 漫画"]
        self.assertFalse(outer.visible)
        self.assertAlmostEqual(201 / 255, outer.opacity)
        self.assertEqual("pass_through", outer.blend_mode)
        self.assertFalse(outer.open_folder)
        self.assertEqual(outer.id, nested.parent_id)
        self.assertTrue(nested.visible)
        self.assertAlmostEqual(149 / 255, nested.opacity)
        self.assertEqual("multiply", nested.blend_mode)
        self.assertTrue(nested.open_folder)

        child = document.layers[0]
        # Own PSD visibility is true. The hidden parent only affects effective
        # compositing and must not destroy the child's eye state on round-trip.
        self.assertTrue(child.visible)
        self.assertEqual(2, child.depth)
        self.assertEqual(("Група верхня", "Nested 漫画"), tuple(x.name for x in child.group_path))
        self.assertEqual((outer.id, nested.id), tuple(x.id for x in child.group_path))
        self.assertIsNotNone(child.mask)
        assert child.mask is not None
        self.assertEqual((13, 9), (child.mask.offset_x, child.mask.offset_y))
        self.assertEqual(0, child.mask.background_color)
        self.assertFalse(child.mask.disabled)
        self.assertTrue(child.mask.has_user_mask)
        self.assertFalse(child.mask.has_vector_mask)
        self.assertEqual((5, 4), (child.mask.image.width(), child.mask.image.height()))
        self.assertEqual(
            [
                0, 0, 0, 0, 0,
                0, 255, 255, 255, 0,
                0, 255, 255, 255, 0,
                0, 0, 0, 0, 0,
            ],
            [
                child.mask.image.pixelColor(x, y).alpha()
                for y in range(child.mask.image.height())
                for x in range(child.mask.image.width())
            ],
        )
        # Source RGBA stays untouched; the mask is applied only by rendering.
        self.assertEqual((210, 70, 20, 255), child.image.pixelColor(0, 0).getRgb())

    def test_groups_and_mask_survive_export_as_native_psd_structures(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.psd"
            source.write_bytes(generated_group_mask_psd_bytes())
            document = PsdLoader().load(source)
            target = DocumentSaver().save_as(
                document,
                SaveOptions(root / "roundtrip.psd", "PSD", 100),
            )
            reopened = PSDImage.open(target, encoding="utf-8")

        by_name = {item.name: item for item in reopened.descendants()}
        self.assertEqual(
            {"Root pixel", "Група верхня", "Nested 漫画", "Masked child"},
            set(by_name),
        )
        outer = by_name["Група верхня"]
        nested = by_name["Nested 漫画"]
        child = by_name["Masked child"]
        self.assertTrue(outer.is_group())
        self.assertFalse(outer.visible)
        self.assertEqual(201, outer.opacity)
        self.assertEqual(BlendMode.PASS_THROUGH, outer.blend_mode)
        self.assertFalse(outer.open_folder)
        self.assertIs(nested.parent, outer)
        self.assertTrue(nested.visible)
        self.assertEqual(149, nested.opacity)
        self.assertEqual(BlendMode.MULTIPLY, nested.blend_mode)
        self.assertTrue(nested.open_folder)
        self.assertIs(child.parent, nested)
        self.assertTrue(child.visible)
        self.assertEqual(187, child.opacity)
        self.assertTrue(child.has_mask())
        self.assertEqual((13, 9, 18, 13), child.mask.bbox)
        self.assertFalse(child.mask.disabled)
        mask = child.mask.topil()
        self.assertIsNotNone(mask)
        assert mask is not None
        self.assertEqual(
            [
                0, 0, 0, 0, 0,
                0, 255, 255, 255, 0,
                0, 255, 255, 255, 0,
                0, 0, 0, 0, 0,
            ],
            list(mask.get_flattened_data()),
        )
        raw = child.topil()
        self.assertIsNotNone(raw)
        assert raw is not None
        self.assertEqual((210, 70, 20, 255), raw.convert("RGBA").getpixel((0, 0)))


class PsdEndToEndRoundTripTests(unittest.TestCase):
    def test_import_export_reopen_keeps_effects_editable_and_pixels_unbaked(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.psd"
            source.write_bytes(generated_styled_psd_bytes(duplicate_stroke=True))
            document = PsdLoader().load(source)
            document.layers[0].styles.by_kind(LayerStyleKind.OUTER_GLOW)[0].settings[
                "size"
            ] = 26.0

            target = DocumentSaver().save_as(
                document,
                SaveOptions(root / "roundtrip.psd", "PSD", 100),
            )
            reopened = PSDImage.open(target, encoding="utf-8")

        self.assertEqual(1, len(reopened))
        layer = reopened[0]
        self.assertEqual("Стилізований 漫画 layer", layer.name)
        self.assertEqual(173, layer.opacity)
        self.assertEqual(121, layer.fill_opacity)
        self.assertEqual(BlendMode.MULTIPLY, layer.blend_mode)
        self.assertTrue(layer.clipping)
        self.assertEqual(SheetColorType.MAGENTA, layer.sheet_color)
        self.assertEqual(
            int(ProtectedFlags.TRANSPARENCY | ProtectedFlags.POSITION),
            layer.locks.value,
        )
        self.assertFalse(layer.effects.enabled)
        self.assertEqual(EFFECT_SCALE_PERCENT, layer.effects.scale)
        self.assertEqual(7, len(layer.effects))

        root_effects = layer.tagged_blocks.get_data(Tag.OBJECT_BASED_EFFECTS_LAYER_INFO)
        self.assertIsInstance(root_effects[b"FrFX"], DescriptorList)
        self.assertEqual(2, len(root_effects[b"FrFX"]))
        self.assertEqual(
            "preserve this unknown lfx2 value",
            root_effects[b"pfRoot"].value,
        )
        self.assertEqual(42.25, root_effects[b"FrFX"][0][b"pfUnknown"].value)

        strokes = [effect for effect in layer.effects if effect.name == "Stroke"]
        self.assertEqual([9.0, 3.0], [effect.size for effect in strokes])
        self.assertEqual([b"InsF", b"OutF"], [effect.position for effect in strokes])
        outer = next(effect for effect in layer.effects if effect.name == "OuterGlow")
        inner = next(effect for effect in layer.effects if effect.name == "InnerGlow")
        gradient = next(
            effect for effect in layer.effects if effect.name == "GradientOverlay"
        )
        self.assertEqual(26.0, outer.size)
        self.assertEqual(24.0, outer.descriptor[Key.ChokeMatte].value)
        self.assertEqual(11.0, outer.quality_jitter)
        self.assertEqual(30.0, inner.choke)
        self.assertEqual(b"SrcC", inner.glow_source)
        self.assertEqual(23.0, gradient.angle)
        self.assertEqual(74.0, gradient.scale)
        self.assertTrue(gradient.reversed)

        raw = layer.topil()
        self.assertIsNotNone(raw)
        assert raw is not None
        self.assertEqual((13, 11), raw.size)
        self.assertEqual((220, 40, 70, 184), raw.convert("RGBA").getpixel((1, 1)))
        self.assertEqual((20, 160, 230, 255), raw.convert("RGBA").getpixel((4, 3)))


def _projection(settings: dict[str, object], *keys: str) -> dict[str, object]:
    return {key: settings[key] for key in keys}


def _assert_contour(test: unittest.TestCase, payload: object) -> None:
    test.assertIsInstance(payload, dict)
    assert isinstance(payload, dict)
    points = payload["points"]
    test.assertEqual(4, len(points))
    expected = ((0.0, 0.0), (0.23, 0.78), (0.61, 0.19), (1.0, 1.0))
    for actual, (expected_x, expected_y) in zip(points, expected, strict=True):
        test.assertAlmostEqual(expected_x, actual["x"], places=4)
        test.assertAlmostEqual(expected_y, actual["y"], places=4)


def _assert_custom_gradient(
    test: unittest.TestCase,
    payload: object,
    *,
    gradient_type: str | None = None,
    angle: float | None = None,
    reverse: bool | None = None,
    center: tuple[float, float] | None = None,
) -> None:
    test.assertIsInstance(payload, dict)
    assert isinstance(payload, dict)
    colors = payload["color_stops"]
    opacities = payload["opacity_stops"]
    test.assertEqual(["#123456", "#80c020", "#ef309a"], [x["color"] for x in colors])
    for actual, expected in zip(
        [x["position"] for x in colors],
        (0.0, 1638 / 4096 * 100, 100.0),
        strict=True,
    ):
        test.assertAlmostEqual(expected, actual, places=4)
    test.assertEqual([100.0, 37.0, 82.0], [x["opacity"] for x in opacities])
    test.assertEqual([31.0, 63.0], [x["position"] for x in payload["color_midpoints"]])
    test.assertEqual([22.0, 71.0], [x["position"] for x in payload["opacity_midpoints"]])
    if gradient_type is not None:
        test.assertEqual(gradient_type, payload["type"])
    if angle is not None:
        test.assertEqual(angle, payload["angle"])
    if reverse is not None:
        test.assertEqual(reverse, payload["reverse"])
    if center is not None:
        test.assertEqual(center, (payload["center_x"], payload["center_y"]))


if __name__ == "__main__":
    unittest.main()
