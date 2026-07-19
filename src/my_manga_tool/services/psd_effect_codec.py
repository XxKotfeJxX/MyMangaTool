from __future__ import annotations

from copy import deepcopy
from typing import Iterable

from psd_tools.constants import Tag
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

from ..models.gradient import GradientType, GradientValue
from ..models.glow import default_glow_settings, normalize_glow_settings
from ..models.layer_style import LayerStyle, LayerStyleCollection, LayerStyleKind


_EFFECT_CLASS_TO_KIND: dict[bytes, LayerStyleKind] = {
    Klass.FrameFX.value: LayerStyleKind.STROKE,
    Klass.SolidFill.value: LayerStyleKind.COLOR_OVERLAY,
    b"GrFl": LayerStyleKind.GRADIENT_OVERLAY,
    Klass.InnerGlow.value: LayerStyleKind.INNER_GLOW,
    Klass.OuterGlow.value: LayerStyleKind.OUTER_GLOW,
    Klass.DropShadow.value: LayerStyleKind.DROP_SHADOW,
}
_KIND_TO_EFFECT_CLASS = {value: key for key, value in _EFFECT_CLASS_TO_KIND.items()}
_MULTI_ROOT_KEYS: dict[LayerStyleKind, bytes] = {
    LayerStyleKind.STROKE: b"frameFXMulti",
    LayerStyleKind.COLOR_OVERLAY: b"solidFillMulti",
    LayerStyleKind.GRADIENT_OVERLAY: b"gradientFillMulti",
    LayerStyleKind.INNER_GLOW: b"innerGlowMulti",
    LayerStyleKind.OUTER_GLOW: b"outerGlowMulti",
    LayerStyleKind.DROP_SHADOW: b"dropShadowMulti",
}

_EFFECT_BLEND_TO_NAME: dict[bytes, str] = {
    Enum.Normal.value: "normal",
    Enum.Multiply.value: "multiply",
    Enum.Screen.value: "screen",
    Enum.Overlay.value: "overlay",
    Enum.ColorBurn.value: "color_burn",
    Enum.ColorDodge.value: "color_dodge",
    Enum.Darken.value if hasattr(Enum, "Darken") else b"Drkn": "darken",
    Enum.Lighten.value: "lighten",
    Enum.SoftLight.value: "soft_light",
    Enum.HardLight.value: "hard_light",
    Enum.Difference.value: "difference",
    Enum.Exclusion.value: "exclusion",
    Enum.Hue.value: "hue",
    Enum.Saturation.value: "saturation",
    Enum.Color.value: "color",
    Enum.Luminosity.value: "luminosity",
    b"linearDodge": "linear_dodge",
    b"linearBurn": "linear_burn",
    b"vividLight": "vivid_light",
    b"linearLight": "linear_light",
    b"pinLight": "pin_light",
    b"hardMix": "hard_mix",
    b"blendSubtraction": "subtract",
    b"blendDivide": "divide",
}
_NAME_TO_EFFECT_BLEND = {value: key for key, value in _EFFECT_BLEND_TO_NAME.items()}

_POSITION_FROM_PSD = {
    Enum.InsetFrame.value: "inside",
    Enum.OutsetFrame.value: "outside",
    Enum.CenteredFrame.value: "center",
}
_POSITION_TO_PSD = {value: key for key, value in _POSITION_FROM_PSD.items()}
_GRADIENT_TYPE_FROM_PSD = {
    Enum.Linear.value: GradientType.LINEAR.value,
    Enum.Radial.value: GradientType.RADIAL.value,
    Enum.Angle.value: GradientType.ANGULAR.value,
    Enum.Reflected.value: GradientType.LINEAR.value,
    Enum.Diamond.value: GradientType.RADIAL.value,
}
_GRADIENT_TYPE_TO_PSD = {
    GradientType.LINEAR.value: Enum.Linear.value,
    GradientType.RADIAL.value: Enum.Radial.value,
    GradientType.ANGULAR.value: Enum.Angle.value,
    GradientType.CONIC.value: Enum.Angle.value,
}


def decode_layer_styles(layer) -> LayerStyleCollection:
    """Translate supported lfx2 effects and retain the complete raw descriptor."""

    tag = _find_effect_tag(layer)
    if tag is None:
        return LayerStyleCollection()

    try:
        root = layer.tagged_blocks.get_data(tag)
    except Exception:
        return LayerStyleCollection()
    if not isinstance(root, Descriptor):
        return LayerStyleCollection()

    collection = LayerStyleCollection(
        visible=_bool_value(root.get(b"masterFXSwitch"), True),
        scale_percent=_number(root.get(Key.Scale.value), 100.0),
        psd_descriptor=_clone(root),
        psd_tag=_tag_value(tag),
    )
    for root_key in root:
        value = root[root_key]
        values: Iterable[object] = value if isinstance(value, DescriptorList) else (value,)
        for effect in values:
            if not isinstance(effect, Descriptor):
                continue
            kind = _EFFECT_CLASS_TO_KIND.get(bytes(effect.classID))
            if kind is None:
                continue
            settings = _decode_effect_settings(kind, effect)
            style = LayerStyle(
                kind=kind,
                enabled=_bool_value(effect.get(Key.Enabled.value), True),
                # showInDialog controls Photoshop's dialog state, not whether
                # the effect participates in rendering.
                visible=True,
                settings=settings,
                psd_descriptor=_clone(effect),
                psd_root_key=bytes(root_key),
                psd_original_settings=_clone(settings),
                psd_original_enabled=_bool_value(effect.get(Key.Enabled.value), True),
            )
            collection.styles.append(style)
    return collection


def encode_layer_styles(layer, collection: LayerStyleCollection) -> None:
    """Merge PicsForge edits into the original Photoshop effect block."""

    root = _clone(collection.psd_descriptor)
    if not isinstance(root, DescriptorBlock2):
        root = DescriptorBlock2(
            name="Layer Effects",
            classID=b"null",
            version=0,
            data_version=16,
        )

    _remove_supported_effects(root)
    root[b"masterFXSwitch"] = Bool(bool(collection.visible))
    root[Key.Scale.value] = UnitFloat(float(collection.scale_percent), Unit.Percent)

    counts: dict[LayerStyleKind, int] = {}
    for style in collection.styles:
        counts[style.kind] = counts.get(style.kind, 0) + 1

    grouped: dict[bytes, list[Descriptor]] = {}
    for style in collection.styles:
        if style.kind not in _KIND_TO_EFFECT_CLASS:
            continue
        root_key = style.psd_root_key
        if root_key is None:
            root_key = (
                _MULTI_ROOT_KEYS[style.kind]
                if counts.get(style.kind, 0) > 1
                else _KIND_TO_EFFECT_CLASS[style.kind]
            )
        grouped.setdefault(root_key, []).append(_encode_effect(style))

    for root_key, effects in grouped.items():
        root[root_key] = effects[0] if len(effects) == 1 else DescriptorList(effects)

    # Unsupported Photoshop effects stay in the cloned root.  Count the
    # complete merged descriptor, not only the six effects PicsForge edits,
    # otherwise a preserved bevel/inner-shadow makes numModifyingFX stale.
    effect_count = _root_effect_count(root)
    if effect_count > 1 or b"numModifyingFX" in root:
        root[b"numModifyingFX"] = Integer(effect_count)

    target_tag = collection.psd_tag or Tag.OBJECT_BASED_EFFECTS_LAYER_INFO.value
    for candidate in (
        Tag.OBJECT_BASED_EFFECTS_LAYER_INFO,
        Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V0,
        Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V1,
    ):
        if _tag_value(candidate) != target_tag and candidate in layer.tagged_blocks:
            del layer.tagged_blocks[candidate]

    layer.tagged_blocks.set_data(
        target_tag,
        items=root._items,
        name=root.name,
        classID=root.classID,
        version=root.version,
        data_version=root.data_version,
    )
    if hasattr(layer, "_effects"):
        delattr(layer, "_effects")


def _root_effect_count(root: Descriptor) -> int:
    count = 0
    for value in root.values():
        if isinstance(value, Descriptor):
            count += 1
        elif isinstance(value, DescriptorList):
            count += sum(isinstance(item, Descriptor) for item in value)
    return count


def _decode_effect_settings(kind: LayerStyleKind, effect: Descriptor) -> dict[str, object]:
    common: dict[str, object] = {
        "opacity": _number(effect.get(Key.Opacity.value), 100.0),
        "psd_present": _bool_value(effect.get(b"present"), True),
        "psd_show_in_dialog": _bool_value(effect.get(b"showInDialog"), True),
    }
    blend = _effect_blend_name(effect.get(Key.Mode.value))

    if kind == LayerStyleKind.STROKE:
        paint_type = _enum_value(effect.get(Key.PaintType.value), Enum.SolidColor.value)
        fill_type = "solid"
        if paint_type == Enum.GradientFill.value:
            fill_type = "gradient"
        elif paint_type in {b"Ptrn", b"pattern"}:
            fill_type = "pattern"
        common.update(
            {
                "blend_mode": blend,
                "size": _number(effect.get(Key.SizeKey.value), 0.0),
                "position": _POSITION_FROM_PSD.get(
                    _enum_value(effect.get(Key.Style.value), Enum.OutsetFrame.value),
                    "outside",
                ),
                "fill_type": fill_type,
                "color": _decode_color(effect.get(Key.Color.value), "#000000"),
                "gradient": _decode_gradient(effect).to_dict(),
                "overprint": _bool_value(effect.get(b"overprint"), False),
            }
        )
        return common

    if kind == LayerStyleKind.COLOR_OVERLAY:
        common.update(
            {
                "blend_mode": blend,
                "color": _decode_color(effect.get(Key.Color.value), "#000000"),
            }
        )
        return common

    if kind == LayerStyleKind.GRADIENT_OVERLAY:
        gradient = _decode_gradient(effect)
        offset = effect.get(Key.Offset.value)
        gradient_payload = gradient.to_dict()
        gradient_payload["center_x"] = 50.0 + _descriptor_number(
            offset, Key.Horizontal.value, 0.0
        )
        gradient_payload["center_y"] = 50.0 + _descriptor_number(
            offset, Key.Vertical.value, 0.0
        )
        common.update(
            {
                "blend_mode": blend,
                "gradient": gradient_payload,
                "dither": _bool_value(effect.get(Key.Dither.value), False),
                "align_with_layer": _bool_value(effect.get(Key.Alignment.value), True),
                "scale": _number(effect.get(Key.Scale.value), 100.0),
                "offset_x": _descriptor_number(offset, Key.Horizontal.value, 0.0),
                "offset_y": _descriptor_number(offset, Key.Vertical.value, 0.0),
                "psd_gradient_type": _enum_value(effect.get(Key.Type.value), Enum.Linear.value).decode(
                    "latin-1"
                ),
            }
        )
        return common

    if kind in {LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW}:
        settings = default_glow_settings(kind)
        settings.update(common)
        settings.update(
            {
                "blend_mode": blend,
                "fill_type": "gradient" if isinstance(effect.get(Key.Gradient.value), Descriptor) else "solid",
                "color": _decode_color(effect.get(Key.Color.value), str(settings["color"])),
                "gradient": _decode_gradient(effect).to_dict(),
                "size": _number(effect.get(Key.Blur.value), float(settings["size"])),
                "noise": _number(effect.get(Key.Noise.value), 0.0),
                "anti_aliased": _bool_value(effect.get(Key.AntiAlias.value), False),
                "contour": _decode_contour(effect.get(Key.TransferSpec.value)),
                "technique": "precise"
                if _enum_value(effect.get(Key.GlowTechnique.value), b"SfBL") == b"PrBL"
                else "softer",
                "range": _number(effect.get(Key.InputRange.value), 50.0),
                "jitter": _number(effect.get(Key.ShadingNoise.value), 0.0),
            }
        )
        if kind == LayerStyleKind.OUTER_GLOW:
            # psd-tools 1.17.4 incorrectly exposes ShdN as spread. Ckmt is
            # Photoshop's real spread key; ShdN remains quality jitter.
            settings["spread"] = _number(effect.get(Key.ChokeMatte.value), 0.0)
        else:
            settings["choke"] = _number(effect.get(Key.ChokeMatte.value), 0.0)
            settings["source"] = (
                "center"
                if _enum_value(effect.get(Key.InnerGlowSource.value), b"SrcE") == b"SrcC"
                else "edge"
            )
        return normalize_glow_settings(kind, settings) | {
            "psd_present": common["psd_present"],
            "psd_show_in_dialog": common["psd_show_in_dialog"],
        }

    if kind == LayerStyleKind.DROP_SHADOW:
        common.update(
            {
                "blend_mode": blend,
                "color": _decode_color(effect.get(Key.Color.value), "#000000"),
                "distance": _number(effect.get(Key.Distance.value), 0.0),
                "size": _number(effect.get(Key.Blur.value), 0.0),
                "spread": _number(effect.get(Key.ChokeMatte.value), 0.0),
                "noise": _number(effect.get(Key.Noise.value), 0.0),
                "anti_aliased": _bool_value(effect.get(Key.AntiAlias.value), False),
                "contour": _decode_contour(effect.get(Key.TransferSpec.value)),
                "use_global_angle": _bool_value(effect.get(Key.UseGlobalAngle.value), True),
                "angle": _number(effect.get(Key.LocalLightingAngle.value), 120.0),
                "layer_knocks_out": _bool_value(effect.get(b"layerConceals"), True),
            }
        )
    return common


def _encode_effect(style: LayerStyle) -> Descriptor:
    effect = _clone(style.psd_descriptor)
    if not isinstance(effect, Descriptor):
        class_id = _KIND_TO_EFFECT_CLASS[style.kind]
        effect = Descriptor(name=_effect_name(style.kind), classID=class_id)

    effect[b"present"] = Bool(bool(style.settings.get("psd_present", True)))
    effect[b"showInDialog"] = Bool(bool(style.settings.get("psd_show_in_dialog", True)))
    effect[Key.Enabled.value] = Bool(bool(style.enabled and style.visible))
    _set_percent(effect, Key.Opacity.value, style, "opacity", 100.0)

    if style.kind == LayerStyleKind.STROKE:
        _set_effect_blend(effect, style)
        _set_pixels(effect, Key.SizeKey.value, style, "size", 3.0)
        _set_enum(
            effect,
            Key.Style.value,
            Type.FrameStyle.value,
            _POSITION_TO_PSD.get(str(style.settings.get("position", "outside")), Enum.OutsetFrame.value),
            style,
            "position",
        )
        fill_type = str(style.settings.get("fill_type", "solid"))
        paint_type = Enum.GradientFill.value if fill_type == "gradient" else Enum.SolidColor.value
        _set_enum(effect, Key.PaintType.value, Type.FrameFill.value, paint_type, style, "fill_type")
        _set_color(effect, style)
        _set_gradient(effect, style)
        _set_bool(effect, b"overprint", style, "overprint", False)
    elif style.kind == LayerStyleKind.COLOR_OVERLAY:
        _set_effect_blend(effect, style)
        _set_color(effect, style)
    elif style.kind == LayerStyleKind.GRADIENT_OVERLAY:
        _set_effect_blend(effect, style)
        _set_gradient(effect, style)
        _set_bool(effect, Key.Dither.value, style, "dither", False)
        _set_bool(effect, Key.Alignment.value, style, "align_with_layer", True)
        _set_percent(effect, Key.Scale.value, style, "scale", 100.0)
        offset_x = float(style.settings.get("offset_x", 0.0))
        offset_y = float(style.settings.get("offset_y", 0.0))
        offset_changed = _changed(style, "offset_x") or _changed(style, "offset_y")
        gradient_payload = style.settings.get("gradient")
        if not offset_changed and _changed(style, "gradient") and isinstance(gradient_payload, dict):
            try:
                offset_x = float(gradient_payload.get("center_x", 50.0)) - 50.0
                offset_y = float(gradient_payload.get("center_y", 50.0)) - 50.0
            except (TypeError, ValueError):
                offset_x = offset_y = 0.0
            offset_changed = True
        if offset_changed:
            effect[Key.Offset.value] = Descriptor(
                name="Offset",
                classID=Klass.Point.value,
                items={
                    Key.Horizontal.value: UnitFloat(offset_x, Unit.Percent),
                    Key.Vertical.value: UnitFloat(offset_y, Unit.Percent),
                },
            )
    elif style.kind in {LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW}:
        _encode_glow(effect, style)
    elif style.kind == LayerStyleKind.DROP_SHADOW:
        _set_effect_blend(effect, style)
        _set_color(effect, style)
        _set_pixels(effect, Key.Distance.value, style, "distance", 12.0)
        _set_pixels(effect, Key.Blur.value, style, "size", 12.0)
        _set_percent(effect, Key.ChokeMatte.value, style, "spread", 0.0, unit=Unit.Pixels)
        _set_percent(effect, Key.Noise.value, style, "noise", 0.0)
        _set_bool(effect, Key.AntiAlias.value, style, "anti_aliased", False)
        _set_contour(effect, style)
        _set_bool(effect, Key.UseGlobalAngle.value, style, "use_global_angle", True)
        if _changed(style, "angle"):
            effect[Key.LocalLightingAngle.value] = UnitFloat(
                float(style.settings.get("angle", 120.0)), Unit.Angle
            )
        _set_bool(effect, b"layerConceals", style, "layer_knocks_out", True)
    return effect


def _encode_glow(effect: Descriptor, style: LayerStyle) -> None:
    settings = normalize_glow_settings(style.kind, style.settings)
    # Normalized values are used for new effects. Imported effects still use
    # `_changed` against the unmodified original settings.
    if style.psd_descriptor is None:
        style.settings.update(settings)
    _set_effect_blend(effect, style)
    if str(style.settings.get("fill_type", "solid")) == "gradient":
        _set_gradient(effect, style)
        if style.psd_descriptor is None or _changed(style, "fill_type"):
            effect.pop(Key.Color.value, None)
    else:
        _set_color(effect, style)
        if style.psd_descriptor is None or _changed(style, "fill_type"):
            effect.pop(Key.Gradient.value, None)
    _set_pixels(effect, Key.Blur.value, style, "size", 12.0)
    spread_key = "spread" if style.kind == LayerStyleKind.OUTER_GLOW else "choke"
    _set_percent(effect, Key.ChokeMatte.value, style, spread_key, 0.0, unit=Unit.Pixels)
    _set_percent(effect, Key.Noise.value, style, "noise", 0.0)
    _set_bool(effect, Key.AntiAlias.value, style, "anti_aliased", True)
    _set_contour(effect, style)
    if _changed(style, "technique"):
        technique = b"PrBL" if str(style.settings.get("technique")) == "precise" else b"SfBL"
        effect[Key.GlowTechnique.value] = Enumerated(Type.MatteTechnique.value, technique)
    _set_percent(effect, Key.InputRange.value, style, "range", 50.0)
    _set_percent(effect, Key.ShadingNoise.value, style, "jitter", 0.0)
    if style.kind == LayerStyleKind.INNER_GLOW and _changed(style, "source"):
        source = b"SrcC" if str(style.settings.get("source")) == "center" else b"SrcE"
        effect[Key.InnerGlowSource.value] = Enumerated(Type.InnerGlowSource.value, source)


def _decode_gradient(effect: Descriptor) -> GradientValue:
    descriptor = effect.get(Key.Gradient.value)
    if not isinstance(descriptor, Descriptor):
        return GradientValue.default()

    colors: list[dict[str, object]] = []
    color_midpoints: list[dict[str, object]] = []
    raw_colors = descriptor.get(Key.Colors.value, ())
    if isinstance(raw_colors, (DescriptorList, list, tuple)):
        for index, stop in enumerate(raw_colors):
            if not isinstance(stop, Descriptor):
                continue
            stop_id = f"psd-color-{index}"
            colors.append(
                {
                    "id": stop_id,
                    "position": _number(stop.get(Key.Location.value), 0.0) * 100.0 / 4096.0,
                    "color": _decode_color(stop.get(Key.Color.value), "#ffffff"),
                }
            )
        for index in range(max(0, len(colors) - 1)):
            raw_stop = raw_colors[index]
            color_midpoints.append(
                {
                    "left_stop_id": colors[index]["id"],
                    "right_stop_id": colors[index + 1]["id"],
                    "position": _number(raw_stop.get(Key.Midpoint.value), 50.0),
                }
            )

    opacities: list[dict[str, object]] = []
    opacity_midpoints: list[dict[str, object]] = []
    raw_opacities = descriptor.get(Key.Transparency.value, ())
    if isinstance(raw_opacities, (DescriptorList, list, tuple)):
        for index, stop in enumerate(raw_opacities):
            if not isinstance(stop, Descriptor):
                continue
            stop_id = f"psd-opacity-{index}"
            opacities.append(
                {
                    "id": stop_id,
                    "position": _number(stop.get(Key.Location.value), 0.0) * 100.0 / 4096.0,
                    "opacity": _number(stop.get(Key.Opacity.value), 100.0),
                }
            )
        for index in range(max(0, len(opacities) - 1)):
            raw_stop = raw_opacities[index]
            opacity_midpoints.append(
                {
                    "left_stop_id": opacities[index]["id"],
                    "right_stop_id": opacities[index + 1]["id"],
                    "position": _number(raw_stop.get(Key.Midpoint.value), 50.0),
                }
            )

    psd_type = _enum_value(effect.get(Key.Type.value), Enum.Linear.value)
    payload: dict[str, object] = {
        "version": 1,
        "type": _GRADIENT_TYPE_FROM_PSD.get(psd_type, GradientType.LINEAR.value),
        "angle": _number(effect.get(Key.Angle.value), 90.0),
        "reverse": _bool_value(effect.get(Key.Reverse.value), False),
        "color_stops": colors,
        "opacity_stops": opacities,
        "color_midpoints": color_midpoints,
        "opacity_midpoints": opacity_midpoints,
    }
    return GradientValue.from_dict(payload)


def _encode_gradient_descriptor(style: LayerStyle) -> Descriptor:
    gradient = GradientValue.from_dict(style.settings.get("gradient"))
    colors = DescriptorList()
    for index, stop in enumerate(gradient.color_stops):
        midpoint = 50.0
        if index < len(gradient.color_midpoints):
            midpoint = gradient.color_midpoints[index].position
        colors.append(
            Descriptor(
                name="Color Stop",
                classID=Klass.ColorStop.value,
                items={
                    Key.Color.value: _encode_color(stop.color),
                    Key.Type.value: Enumerated(Type.ColorStopType.value, Enum.UserStop.value),
                    Key.Location.value: Integer(round(stop.position * 4096.0 / 100.0)),
                    Key.Midpoint.value: Integer(round(midpoint)),
                },
            )
        )

    transparencies = DescriptorList()
    for index, stop in enumerate(gradient.opacity_stops):
        midpoint = 50.0
        if index < len(gradient.opacity_midpoints):
            midpoint = gradient.opacity_midpoints[index].position
        transparencies.append(
            Descriptor(
                name="Transparency Stop",
                classID=Klass.TransparencyStop.value,
                items={
                    Key.Opacity.value: UnitFloat(float(stop.opacity), Unit.Percent),
                    Key.Location.value: Integer(round(stop.position * 4096.0 / 100.0)),
                    Key.Midpoint.value: Integer(round(midpoint)),
                },
            )
        )
    return Descriptor(
        name="PicsForge Gradient",
        classID=Klass.Gradient.value,
        items={
            Key.Name.value: String("PicsForge Gradient"),
            b"GrdF": Enumerated(Type.GradientForm.value, Enum.CustomStops.value),
            b"Intr": Double(4096.0),
            Key.Colors.value: colors,
            Key.Transparency.value: transparencies,
        },
    )


def _set_gradient(effect: Descriptor, style: LayerStyle) -> None:
    if not _changed(style, "gradient"):
        return
    gradient = GradientValue.from_dict(style.settings.get("gradient"))
    original_payload = (
        style.psd_original_settings.get("gradient")
        if isinstance(style.psd_original_settings, dict)
        else None
    )
    original = GradientValue.from_dict(original_payload)
    is_new = style.psd_descriptor is None or not isinstance(original_payload, dict)

    # Angle/reverse/offset edits must not turn a preserved noise/Lab/CMYK
    # gradient into a newly-authored sRGB custom-stops gradient. Replace the
    # nested descriptor only when its actual stop/interpolation content was
    # edited; raw unsupported payload otherwise remains canonical.
    if is_new or _gradient_content_signature(gradient) != _gradient_content_signature(original):
        effect[Key.Gradient.value] = _encode_gradient_descriptor(style)
    if is_new or abs(float(gradient.angle) - float(original.angle)) > 1e-9:
        effect[Key.Angle.value] = UnitFloat(float(gradient.angle), Unit.Angle)
    if is_new or bool(gradient.reverse) != bool(original.reverse):
        effect[Key.Reverse.value] = Bool(bool(gradient.reverse))
    if is_new or gradient.gradient_type != original.gradient_type:
        effect[Key.Type.value] = Enumerated(
            Type.GradientType.value,
            _GRADIENT_TYPE_TO_PSD.get(gradient.gradient_type.value, Enum.Linear.value),
        )


def _gradient_content_signature(value: GradientValue) -> tuple[object, ...]:
    return (
        tuple((stop.position, stop.color) for stop in value.color_stops),
        tuple((stop.position, stop.opacity) for stop in value.opacity_stops),
        tuple(
            (midpoint.left_stop_id, midpoint.right_stop_id, midpoint.position)
            for midpoint in value.color_midpoints
        ),
        tuple(
            (midpoint.left_stop_id, midpoint.right_stop_id, midpoint.position)
            for midpoint in value.opacity_midpoints
        ),
        value.interpolation_curve,
        value.color_space,
        value.smooth_transitions,
    )


def _decode_contour(value: object) -> dict[str, object]:
    if not isinstance(value, Descriptor):
        return {"version": 1, "points": [{"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 1.0}]}
    curve = value.get(Key.Curve.value, ())
    points: list[dict[str, float]] = []
    if isinstance(curve, (DescriptorList, list, tuple)):
        for point in curve:
            if not isinstance(point, Descriptor):
                continue
            points.append(
                {
                    "x": max(0.0, min(1.0, _number(point.get(Key.Horizontal.value), 0.0) / 255.0)),
                    "y": max(0.0, min(1.0, _number(point.get(Key.Vertical.value), 0.0) / 255.0)),
                }
            )
    if len(points) < 2:
        points = [{"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 1.0}]
    return {"version": 1, "points": points}


def _set_contour(effect: Descriptor, style: LayerStyle) -> None:
    if not _changed(style, "contour"):
        return
    payload = style.settings.get("contour")
    points = payload.get("points", ()) if isinstance(payload, dict) else ()
    curve = DescriptorList()
    for raw in points:
        if not isinstance(raw, dict):
            continue
        curve.append(
            Descriptor(
                name="Curve Point",
                classID=Klass.CurvePoint.value,
                items={
                    Key.Horizontal.value: Double(float(raw.get("x", 0.0)) * 255.0),
                    Key.Vertical.value: Double(float(raw.get("y", 0.0)) * 255.0),
                    Key.Continuity.value: Bool(False),
                },
            )
        )
    if len(curve) < 2:
        curve = DescriptorList(
            [
                Descriptor(
                    classID=Klass.CurvePoint.value,
                    items={Key.Horizontal.value: Double(0.0), Key.Vertical.value: Double(0.0)},
                ),
                Descriptor(
                    classID=Klass.CurvePoint.value,
                    items={Key.Horizontal.value: Double(255.0), Key.Vertical.value: Double(255.0)},
                ),
            ]
        )
    effect[Key.TransferSpec.value] = Descriptor(
        name="PicsForge Contour",
        classID=Klass.ShapingCurve.value,
        items={Key.Name.value: String("PicsForge Contour"), Key.Curve.value: curve},
    )


def _decode_color(value: object, fallback: str) -> str:
    if not isinstance(value, Descriptor):
        return fallback
    red = _descriptor_number(value, Key.Red.value, -1.0)
    green = _descriptor_number(value, Key.Green.value, -1.0)
    blue = _descriptor_number(value, Key.Blue.value, -1.0)
    if min(red, green, blue) < 0:
        return fallback
    return f"#{round(red):02x}{round(green):02x}{round(blue):02x}"


def _encode_color(value: object) -> Descriptor:
    text = str(value).removeprefix("#")
    if len(text) != 6:
        text = "000000"
    try:
        red, green, blue = (int(text[index : index + 2], 16) for index in (0, 2, 4))
    except ValueError:
        red, green, blue = 0, 0, 0
    return Descriptor(
        name="RGB Color",
        classID=Klass.RGBColor.value,
        items={
            Key.Red.value: Double(float(red)),
            Key.Green.value: Double(float(green)),
            Key.Blue.value: Double(float(blue)),
        },
    )


def _set_color(effect: Descriptor, style: LayerStyle) -> None:
    if _changed(style, "color"):
        effect[Key.Color.value] = _encode_color(style.settings.get("color", "#000000"))


def _set_effect_blend(effect: Descriptor, style: LayerStyle) -> None:
    if not _changed(style, "blend_mode"):
        return
    name = str(style.settings.get("blend_mode", "normal"))
    effect[Key.Mode.value] = Enumerated(
        Type.BlendMode.value,
        _NAME_TO_EFFECT_BLEND.get(name, Enum.Normal.value),
    )


def _set_percent(
    effect: Descriptor,
    key: bytes,
    style: LayerStyle,
    setting: str,
    default: float,
    *,
    unit=Unit.Percent,
) -> None:
    if _changed(style, setting):
        effect[key] = UnitFloat(float(style.settings.get(setting, default)), unit)


def _set_pixels(effect: Descriptor, key: bytes, style: LayerStyle, setting: str, default: float) -> None:
    if _changed(style, setting):
        effect[key] = UnitFloat(float(style.settings.get(setting, default)), Unit.Pixels)


def _set_bool(
    effect: Descriptor,
    key: bytes,
    style: LayerStyle,
    setting: str,
    default: bool,
) -> None:
    if _changed(style, setting):
        effect[key] = Bool(bool(style.settings.get(setting, default)))


def _set_enum(
    effect: Descriptor,
    key: bytes,
    type_id: bytes,
    enum: bytes,
    style: LayerStyle,
    setting: str,
) -> None:
    if _changed(style, setting):
        effect[key] = Enumerated(type_id, enum)


def _changed(style: LayerStyle, setting: str) -> bool:
    if style.psd_descriptor is None:
        return True
    return style.settings.get(setting) != style.psd_original_settings.get(setting)


def _remove_supported_effects(root: Descriptor) -> None:
    for root_key in list(root):
        value = root[root_key]
        if isinstance(value, Descriptor) and bytes(value.classID) in _EFFECT_CLASS_TO_KIND:
            del root[root_key]
            continue
        if isinstance(value, DescriptorList):
            remaining = [
                item
                for item in value
                if not (isinstance(item, Descriptor) and bytes(item.classID) in _EFFECT_CLASS_TO_KIND)
            ]
            if not remaining:
                del root[root_key]
            elif len(remaining) == 1:
                root[root_key] = remaining[0]
            else:
                root[root_key] = DescriptorList(remaining)


def _find_effect_tag(layer):
    for tag in (
        Tag.OBJECT_BASED_EFFECTS_LAYER_INFO,
        Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V0,
        Tag.OBJECT_BASED_EFFECTS_LAYER_INFO_V1,
    ):
        if tag in layer.tagged_blocks:
            return tag
    return None


def _effect_name(kind: LayerStyleKind) -> str:
    return {
        LayerStyleKind.STROKE: "Stroke",
        LayerStyleKind.COLOR_OVERLAY: "Color Overlay",
        LayerStyleKind.GRADIENT_OVERLAY: "Gradient Overlay",
        LayerStyleKind.INNER_GLOW: "Inner Glow",
        LayerStyleKind.OUTER_GLOW: "Outer Glow",
        LayerStyleKind.DROP_SHADOW: "Drop Shadow",
    }[kind]


def _effect_blend_name(value: object) -> str:
    return _EFFECT_BLEND_TO_NAME.get(_enum_value(value, Enum.Normal.value), "normal")


def _descriptor_number(value: object, key: bytes, default: float) -> float:
    if not isinstance(value, Descriptor):
        return default
    return _number(value.get(key), default)


def _number(value: object, default: float) -> float:
    raw = getattr(value, "value", value)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return float(default)


def _bool_value(value: object, default: bool) -> bool:
    if value is None:
        return default
    return bool(getattr(value, "value", value))


def _enum_value(value: object, default: bytes) -> bytes:
    raw = getattr(value, "enum", default)
    try:
        return bytes(raw)
    except (TypeError, ValueError):
        return default


def _tag_value(tag: object) -> bytes:
    raw = getattr(tag, "value", tag)
    return bytes(raw)


def _clone(value):
    try:
        return deepcopy(value)
    except Exception:
        return value
