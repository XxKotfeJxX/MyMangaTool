from __future__ import annotations

from hashlib import sha256

from PIL import Image, ImageChops, ImageFilter, ImageOps
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath
from psd_tools.constants import BlendMode

from ..models.psd import PsdLayerMask
from ..models.text import (
    TextAlignment,
    TextContent,
    TextDirection,
    TextGeometry,
    TextLayerData,
    TextLayoutPreferences,
    TextStyle,
)
from ..utils.qt_image import pil_mask_to_qimage, qimage_to_pil_mask


_BLEND_NAME_TO_MODE = {mode.name.lower(): mode for mode in BlendMode}
_BLEND_NAME_TO_MODE.update(
    {
        "pass_through": BlendMode.PASS_THROUGH,
        "linear_dodge": BlendMode.LINEAR_DODGE,
        "linear_burn": BlendMode.LINEAR_BURN,
        "color_dodge": BlendMode.COLOR_DODGE,
        "color_burn": BlendMode.COLOR_BURN,
        "soft_light": BlendMode.SOFT_LIGHT,
        "hard_light": BlendMode.HARD_LIGHT,
        "vivid_light": BlendMode.VIVID_LIGHT,
        "linear_light": BlendMode.LINEAR_LIGHT,
        "pin_light": BlendMode.PIN_LIGHT,
        "hard_mix": BlendMode.HARD_MIX,
        "darker_color": BlendMode.DARKER_COLOR,
        "lighter_color": BlendMode.LIGHTER_COLOR,
    }
)

_MAX_VECTOR_PREVIEW_EDGE = 2048


def decode_blend_mode(value: object, fallback: str = "normal") -> str:
    try:
        mode = value if isinstance(value, BlendMode) else BlendMode(value)
    except (TypeError, ValueError):
        return fallback
    return mode.name.lower()


def encode_blend_mode(value: object, fallback: BlendMode = BlendMode.NORMAL) -> BlendMode:
    return _BLEND_NAME_TO_MODE.get(str(value).strip().lower(), fallback)


def qimage_digest(image: QImage) -> str:
    if image.isNull():
        return ""
    normalized = image.convertToFormat(QImage.Format.Format_RGBA8888)
    digest = sha256()
    digest.update(normalized.width().to_bytes(4, "big", signed=False))
    digest.update(normalized.height().to_bytes(4, "big", signed=False))
    # hashlib accepts Qt's read-only buffer directly.  Avoid materializing a
    # second full image merely to detect whether a PSD layer changed.
    digest.update(normalized.constBits())
    return digest.hexdigest()


def decode_layer_mask(item) -> PsdLayerMask | None:
    has_vector = _safe_bool_call(item, "has_vector_mask")
    source_mask = getattr(item, "mask", None)
    if source_mask is None and not has_vector:
        return None

    raw_image = QImage()
    effective_image = QImage()
    has_user = False
    background = 0
    disabled = False
    invert = False
    relative = False
    left = int(getattr(item, "left", 0))
    top = int(getattr(item, "top", 0))
    user_density = 100.0
    user_feather = 0.0
    vector_density = 100.0
    vector_feather = 0.0

    if source_mask is not None:
        # ``Mask.left/top/background_color`` intentionally switch to the
        # combined real-mask values when one exists. The pixels requested
        # below with ``real=False`` are the *user* channel, so pair them with
        # the original user-mask record instead. Mixing the two bboxes shifts
        # the editable mask and corrupts it on the next export.
        data = getattr(source_mask, "data", None)
        background = int(_raw_mask_value(data, "background_color", 0))
        left = int(_raw_mask_value(data, "left", left))
        top = int(_raw_mask_value(data, "top", top))
        flags = getattr(data, "flags", None)
        disabled = bool(getattr(flags, "mask_disabled", False))
        invert = bool(getattr(flags, "invert_mask", False))
        relative = bool(getattr(flags, "pos_relative_to_layer", False))
        parameters = getattr(data, "parameters", None)
        if parameters is not None:
            user_density = _density_percent(getattr(parameters, "user_mask_density", None))
            user_feather = float(getattr(parameters, "user_mask_feather", 0.0) or 0.0)
            vector_density = _density_percent(getattr(parameters, "vector_mask_density", None))
            vector_feather = float(getattr(parameters, "vector_mask_feather", 0.0) or 0.0)

        try:
            raw = source_mask.topil(real=False, layer_sized=False)
        except Exception:
            raw = None
        if raw is not None:
            raw = raw.convert("L")
            has_user = True
            raw_image = pil_mask_to_qimage(raw)
            effective = _layer_sized_mask(
                raw,
                item,
                left,
                top,
                background,
                invert,
                user_density,
                user_feather,
            )
            effective_image = pil_mask_to_qimage(effective)

        # A stored real mask is Photoshop's combined pixel/vector result and
        # is a better preview than rebuilding paths (which needs optional
        # aggdraw). Keep the user channel above for native re-export.
        try:
            if source_mask.has_real():
                combined = source_mask.topil(real=True, layer_sized=True)
                if combined is not None:
                    effective_image = pil_mask_to_qimage(combined.convert("L"))
        except Exception:
            pass

    # A vector-only layer has no -2 user-mask channel for ``Mask.topil`` to
    # expose. Rasterize just a capped, layer-local preview for the canvas; the
    # original vector-mask tagged block stays untouched on PsdLayerMetadata
    # and is therefore still the canonical data used by pass-through export.
    if has_vector and effective_image.isNull():
        vector_mask = _safe_value(item, "vector_mask")
        if vector_mask is not None:
            disabled = bool(getattr(vector_mask, "disabled", disabled))
            vector_preview = _vector_mask_preview(
                item,
                vector_mask,
                vector_density,
                vector_feather,
            )
            if not vector_preview.isNull():
                effective_image = vector_preview

    # Some files carry separate user and vector masks without a pre-rendered
    # real channel. Combine their lightweight previews only for display; the
    # raw user pixels and vector descriptors remain separate and unchanged.
    elif has_vector and not _safe_bool_call(source_mask, "has_real"):
        vector_mask = _safe_value(item, "vector_mask")
        if vector_mask is not None and not bool(getattr(vector_mask, "disabled", False)):
            vector_preview = _vector_mask_preview(
                item,
                vector_mask,
                vector_density,
                vector_feather,
            )
            if not vector_preview.isNull():
                user_preview = qimage_to_pil_mask(effective_image)
                vector_pil = qimage_to_pil_mask(vector_preview)
                if vector_pil.size != user_preview.size:
                    vector_pil = vector_pil.resize(user_preview.size, Image.Resampling.LANCZOS)
                effective_image = pil_mask_to_qimage(
                    ImageChops.multiply(user_preview, vector_pil)
                )

    return PsdLayerMask(
        image=raw_image,
        effective_image=effective_image,
        offset_x=left,
        offset_y=top,
        background_color=background,
        disabled=disabled,
        invert=invert,
        relative_to_layer=relative,
        user_density=user_density,
        user_feather=user_feather,
        vector_density=vector_density,
        vector_feather=vector_feather,
        has_user_mask=has_user,
        has_vector_mask=has_vector,
    )


def decode_text_layer(item, image: QImage) -> TextLayerData | None:
    try:
        text = str(item.text).replace("\r", "\n")
    except Exception:
        return None

    style = TextStyle()
    alignment = TextAlignment.LEFT
    paragraph_mode = "left"
    direction = TextDirection.AUTO
    hyphenation = False
    indent_left = 0.0
    indent_right = 0.0
    first_line_indent = 0.0
    space_before = 0.0
    space_after = 0.0
    kerning_mode = "metrics"
    kerning_value = 0.0
    language = "uk"
    try:
        typesetting = item.typesetting
        runs = typesetting.runs
        if runs:
            source_style = runs[0].style
            font = source_style.font
            if font is not None:
                style.font_family = font.family or font.postscript_name or style.font_family
                style.font_style = font.style or None
                font_style = (style.font_style or "").lower()
                style.bold = source_style.faux_bold or "bold" in font_style
                style.italic = source_style.faux_italic or "italic" in font_style
            style.font_size = max(1.0, float(source_style.font_size))
            style.tracking = float(source_style.tracking) / 1000.0 * style.font_size
            style.leading = None if source_style.auto_leading else float(source_style.leading)
            style.underline = bool(source_style.underline)
            style.strikeout = bool(source_style.strikethrough)
            style.horizontal_scale = max(1.0, float(source_style.horizontal_scale) * 100.0)
            style.vertical_scale = max(1.0, float(source_style.vertical_scale) * 100.0)
            style.baseline_shift = float(source_style.baseline_shift)
            caps = getattr(source_style.font_caps, "name", "NORMAL")
            style.capitalization = {
                "ALL_CAPS": "all_caps",
                "SMALL_CAPS": "small_caps",
            }.get(caps, "normal")
            baseline = getattr(source_style.font_baseline, "name", "NORMAL")
            style.script = {
                "SUPERSCRIPT": "superscript",
                "SUBSCRIPT": "subscript",
            }.get(baseline, "normal")
            if source_style.auto_kerning:
                kerning_mode = "metrics"
            else:
                kerning_mode = "numeric"
                kerning_value = float(source_style.kerning)
            language = f"psd:{int(source_style.language)}"
            color = source_style.fill_color
            if color is not None and len(color) >= 4:
                # EngineData exposes ARGB in the 0..1 range.
                style.color = QColor.fromRgbF(
                    _clamp01(color[1]),
                    _clamp01(color[2]),
                    _clamp01(color[3]),
                    _clamp01(color[0]),
                )
        paragraphs = typesetting.paragraphs
        if paragraphs:
            paragraph_style = paragraphs[0].style
            justification = getattr(paragraph_style.justification, "name", "LEFT")
            if justification == "RIGHT":
                alignment = TextAlignment.RIGHT
            elif justification == "CENTER":
                alignment = TextAlignment.CENTER
            elif justification.startswith("JUSTIFY"):
                alignment = TextAlignment.JUSTIFY
            paragraph_mode = {
                "LEFT": "left",
                "CENTER": "center",
                "RIGHT": "right",
                "JUSTIFY_LAST_LEFT": "justify_left",
                "JUSTIFY_LAST_CENTER": "justify_center",
                "JUSTIFY_LAST_RIGHT": "justify_right",
                "JUSTIFY_ALL": "justify_all",
            }.get(justification, alignment.value)
            indent_left = float(paragraph_style.start_indent)
            indent_right = float(paragraph_style.end_indent)
            first_line_indent = float(paragraph_style.first_line_indent)
            space_before = max(0.0, float(paragraph_style.space_before))
            space_after = max(0.0, float(paragraph_style.space_after))
            hyphenation = bool(paragraph_style.auto_hyphenate)
        writing = getattr(typesetting.writing_direction, "name", "")
        if writing.startswith("VERTICAL"):
            direction = TextDirection.TOP_TO_BOTTOM
        elif writing:
            direction = TextDirection.LEFT_TO_RIGHT
    except Exception:
        # The raw TySh descriptor remains attached for lossless round-trip;
        # malformed or exotic EngineData should not block opening the PSD.
        pass

    width = max(1, image.width())
    height = max(1, image.height())
    return TextLayerData(
        content=TextContent(text),
        style=style,
        geometry=TextGeometry(
            box=QRectF(0.0, 0.0, float(width), float(height)),
            alignment=alignment,
            direction=direction,
            indent_left=indent_left,
            indent_right=indent_right,
            first_line_indent=first_line_indent,
            space_before=space_before,
            space_after=space_after,
            paragraph_mode=paragraph_mode,
        ),
        layout=TextLayoutPreferences(
            language=language,
            hyphenation=hyphenation,
            kerning_mode=kerning_mode,
            kerning_value=kerning_value,
        ),
    )


def _layer_sized_mask(
    raw: Image.Image,
    item,
    mask_left: int,
    mask_top: int,
    background: int,
    invert: bool,
    density_percent: float,
    feather: float,
) -> Image.Image:
    width = max(1, int(getattr(item, "width", raw.width)))
    height = max(1, int(getattr(item, "height", raw.height)))
    result = Image.new("L", (width, height), max(0, min(255, int(background))))
    result.paste(
        raw,
        (
            mask_left - int(getattr(item, "left", 0)),
            mask_top - int(getattr(item, "top", 0)),
        ),
    )
    if invert:
        result = ImageOps.invert(result)
    if density_percent < 100.0:
        density = max(0.0, density_percent / 100.0)
        result = result.point(lambda value: round(255.0 - (255.0 - value) * density))
    if feather > 0.0:
        result = result.filter(ImageFilter.GaussianBlur(radius=float(feather)))
    return result


def _vector_mask_preview(
    item,
    vector_mask,
    density_percent: float,
    feather: float,
) -> QImage:
    """Rasterize a vector mask into a bounded, non-canonical canvas preview."""

    layer_width = max(1, int(getattr(item, "width", 1)))
    layer_height = max(1, int(getattr(item, "height", 1)))
    scale = min(
        1.0,
        _MAX_VECTOR_PREVIEW_EDGE / layer_width,
        _MAX_VECTOR_PREVIEW_EDGE / layer_height,
    )
    width = max(1, round(layer_width * scale))
    height = max(1, round(layer_height * scale))
    document = getattr(item, "_psd", None)
    document_width = max(1, int(getattr(document, "width", layer_width)))
    document_height = max(1, int(getattr(document, "height", layer_height)))
    layer_left = int(getattr(item, "left", 0))
    layer_top = int(getattr(item, "top", 0))

    full_path = QPainterPath()
    full_path.addRect(0.0, 0.0, float(width), float(height))
    result = QPainterPath()
    groups: list[tuple[int, list[object]]] = []
    try:
        subpaths = list(vector_mask.paths)
    except Exception:
        return QImage()

    for subpath in subpaths:
        operation = int(getattr(subpath, "operation", 1))
        if operation == -1 and groups:
            groups[-1][1].append(subpath)
        else:
            groups.append((operation, [subpath]))

    first = True
    for operation, grouped_subpaths in groups:
        shape = QPainterPath()
        shape.setFillRule(Qt.FillRule.OddEvenFill)
        for subpath in grouped_subpaths:
            _append_vector_subpath(
                shape,
                subpath,
                document_width,
                document_height,
                layer_left,
                layer_top,
                scale,
            )

        if first and operation in (2, 3):
            result = QPainterPath(full_path)
        if operation == 0:  # Exclude / symmetric difference.
            overlap = result.intersected(shape)
            result = result.united(shape).subtracted(overlap)
        elif operation == 2:
            result = result.subtracted(shape)
        elif operation == 3:
            result = result.intersected(shape)
        else:  # Combine/union, including unknown forward-compatible values.
            result = result.united(shape)
        first = False

    if not groups and bool(getattr(vector_mask, "initial_fill_rule", 0)):
        result = QPainterPath(full_path)
    if bool(getattr(vector_mask, "inverted", False)):
        result = full_path.subtracted(result)

    preview = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    preview.fill(Qt.GlobalColor.transparent)
    painter = QPainter(preview)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.fillPath(result, QColor(255, 255, 255, 255))
    painter.end()

    mask = qimage_to_pil_mask(preview)
    if density_percent < 100.0:
        density = max(0.0, density_percent / 100.0)
        mask = mask.point(lambda value: round(255.0 - (255.0 - value) * density))
    if feather > 0.0:
        mask = mask.filter(ImageFilter.GaussianBlur(radius=float(feather) * scale))
    return pil_mask_to_qimage(mask)


def _append_vector_subpath(
    destination: QPainterPath,
    subpath,
    document_width: int,
    document_height: int,
    layer_left: int,
    layer_top: int,
    scale: float,
) -> None:
    try:
        knots = list(subpath)
    except Exception:
        return
    if not knots:
        return

    def point(pair) -> tuple[float, float]:
        return (
            (float(pair[1]) * document_width - layer_left) * scale,
            (float(pair[0]) * document_height - layer_top) * scale,
        )

    path = QPainterPath()
    path.moveTo(*point(knots[0].anchor))
    try:
        closed = bool(subpath.is_closed())
    except Exception:
        closed = False
    pairs = zip(knots, knots[1:] + knots[:1]) if closed else zip(knots, knots[1:])
    for current, following in pairs:
        control_1 = point(current.leaving)
        control_2 = point(following.preceding)
        anchor = point(following.anchor)
        path.cubicTo(*control_1, *control_2, *anchor)
    if closed:
        path.closeSubpath()
    destination.addPath(path)


def _raw_mask_value(data, name: str, fallback: object) -> object:
    if data is None:
        return fallback
    value = getattr(data, name, None)
    return fallback if value is None else value


def _safe_value(item, name: str):
    try:
        return getattr(item, name, None)
    except Exception:
        return None


def _density_percent(value: object) -> float:
    if value is None:
        return 100.0
    try:
        return max(0.0, min(100.0, float(value) * 100.0 / 255.0))
    except (TypeError, ValueError):
        return 100.0


def _safe_bool_call(item, name: str) -> bool:
    method = getattr(item, name, None)
    try:
        return bool(method()) if callable(method) else False
    except Exception:
        return False


def _clamp01(value: object) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.0
