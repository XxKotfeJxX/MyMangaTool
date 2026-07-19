from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from math import isfinite

from PySide6.QtGui import QColor

from .gradient import GradientValue
from .layer_style import LayerStyleKind


GLOW_KINDS = frozenset({LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW})
GLOW_BLEND_MODES: tuple[tuple[str, str], ...] = (
    ("Звичайний", "normal"),
    ("Множення", "multiply"),
    ("Екран", "screen"),
    ("Перекриття", "overlay"),
    ("Освітлення основи", "color_dodge"),
    ("Лінійне освітлення", "linear_dodge"),
)
GLOW_TECHNIQUES: tuple[tuple[str, str], ...] = (
    ("М'якше", "softer"),
    ("Точне", "precise"),
)
GLOW_FILL_TYPES: tuple[tuple[str, str], ...] = (
    ("Суцільний", "solid"),
    ("Градієнт", "gradient"),
)
GLOW_SOURCES: tuple[tuple[str, str], ...] = (
    ("Від краю", "edge"),
    ("Від центру", "center"),
)

DEFAULT_GLOW_CONTOUR: dict[str, object] = {
    "version": 1,
    "points": [
        {"x": 0.0, "y": 0.0},
        {"x": 1.0, "y": 1.0},
    ],
}

# Presets remain ordinary contour payloads. Imported/custom payloads that do
# not match one of these are kept verbatim by the UI and shown as "Custom".
GLOW_CONTOUR_PRESETS: tuple[tuple[str, str, dict[str, object]], ...] = (
    ("Лінійний", "linear", DEFAULT_GLOW_CONTOUR),
    (
        "М'яка дуга",
        "soft_arc",
        {
            "version": 1,
            "points": [
                {"x": 0.0, "y": 0.0},
                {"x": 0.35, "y": 0.62},
                {"x": 0.7, "y": 0.9},
                {"x": 1.0, "y": 1.0},
            ],
        },
    ),
    (
        "Конус",
        "cone",
        {
            "version": 1,
            "points": [
                {"x": 0.0, "y": 0.0},
                {"x": 0.5, "y": 1.0},
                {"x": 1.0, "y": 0.0},
            ],
        },
    ),
    (
        "Кільця",
        "rings",
        {
            "version": 1,
            "points": [
                {"x": 0.0, "y": 0.0},
                {"x": 0.22, "y": 1.0},
                {"x": 0.48, "y": 0.0},
                {"x": 0.74, "y": 1.0},
                {"x": 1.0, "y": 0.0},
            ],
        },
    ),
)


def default_glow_settings(kind: LayerStyleKind | str) -> dict[str, object]:
    normalized_kind = _glow_kind(kind)
    settings: dict[str, object] = {
        "opacity": 75,
        "blend_mode": "screen",
        "technique": "softer",
        "fill_type": "solid",
        "color": "#36c28f",
        "gradient": _default_glow_gradient(),
        "size": 12.0,
        "range": 50,
        "noise": 0,
        "jitter": 0,
        "contour": deepcopy(DEFAULT_GLOW_CONTOUR),
        "anti_aliased": True,
        # Hidden for now, but stored per effect so transforms/importers do not
        # have to discard fractional or non-default style scaling.
        "style_scale_percent": 100.0,
    }
    if normalized_kind == LayerStyleKind.OUTER_GLOW:
        settings["spread"] = 0
    else:
        settings.update({"choke": 0, "source": "edge"})
    return settings


def normalize_glow_settings(
    kind: LayerStyleKind | str,
    settings: Mapping[str, object] | object,
) -> dict[str, object]:
    normalized_kind = _glow_kind(kind)
    source = settings if isinstance(settings, Mapping) else {}
    defaults = default_glow_settings(normalized_kind)
    gradient_payload = source.get("gradient")
    if not isinstance(gradient_payload, Mapping):
        gradient_payload = defaults["gradient"]

    result: dict[str, object] = {
        "opacity": _percent(source.get("opacity"), int(defaults["opacity"])),
        "blend_mode": _choice(
            source.get("blend_mode"),
            {value for _label, value in GLOW_BLEND_MODES},
            str(defaults["blend_mode"]),
        ),
        "technique": _choice(
            source.get("technique"),
            {value for _label, value in GLOW_TECHNIQUES},
            str(defaults["technique"]),
        ),
        "fill_type": _choice(
            source.get("fill_type"),
            {value for _label, value in GLOW_FILL_TYPES},
            str(defaults["fill_type"]),
        ),
        "color": _color_name(source.get("color"), str(defaults["color"])),
        "gradient": GradientValue.from_dict(gradient_payload).to_dict(),
        "size": _non_negative_float(source.get("size"), float(defaults["size"])),
        "range": _percent(source.get("range"), int(defaults["range"]), minimum=1),
        "noise": _percent(source.get("noise"), int(defaults["noise"])),
        "jitter": _percent(source.get("jitter"), int(defaults["jitter"])),
        "contour": normalize_glow_contour(source.get("contour")),
        "anti_aliased": _boolean(
            source.get("anti_aliased", source.get("anti_alias", defaults["anti_aliased"])),
            bool(defaults["anti_aliased"]),
        ),
        "style_scale_percent": _non_negative_float(
            source.get("style_scale_percent"),
            float(defaults["style_scale_percent"]),
        ),
    }

    if normalized_kind == LayerStyleKind.OUTER_GLOW:
        result["spread"] = _percent(source.get("spread"), int(defaults["spread"]))
    else:
        result["choke"] = _percent(source.get("choke"), int(defaults["choke"]))
        result["source"] = _choice(
            source.get("source"),
            {value for _label, value in GLOW_SOURCES},
            str(defaults["source"]),
        )
    return result


def normalize_glow_contour(payload: object) -> dict[str, object]:
    if not isinstance(payload, Mapping):
        return deepcopy(DEFAULT_GLOW_CONTOUR)
    raw_points = payload.get("points")
    if not isinstance(raw_points, (list, tuple)) or len(raw_points) < 2:
        return deepcopy(DEFAULT_GLOW_CONTOUR)

    points: list[dict[str, float]] = []
    for raw_point in raw_points:
        if not isinstance(raw_point, Mapping):
            return deepcopy(DEFAULT_GLOW_CONTOUR)
        x = _finite_float(raw_point.get("x"))
        y = _finite_float(raw_point.get("y"))
        if x is None or y is None:
            return deepcopy(DEFAULT_GLOW_CONTOUR)
        points.append({"x": _clamp(x, 0.0, 1.0), "y": _clamp(y, 0.0, 1.0)})

    # x defines the transfer-function domain and must be ordered. y is kept
    # completely unconstrained in ordering so ring/non-monotonic contours
    # survive normalization and UI round-trips exactly.
    points.sort(key=lambda point: point["x"])
    if points[-1]["x"] - points[0]["x"] <= 1e-9:
        return deepcopy(DEFAULT_GLOW_CONTOUR)
    return {"version": 1, "points": points}


def effective_glow_size(settings: Mapping[str, object] | object) -> float:
    source = settings if isinstance(settings, Mapping) else {}
    size = _non_negative_float(source.get("size"), 0.0)
    scale = _non_negative_float(source.get("style_scale_percent"), 100.0)
    return size * scale / 100.0


def glow_padding(settings: Mapping[str, object] | object) -> float:
    source = settings if isinstance(settings, Mapping) else {}
    # An inner glow is clipped to the source alpha and never expands bounds.
    if "choke" in source or "source" in source:
        return 0.0
    size = effective_glow_size(source)
    if size <= 0.0:
        return 0.0
    # Softer uses sigma=softRadius/3, so its 3-sigma tail still fits within
    # Size. Two logical pixels cover antialiasing without doubling buffers.
    return size + 2.0


def contour_preset_id(contour: object) -> str | None:
    normalized = normalize_glow_contour(contour)
    for _label, preset_id, preset in GLOW_CONTOUR_PRESETS:
        if normalized == normalize_glow_contour(preset):
            return preset_id
    return None


def contour_for_preset(preset_id: str) -> dict[str, object] | None:
    for _label, candidate_id, preset in GLOW_CONTOUR_PRESETS:
        if candidate_id == preset_id:
            return deepcopy(normalize_glow_contour(preset))
    return None


def _glow_kind(kind: LayerStyleKind | str) -> LayerStyleKind:
    try:
        normalized = kind if isinstance(kind, LayerStyleKind) else LayerStyleKind(str(kind))
    except ValueError as error:
        raise ValueError(f"Unsupported glow style kind: {kind!r}") from error
    if normalized not in GLOW_KINDS:
        raise ValueError(f"Unsupported glow style kind: {kind!r}")
    return normalized


def _default_glow_gradient() -> dict[str, object]:
    # Stable IDs make normalization a pure operation for legacy styles that do
    # not yet contain a gradient payload.
    return GradientValue.from_dict(
        {
            "version": 1,
            "type": "linear",
            "angle": 90.0,
            "color_stops": [
                {"id": "glow-color-start", "position": 0.0, "color": "#36c28f"},
                {"id": "glow-color-end", "position": 100.0, "color": "#6aa7ff"},
            ],
            "opacity_stops": [
                {"id": "glow-opacity-start", "position": 0.0, "opacity": 100.0},
                {"id": "glow-opacity-end", "position": 100.0, "opacity": 100.0},
            ],
            "color_midpoints": [
                {
                    "left_stop_id": "glow-color-start",
                    "right_stop_id": "glow-color-end",
                    "position": 50.0,
                }
            ],
            "opacity_midpoints": [
                {
                    "left_stop_id": "glow-opacity-start",
                    "right_stop_id": "glow-opacity-end",
                    "position": 50.0,
                }
            ],
        }
    ).to_dict()


def _choice(value: object, choices: set[str], fallback: str) -> str:
    normalized = str(value) if value is not None else fallback
    return normalized if normalized in choices else fallback


def _percent(value: object, fallback: int, minimum: int = 0) -> int:
    parsed = _finite_float(value)
    if parsed is None:
        parsed = float(fallback)
    return round(_clamp(parsed, float(minimum), 100.0))


def _non_negative_float(value: object, fallback: float) -> float:
    parsed = _finite_float(value)
    return max(0.0, parsed if parsed is not None else fallback)


def _finite_float(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _boolean(value: object, fallback: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
        return fallback
    if isinstance(value, (int, float)):
        return bool(value)
    return fallback


def _color_name(value: object, fallback: str) -> str:
    color = QColor(str(value))
    return color.name(QColor.NameFormat.HexRgb) if color.isValid() else fallback


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))
