from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer

from my_manga_tool.services.psd_loader import PsdLoader
from my_manga_tool.services.psd_metadata_codec import decode_layer_mask


class _RealMask:
    def __init__(self) -> None:
        self.data = SimpleNamespace(
            left=12,
            top=22,
            right=14,
            bottom=24,
            background_color=17,
            flags=SimpleNamespace(
                mask_disabled=True,
                invert_mask=True,
                pos_relative_to_layer=True,
            ),
            parameters=SimpleNamespace(
                user_mask_density=128,
                user_mask_feather=1.5,
                vector_mask_density=None,
                vector_mask_feather=None,
            ),
        )

        # These public properties deliberately describe the real/combined
        # channel, not the user channel returned for real=False.
        self.left = 101
        self.top = 102
        self.background_color = 255
        self.flags = SimpleNamespace(
            mask_disabled=False,
            invert_mask=False,
            pos_relative_to_layer=False,
        )

    def has_real(self) -> bool:
        return True

    def topil(self, *, real: bool, layer_sized: bool):
        if real:
            self.assert_layer_sized(layer_sized)
            return Image.new("L", (5, 4), 201)
        return Image.new("L", (2, 2), 64)

    @staticmethod
    def assert_layer_sized(value: bool) -> None:
        if not value:
            raise AssertionError("combined mask preview must be layer-sized")


class _Subpath(list):
    operation = 1

    def is_closed(self) -> bool:
        return True


def _knot(y: float, x: float):
    point = (y, x)
    return SimpleNamespace(anchor=point, preceding=point, leaving=point)


class PsdLoaderMaskEdgeTests(unittest.TestCase):
    def test_cp1251_pascal_layer_name_is_tried_before_macroman(self) -> None:
        name = "\u0428\u0430\u0440"
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "legacy-name.psd"
            psd = PSDImage.new("RGBA", (2, 2))
            psd.append(
                PixelLayer.frompil(
                    Image.new("RGBA", (2, 2), (10, 20, 30, 255)),
                    psd,
                    name=name,
                )
            )
            psd.save(target, encoding="cp1251")

            document = PsdLoader().load(target)

        self.assertEqual(document.layers[0].name, name)

    def test_real_mask_keeps_user_channel_bbox_background_and_flags(self) -> None:
        item = SimpleNamespace(
            left=10,
            top=20,
            width=5,
            height=4,
            mask=_RealMask(),
            has_vector_mask=lambda: False,
        )

        mask = decode_layer_mask(item)

        self.assertIsNotNone(mask)
        assert mask is not None
        self.assertEqual((mask.offset_x, mask.offset_y), (12, 22))
        self.assertEqual(mask.background_color, 17)
        self.assertTrue(mask.disabled)
        self.assertTrue(mask.invert)
        self.assertTrue(mask.relative_to_layer)
        self.assertTrue(mask.has_user_mask)
        self.assertEqual(mask.image.pixelColor(0, 0).alpha(), 64)
        self.assertEqual(mask.effective_image.size().toTuple(), (5, 4))
        self.assertEqual(mask.effective_image.pixelColor(0, 0).alpha(), 201)

    def test_vector_only_mask_gets_bounded_effective_preview(self) -> None:
        rectangle = _Subpath(
            [
                _knot(0.3, 0.3),
                _knot(0.3, 0.7),
                _knot(0.7, 0.7),
                _knot(0.7, 0.3),
            ]
        )
        vector_mask = SimpleNamespace(
            paths=[rectangle],
            initial_fill_rule=0,
            inverted=False,
            disabled=False,
        )
        item = SimpleNamespace(
            left=20,
            top=20,
            width=60,
            height=60,
            mask=None,
            vector_mask=vector_mask,
            has_vector_mask=lambda: True,
            _psd=SimpleNamespace(width=100, height=100),
        )

        mask = decode_layer_mask(item)

        self.assertIsNotNone(mask)
        assert mask is not None
        self.assertFalse(mask.has_user_mask)
        self.assertTrue(mask.has_vector_mask)
        self.assertTrue(mask.image.isNull())
        self.assertFalse(mask.effective_image.isNull())
        self.assertEqual(mask.effective_image.size().toTuple(), (60, 60))
        self.assertEqual(mask.effective_image.pixelColor(1, 1).alpha(), 0)
        self.assertGreater(mask.effective_image.pixelColor(30, 30).alpha(), 240)


if __name__ == "__main__":
    unittest.main()
