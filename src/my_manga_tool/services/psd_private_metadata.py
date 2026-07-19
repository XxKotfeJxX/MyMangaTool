from __future__ import annotations

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath
from psd_tools.constants import Tag
from psd_tools.psd.descriptor import Descriptor, DescriptorBlock, Integer, RawData
from psd_tools.psd.tagged_blocks import MetadataSetting, MetadataSettings

from ..models.layer import LayerModel
from ..models.layer_style import LayerStyle, LayerStyleKind
from ..models.text import (
    OpenTypeFeatures,
    TextAlignment,
    TextAntiAliasMode,
    TextContent,
    TextDirection,
    TextGeometry,
    TextLayerData,
    TextLayoutEngineKind,
    TextLayoutPreferences,
    TextStyle,
)


_CLASS_ID = b"pfMT"
_VERSION = 1
_MAX_JSON_BYTES = 8 * 1024 * 1024


def write_private_metadata(psd_layer, layer: LayerModel) -> None:
    payload = _layer_payload(layer)
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    descriptor = DescriptorBlock(
        name="PicsForge Layer Metadata",
        classID=_CLASS_ID,
        items={
            b"ver ": Integer(_VERSION),
            b"json": RawData(encoded),
        },
    )

    existing = psd_layer.tagged_blocks.get_data(Tag.METADATA_SETTING)
    settings = MetadataSettings(list(existing) if isinstance(existing, MetadataSettings) else [])
    replacement = MetadataSetting(
        signature=b"8BIM",
        key=b"cust",
        copy_on_sheet=True,
        data=descriptor,
    )
    for index, item in enumerate(settings):
        data = getattr(item, "data", None)
        if isinstance(data, Descriptor) and bytes(data.classID) == _CLASS_ID:
            settings[index] = replacement
            break
    else:
        settings.append(replacement)
    psd_layer.tagged_blocks.set_data(Tag.METADATA_SETTING, items=list(settings))


def read_private_metadata(psd_layer) -> dict[str, object] | None:
    settings = psd_layer.tagged_blocks.get_data(Tag.METADATA_SETTING)
    if not isinstance(settings, MetadataSettings):
        return None
    for item in settings:
        descriptor = getattr(item, "data", None)
        if not isinstance(descriptor, Descriptor) or bytes(descriptor.classID) != _CLASS_ID:
            continue
        raw = descriptor.get(b"json")
        value = getattr(raw, "value", raw)
        if not isinstance(value, (bytes, bytearray)) or len(value) > _MAX_JSON_BYTES:
            return None
        try:
            payload = json.loads(bytes(value).decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None
    return None


def apply_private_metadata(layer: LayerModel, payload: dict[str, object] | None) -> None:
    if not isinstance(payload, dict) or int(payload.get("version", 0) or 0) != _VERSION:
        return

    transform = payload.get("transform")
    if isinstance(transform, dict):
        layer.transform.center_x = _float(transform.get("center_x"), layer.transform.center_x)
        layer.transform.center_y = _float(transform.get("center_y"), layer.transform.center_y)
        layer.transform.width = _float(transform.get("width"), layer.transform.width)
        layer.transform.height = _float(transform.get("height"), layer.transform.height)
        layer.transform.rotation_degrees = _float(
            transform.get("rotation_degrees"), layer.transform.rotation_degrees
        )

    text_payload = payload.get("text")
    text = _decode_text(text_payload) if isinstance(text_payload, dict) else None
    if text is not None:
        layer.text = text
        layer.kind = "text"
    elif str(payload.get("kind", "")) == "pixel":
        layer.kind = "pixel"

    clip_payload = payload.get("clip_path")
    if isinstance(clip_payload, dict):
        layer.clip_path = _decode_path(clip_payload)

    styles_payload = payload.get("styles")
    if isinstance(styles_payload, dict):
        _merge_styles(layer, styles_payload)


def text_model_digest(text: TextLayerData | None) -> str:
    if text is None:
        return ""
    encoded = json.dumps(
        _encode_text(text),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _layer_payload(layer: LayerModel) -> dict[str, object]:
    return {
        "version": _VERSION,
        "kind": layer.kind,
        "transform": {
            "center_x": layer.transform.center_x,
            "center_y": layer.transform.center_y,
            "width": layer.transform.width,
            "height": layer.transform.height,
            "rotation_degrees": layer.transform.rotation_degrees,
        },
        "text": _encode_text(layer.text),
        "clip_path": _encode_path(layer.clip_path),
        "styles": {
            "visible": layer.styles.visible,
            "scale_percent": layer.styles.scale_percent,
            "items": [
                {
                    "id": style.id,
                    "kind": style.kind.value,
                    "enabled": style.enabled,
                    "visible": style.visible,
                    "settings": _json_value(style.settings),
                }
                for style in layer.styles.styles
            ],
        },
    }


def _encode_text(text: TextLayerData | None) -> dict[str, object] | None:
    if text is None:
        return None
    style = text.style
    geometry = text.geometry
    layout = text.layout
    return {
        "content": text.content.text,
        "revision": text.content.revision,
        "style": {
            "font_family": style.font_family,
            "font_path": str(style.font_path) if style.font_path is not None else None,
            "font_style": style.font_style,
            "font_size": style.font_size,
            "color": style.color.name(QColor.NameFormat.HexArgb),
            "tracking": style.tracking,
            "leading": style.leading,
            "vertical_scale": style.vertical_scale,
            "horizontal_scale": style.horizontal_scale,
            "baseline_shift": style.baseline_shift,
            "bold": style.bold,
            "italic": style.italic,
            "underline": style.underline,
            "strikeout": style.strikeout,
            "capitalization": style.capitalization,
            "script": style.script,
            "anti_alias": style.anti_alias.value,
        },
        "geometry": {
            "x": geometry.box.x(),
            "y": geometry.box.y(),
            "width": geometry.box.width(),
            "height": geometry.box.height(),
            "alignment": geometry.alignment.value,
            "direction": geometry.direction.value,
            "padding": geometry.padding,
            "indent_left": geometry.indent_left,
            "indent_right": geometry.indent_right,
            "first_line_indent": geometry.first_line_indent,
            "space_before": geometry.space_before,
            "space_after": geometry.space_after,
            "paragraph_mode": geometry.paragraph_mode,
        },
        "layout": {
            "engine": layout.engine.value,
            "language": layout.language,
            "hyphenation": layout.hyphenation,
            "kerning_mode": layout.kerning_mode,
            "kerning_value": layout.kerning_value,
            "ligatures": layout.features.ligatures,
            "kerning": layout.features.kerning,
            "contextual_alternates": layout.features.contextual_alternates,
        },
    }


def _decode_text(payload: dict[str, object]) -> TextLayerData | None:
    style_payload = payload.get("style")
    geometry_payload = payload.get("geometry")
    layout_payload = payload.get("layout")
    if not isinstance(style_payload, dict) or not isinstance(geometry_payload, dict):
        return None
    if not isinstance(layout_payload, dict):
        layout_payload = {}

    color = QColor(str(style_payload.get("color", "#ff111111")))
    if not color.isValid():
        color = QColor("#111111")
    font_path_value = style_payload.get("font_path")
    font_path = Path(str(font_path_value)) if font_path_value else None
    style = TextStyle(
        font_family=str(style_payload.get("font_family", "Segoe UI")),
        font_path=font_path,
        font_style=(
            str(style_payload["font_style"])
            if style_payload.get("font_style")
            else None
        ),
        font_size=max(1.0, _float(style_payload.get("font_size"), 36.0)),
        color=color,
        tracking=_float(style_payload.get("tracking"), 0.0),
        leading=(
            None
            if style_payload.get("leading") is None
            else _float(style_payload.get("leading"), 0.0)
        ),
        vertical_scale=max(1.0, _float(style_payload.get("vertical_scale"), 100.0)),
        horizontal_scale=max(1.0, _float(style_payload.get("horizontal_scale"), 100.0)),
        baseline_shift=_float(style_payload.get("baseline_shift"), 0.0),
        bold=bool(style_payload.get("bold", False)),
        italic=bool(style_payload.get("italic", False)),
        underline=bool(style_payload.get("underline", False)),
        strikeout=bool(style_payload.get("strikeout", False)),
        capitalization=str(style_payload.get("capitalization", "normal")),
        script=str(style_payload.get("script", "normal")),
        anti_alias=_enum_or(
            TextAntiAliasMode,
            style_payload.get("anti_alias"),
            TextAntiAliasMode.SMOOTH,
        ),
    )
    geometry = TextGeometry(
        box=QRectF(
            _float(geometry_payload.get("x"), 0.0),
            _float(geometry_payload.get("y"), 0.0),
            max(1.0, _float(geometry_payload.get("width"), 1.0)),
            max(1.0, _float(geometry_payload.get("height"), 1.0)),
        ),
        alignment=_enum_or(
            TextAlignment,
            geometry_payload.get("alignment"),
            TextAlignment.LEFT,
        ),
        direction=_enum_or(
            TextDirection,
            geometry_payload.get("direction"),
            TextDirection.AUTO,
        ),
        padding=max(0.0, _float(geometry_payload.get("padding"), 0.0)),
        indent_left=_float(geometry_payload.get("indent_left"), 0.0),
        indent_right=_float(geometry_payload.get("indent_right"), 0.0),
        first_line_indent=_float(geometry_payload.get("first_line_indent"), 0.0),
        space_before=max(0.0, _float(geometry_payload.get("space_before"), 0.0)),
        space_after=max(0.0, _float(geometry_payload.get("space_after"), 0.0)),
        paragraph_mode=str(geometry_payload.get("paragraph_mode", "left")),
    )
    layout = TextLayoutPreferences(
        engine=_enum_or(
            TextLayoutEngineKind,
            layout_payload.get("engine"),
            TextLayoutEngineKind.WORLD_READY,
        ),
        language=str(layout_payload.get("language", "uk")),
        hyphenation=bool(layout_payload.get("hyphenation", False)),
        kerning_mode=str(layout_payload.get("kerning_mode", "metrics")),
        kerning_value=_float(layout_payload.get("kerning_value"), 0.0),
        features=OpenTypeFeatures(
            ligatures=bool(layout_payload.get("ligatures", True)),
            kerning=bool(layout_payload.get("kerning", True)),
            contextual_alternates=bool(
                layout_payload.get("contextual_alternates", True)
            ),
        ),
    )
    return TextLayerData(
        content=TextContent(
            str(payload.get("content", "")),
            max(0, int(payload.get("revision", 0) or 0)),
        ),
        style=style,
        geometry=geometry,
        layout=layout,
    )


def _encode_path(path: QPainterPath | None) -> dict[str, object] | None:
    if path is None or path.isEmpty():
        return None
    return {
        "fill_rule": int(path.fillRule().value),
        "elements": [
            {
                "type": int(path.elementAt(index).type.value),
                "x": path.elementAt(index).x,
                "y": path.elementAt(index).y,
            }
            for index in range(path.elementCount())
        ],
    }


def _decode_path(payload: dict[str, object]) -> QPainterPath | None:
    elements = payload.get("elements")
    if not isinstance(elements, list) or not elements:
        return None
    path = QPainterPath()
    index = 0
    while index < len(elements):
        item = elements[index]
        if not isinstance(item, dict):
            index += 1
            continue
        element_type = int(item.get("type", 0) or 0)
        x = _float(item.get("x"), 0.0)
        y = _float(item.get("y"), 0.0)
        if element_type == int(QPainterPath.ElementType.MoveToElement.value):
            path.moveTo(x, y)
        elif element_type == int(QPainterPath.ElementType.LineToElement.value):
            path.lineTo(x, y)
        elif element_type == int(QPainterPath.ElementType.CurveToElement.value) and index + 2 < len(elements):
            control_2 = elements[index + 1]
            end = elements[index + 2]
            if isinstance(control_2, dict) and isinstance(end, dict):
                path.cubicTo(
                    x,
                    y,
                    _float(control_2.get("x"), x),
                    _float(control_2.get("y"), y),
                    _float(end.get("x"), x),
                    _float(end.get("y"), y),
                )
                index += 2
        index += 1
    try:
        path.setFillRule(Qt.FillRule(int(payload.get("fill_rule", 0) or 0)))
    except ValueError:
        pass
    return path if not path.isEmpty() else None


def _merge_styles(layer: LayerModel, payload: dict[str, object]) -> None:
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        return
    available: dict[LayerStyleKind, list[LayerStyle]] = {}
    for style in layer.styles.styles:
        available.setdefault(style.kind, []).append(style)

    merged: list[LayerStyle] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        try:
            kind = LayerStyleKind(str(item.get("kind")))
        except ValueError:
            continue
        style = available.get(kind, []).pop(0) if available.get(kind) else LayerStyle(kind=kind)
        raw_settings = item.get("settings")
        if isinstance(raw_settings, dict):
            style.settings.update(deepcopy(raw_settings))
        style.enabled = bool(item.get("enabled", style.enabled))
        style.visible = bool(item.get("visible", style.visible))
        if item.get("id"):
            style.id = str(item["id"])
        if style.psd_descriptor is not None:
            style.psd_original_settings = deepcopy(style.settings)
            style.psd_original_enabled = style.enabled
        merged.append(style)
    layer.styles.styles = merged
    layer.styles.visible = bool(payload.get("visible", layer.styles.visible))
    layer.styles.scale_percent = _float(
        payload.get("scale_percent"), layer.styles.scale_percent
    )


def _json_value(value: object):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    enum_value = getattr(value, "value", None)
    if isinstance(enum_value, (str, int, float, bool)):
        return enum_value
    return str(value)


def _float(value: object, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(fallback)


def _enum_or(enum_class, value: object, fallback):
    try:
        return enum_class(str(value))
    except ValueError:
        return fallback
