from __future__ import annotations

from collections.abc import Iterable
from io import BytesIO

from PIL import Image, ImageDraw
from psd_tools import PSDImage
from psd_tools.api.layers import Group, PixelLayer
from psd_tools.constants import BlendMode, ProtectedFlags, SheetColorType, Tag
from psd_tools.psd.descriptor import (
    Bool,
    Descriptor,
    DescriptorBlock2,
    Double,
    Enumerated,
    Integer,
    List as DescriptorList,
    String,
    UnitFloat,
)
from psd_tools.terminology import Enum, Key, Klass, Type, Unit


EFFECT_SCALE_PERCENT = 137.0


def rgb_descriptor(color: str) -> Descriptor:
    value = color.removeprefix("#")
    red, green, blue = (int(value[index : index + 2], 16) for index in (0, 2, 4))
    return Descriptor(
        name="RGB Color",
        classID=Klass.RGBColor.value,
        items={
            Key.Red.value: Double(float(red)),
            Key.Green.value: Double(float(green)),
            Key.Blue.value: Double(float(blue)),
        },
    )


def contour_descriptor(
    points: Iterable[tuple[float, float]],
    *,
    name: str = "PicsForge regression contour",
) -> Descriptor:
    curve = DescriptorList(
        [
            Descriptor(
                name="Curve Point",
                classID=Klass.CurvePoint.value,
                items={
                    Key.Horizontal.value: Double(float(x) * 255.0),
                    Key.Vertical.value: Double(float(y) * 255.0),
                    Key.Continuity.value: Bool(False),
                },
            )
            for x, y in points
        ]
    )
    return Descriptor(
        name=name,
        classID=Klass.ShapingCurve.value,
        items={
            Key.Name.value: String(name),
            Key.Curve.value: curve,
        },
    )


def gradient_descriptor() -> Descriptor:
    """A non-trivial Photoshop custom gradient using native 0..4096 locations."""

    colors = DescriptorList(
        [
            _color_stop(0, 31, "#123456"),
            _color_stop(1638, 63, "#80c020"),
            _color_stop(4096, 42, "#ef309a"),
        ]
    )
    transparencies = DescriptorList(
        [
            _opacity_stop(0, 100.0, 22),
            _opacity_stop(2048, 37.0, 71),
            _opacity_stop(4096, 82.0, 46),
        ]
    )
    return Descriptor(
        name="PicsForge regression gradient",
        classID=Klass.Gradient.value,
        items={
            Key.Name.value: String("PicsForge regression gradient"),
            b"GrdF": Enumerated(Type.GradientForm.value, Enum.CustomStops.value),
            b"Intr": Double(4096.0),
            Key.Colors.value: colors,
            Key.Transparency.value: transparencies,
        },
    )


def effect_descriptors() -> list[tuple[bytes, Descriptor]]:
    """Every layer-style kind currently represented by PicsForge's model."""

    custom_contour = contour_descriptor(
        ((0.0, 0.0), (0.23, 0.78), (0.61, 0.19), (1.0, 1.0))
    )
    stroke = _effect(
        Klass.FrameFX.value,
        "Stroke",
        enabled=True,
        shown=True,
        extra={
            Key.Opacity.value: UnitFloat(64.0, Unit.Percent),
            Key.Mode.value: Enumerated(Type.BlendMode.value, Enum.Multiply.value),
            Key.SizeKey.value: UnitFloat(9.0, Unit.Pixels),
            Key.Style.value: Enumerated(Type.FrameStyle.value, Enum.InsetFrame.value),
            Key.PaintType.value: Enumerated(Type.FrameFill.value, Enum.SolidColor.value),
            Key.Color.value: rgb_descriptor("#123456"),
            b"overprint": Bool(True),
            b"pfUnknown": Double(42.25),
        },
    )
    color_overlay = _effect(
        Klass.SolidFill.value,
        "Color Overlay",
        enabled=False,
        shown=True,
        extra={
            Key.Opacity.value: UnitFloat(58.0, Unit.Percent),
            Key.Mode.value: Enumerated(Type.BlendMode.value, Enum.Overlay.value),
            Key.Color.value: rgb_descriptor("#c04070"),
        },
    )
    gradient_overlay = _effect(
        b"GrFl",
        "Gradient Overlay",
        enabled=True,
        shown=False,
        extra={
            Key.Opacity.value: UnitFloat(81.0, Unit.Percent),
            Key.Mode.value: Enumerated(Type.BlendMode.value, Enum.Screen.value),
            Key.Gradient.value: gradient_descriptor(),
            Key.Angle.value: UnitFloat(23.0, Unit.Angle),
            Key.Type.value: Enumerated(Type.GradientType.value, Enum.Radial.value),
            Key.Reverse.value: Bool(True),
            Key.Dither.value: Bool(True),
            Key.Alignment.value: Bool(False),
            Key.Scale.value: UnitFloat(74.0, Unit.Percent),
            Key.Offset.value: Descriptor(
                name="Offset",
                classID=Klass.Point.value,
                items={
                    Key.Horizontal.value: UnitFloat(17.0, Unit.Percent),
                    Key.Vertical.value: UnitFloat(-12.0, Unit.Percent),
                },
            ),
        },
    )
    outer_glow = _effect(
        Klass.OuterGlow.value,
        "Outer Glow",
        enabled=True,
        shown=True,
        extra={
            Key.Opacity.value: UnitFloat(63.0, Unit.Percent),
            Key.Mode.value: Enumerated(Type.BlendMode.value, Enum.Screen.value),
            Key.Color.value: rgb_descriptor("#36c28f"),
            Key.Blur.value: UnitFloat(18.0, Unit.Pixels),
            # Ckmt is outer Spread. psd-tools 1.17.4's `spread` property
            # incorrectly reads ShdN (quality jitter), so fixtures keep both.
            Key.ChokeMatte.value: UnitFloat(24.0, Unit.Pixels),
            Key.Noise.value: UnitFloat(7.0, Unit.Percent),
            Key.AntiAlias.value: Bool(False),
            Key.TransferSpec.value: custom_contour,
            Key.GlowTechnique.value: Enumerated(
                Type.MatteTechnique.value, Enum.PreciseMatte.value
            ),
            Key.InputRange.value: UnitFloat(64.0, Unit.Percent),
            Key.ShadingNoise.value: UnitFloat(11.0, Unit.Percent),
        },
    )
    inner_glow = _effect(
        Klass.InnerGlow.value,
        "Inner Glow",
        enabled=True,
        shown=True,
        extra={
            Key.Opacity.value: UnitFloat(72.0, Unit.Percent),
            Key.Mode.value: Enumerated(Type.BlendMode.value, Enum.Multiply.value),
            Key.Gradient.value: gradient_descriptor(),
            Key.Blur.value: UnitFloat(14.0, Unit.Pixels),
            Key.ChokeMatte.value: UnitFloat(30.0, Unit.Pixels),
            Key.Noise.value: UnitFloat(5.0, Unit.Percent),
            Key.AntiAlias.value: Bool(True),
            Key.TransferSpec.value: custom_contour,
            Key.GlowTechnique.value: Enumerated(
                Type.MatteTechnique.value, Enum.SoftMatte.value
            ),
            Key.InputRange.value: UnitFloat(70.0, Unit.Percent),
            Key.ShadingNoise.value: UnitFloat(9.0, Unit.Percent),
            Key.InnerGlowSource.value: Enumerated(
                Type.InnerGlowSource.value, Enum.CenterGlow.value
            ),
        },
    )
    drop_shadow = _effect(
        Klass.DropShadow.value,
        "Drop Shadow",
        enabled=True,
        shown=True,
        extra={
            Key.Opacity.value: UnitFloat(75.0, Unit.Percent),
            Key.Mode.value: Enumerated(Type.BlendMode.value, Enum.Multiply.value),
            Key.Color.value: rgb_descriptor("#102030"),
            Key.Distance.value: UnitFloat(13.0, Unit.Pixels),
            Key.Blur.value: UnitFloat(17.0, Unit.Pixels),
            Key.ChokeMatte.value: UnitFloat(21.0, Unit.Pixels),
            Key.Noise.value: UnitFloat(6.0, Unit.Percent),
            Key.AntiAlias.value: Bool(True),
            Key.TransferSpec.value: custom_contour,
            Key.UseGlobalAngle.value: Bool(False),
            Key.LocalLightingAngle.value: UnitFloat(133.0, Unit.Angle),
            b"layerConceals": Bool(True),
        },
    )
    return [
        (Klass.FrameFX.value, stroke),
        (Klass.SolidFill.value, color_overlay),
        (b"GrFl", gradient_overlay),
        (Klass.OuterGlow.value, outer_glow),
        (Klass.InnerGlow.value, inner_glow),
        (Klass.DropShadow.value, drop_shadow),
    ]


def attach_effects(
    layer: PixelLayer,
    effects: Iterable[tuple[bytes, Descriptor]],
    *,
    enabled: bool = False,
    scale: float = EFFECT_SCALE_PERCENT,
) -> None:
    values: dict[bytes, object] = {
        b"masterFXSwitch": Bool(enabled),
        Key.Scale.value: UnitFloat(scale, Unit.Percent),
        b"pfRoot": String("preserve this unknown lfx2 value"),
    }
    for key, effect in effects:
        existing = values.get(key)
        if existing is None:
            values[key] = effect
        elif isinstance(existing, DescriptorList):
            existing.append(effect)
        else:
            values[key] = DescriptorList([existing, effect])

    block = DescriptorBlock2(
        name="Layer Effects",
        classID=b"null",
        items=values,
    )
    layer.tagged_blocks.set_data(
        Tag.OBJECT_BASED_EFFECTS_LAYER_INFO,
        items=block._items,
        name=block.name,
        classID=block.classID,
        version=block.version,
        data_version=block.data_version,
    )


def generated_styled_psd_bytes(*, duplicate_stroke: bool = False) -> bytes:
    psd = PSDImage.new("RGBA", (48, 36), (0, 0, 0, 0))
    image = Image.new("RGBA", (13, 11), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((1, 1, 11, 9), fill=(220, 40, 70, 184))
    draw.rectangle((4, 3, 8, 7), fill=(20, 160, 230, 255))
    layer = PixelLayer.frompil(
        image,
        psd,
        name="Стилізований 漫画 layer",
        top=6,
        left=8,
    )
    layer.visible = True
    layer.opacity = 173
    layer.fill_opacity = 121
    layer.blend_mode = BlendMode.MULTIPLY
    layer.clipping = True

    effects = effect_descriptors()
    if duplicate_stroke:
        second_stroke = _effect(
            Klass.FrameFX.value,
            "Stroke 2",
            enabled=True,
            shown=True,
            extra={
                Key.Opacity.value: UnitFloat(44.0, Unit.Percent),
                Key.Mode.value: Enumerated(Type.BlendMode.value, Enum.Normal.value),
                Key.SizeKey.value: UnitFloat(3.0, Unit.Pixels),
                Key.Style.value: Enumerated(
                    Type.FrameStyle.value, Enum.OutsetFrame.value
                ),
                Key.PaintType.value: Enumerated(
                    Type.FrameFill.value, Enum.SolidColor.value
                ),
                Key.Color.value: rgb_descriptor("#fedcba"),
            },
        )
        effects.append((Klass.FrameFX.value, second_stroke))
    attach_effects(layer, effects, enabled=False)
    layer.sheet_color = SheetColorType.MAGENTA
    layer.tagged_blocks.set_data(
        Tag.PROTECTED_SETTING,
        int(ProtectedFlags.TRANSPARENCY | ProtectedFlags.POSITION),
    )
    psd.append(layer)

    output = BytesIO()
    psd.save(output, encoding="utf-8")
    return output.getvalue()


def generated_group_mask_psd_bytes() -> bytes:
    """Nested groups plus a spatially offset, editable user mask."""

    psd = PSDImage.new("RGBA", (40, 32), (0, 0, 0, 0))
    root_layer = PixelLayer.frompil(
        Image.new("RGBA", (5, 4), (40, 60, 80, 255)),
        psd,
        name="Root pixel",
        top=24,
        left=2,
    )
    psd.append(root_layer)

    group = psd.create_group(
        name="Група верхня",
        opacity=201,
        blend_mode=BlendMode.PASS_THROUGH,
        open_folder=False,
    )
    group.visible = False
    nested = Group.new(group, name="Nested 漫画", open_folder=True)
    nested.opacity = 149
    nested.blend_mode = BlendMode.MULTIPLY
    nested.visible = True

    image = Image.new("RGBA", (9, 8), (210, 70, 20, 255))
    masked = PixelLayer.frompil(
        image,
        nested,
        name="Masked child",
        top=7,
        left=11,
    )
    masked.visible = True
    masked.opacity = 187
    nested.append(masked)

    mask_image = Image.new("L", (5, 4), 0)
    mask_draw = ImageDraw.Draw(mask_image)
    mask_draw.rectangle((1, 1, 3, 2), fill=255)
    mask = masked.create_mask(mask_image, top=9, left=13)
    mask.disabled = False

    output = BytesIO()
    psd.save(output, encoding="utf-8")
    return output.getvalue()


def _effect(
    class_id: bytes,
    name: str,
    *,
    enabled: bool,
    shown: bool,
    extra: dict[bytes, object],
) -> Descriptor:
    return Descriptor(
        name=name,
        classID=class_id,
        items={
            b"present": Bool(True),
            b"showInDialog": Bool(shown),
            Key.Enabled.value: Bool(enabled),
            **extra,
        },
    )


def _color_stop(location: int, midpoint: int, color: str) -> Descriptor:
    return Descriptor(
        name="Color Stop",
        classID=Klass.ColorStop.value,
        items={
            Key.Color.value: rgb_descriptor(color),
            Key.Type.value: Enumerated(Type.ColorStopType.value, Enum.UserStop.value),
            Key.Location.value: Integer(location),
            Key.Midpoint.value: Integer(midpoint),
        },
    )


def _opacity_stop(
    location: int,
    opacity: float,
    midpoint: int,
) -> Descriptor:
    return Descriptor(
        name="Transparency Stop",
        classID=Klass.TransparencyStop.value,
        items={
            Key.Opacity.value: UnitFloat(opacity, Unit.Percent),
            Key.Location.value: Integer(location),
            Key.Midpoint.value: Integer(midpoint),
        },
    )
