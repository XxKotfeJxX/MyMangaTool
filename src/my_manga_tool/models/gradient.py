from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4

from PySide6.QtGui import QColor


MAX_GRADIENT_STOPS = 10


class GradientType(StrEnum):
    LINEAR = "linear"
    RADIAL = "radial"
    CONIC = "conic"
    ANGULAR = "angular"


class GradientInterpolationCurve(StrEnum):
    LINEAR = "linear"
    SMOOTH = "smooth"
    EASE_IN = "ease-in"
    EASE_OUT = "ease-out"


class GradientColorSpace(StrEnum):
    SRGB = "srgb"
    LINEAR_RGB = "linear-rgb"
    OKLAB = "oklab"


@dataclass
class GradientColorStop:
    position: float
    color: str
    id: str = field(default_factory=lambda: uuid4().hex)

    def copy(self) -> "GradientColorStop":
        return GradientColorStop(self.position, self.color, self.id)

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "position": _clamp_percent(self.position),
            "color": _valid_color_name(self.color, "#ffffff"),
        }

    @classmethod
    def from_dict(cls, payload: object) -> "GradientColorStop | None":
        if not isinstance(payload, dict):
            return None
        try:
            position = float(payload.get("position", 0))
        except (TypeError, ValueError):
            position = 0
        color = _valid_color_name(str(payload.get("color", "#ffffff")), "#ffffff")
        stop_id = str(payload.get("id") or uuid4().hex)
        return cls(_clamp_percent(position), color, stop_id)


@dataclass
class GradientOpacityStop:
    position: float
    opacity: float
    id: str = field(default_factory=lambda: uuid4().hex)

    def copy(self) -> "GradientOpacityStop":
        return GradientOpacityStop(self.position, self.opacity, self.id)

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "position": _clamp_percent(self.position),
            "opacity": _clamp_percent(self.opacity),
        }

    @classmethod
    def from_dict(cls, payload: object) -> "GradientOpacityStop | None":
        if not isinstance(payload, dict):
            return None
        try:
            position = float(payload.get("position", 0))
        except (TypeError, ValueError):
            position = 0
        try:
            opacity = float(payload.get("opacity", 100))
        except (TypeError, ValueError):
            opacity = 100
        stop_id = str(payload.get("id") or uuid4().hex)
        return cls(_clamp_percent(position), _clamp_percent(opacity), stop_id)


@dataclass
class GradientMidpoint:
    left_stop_id: str
    right_stop_id: str
    position: float = 50.0

    def copy(self) -> "GradientMidpoint":
        return GradientMidpoint(self.left_stop_id, self.right_stop_id, self.position)

    def to_dict(self) -> dict[str, object]:
        return {
            "left_stop_id": self.left_stop_id,
            "right_stop_id": self.right_stop_id,
            "position": _clamp_percent(self.position),
        }

    @classmethod
    def from_dict(cls, payload: object) -> "GradientMidpoint | None":
        if not isinstance(payload, dict):
            return None
        left_stop_id = str(payload.get("left_stop_id") or "")
        right_stop_id = str(payload.get("right_stop_id") or "")
        if not left_stop_id or not right_stop_id:
            return None
        try:
            position = float(payload.get("position", 50))
        except (TypeError, ValueError):
            position = 50
        return cls(left_stop_id, right_stop_id, _clamp_percent(position))


@dataclass
class GradientValue:
    gradient_type: GradientType = GradientType.LINEAR
    angle: float = 90.0
    center_x: float = 50.0
    center_y: float = 50.0
    color_stops: list[GradientColorStop] = field(default_factory=list)
    opacity_stops: list[GradientOpacityStop] = field(default_factory=list)
    color_midpoints: list[GradientMidpoint] = field(default_factory=list)
    opacity_midpoints: list[GradientMidpoint] = field(default_factory=list)
    interpolation_curve: GradientInterpolationCurve = GradientInterpolationCurve.LINEAR
    color_space: GradientColorSpace = GradientColorSpace.SRGB
    smooth_transitions: bool = False
    reverse: bool = False

    def __post_init__(self) -> None:
        self.color_stops = _normalize_color_stops(self.color_stops)
        self.opacity_stops = _normalize_opacity_stops(self.opacity_stops)
        self.color_midpoints = _normalize_midpoints(self.color_midpoints, self.color_stops)
        self.opacity_midpoints = _normalize_midpoints(self.opacity_midpoints, self.opacity_stops)

    def copy(self) -> "GradientValue":
        return GradientValue(
            gradient_type=self.gradient_type,
            angle=self.angle,
            center_x=self.center_x,
            center_y=self.center_y,
            color_stops=[stop.copy() for stop in self.color_stops],
            opacity_stops=[stop.copy() for stop in self.opacity_stops],
            color_midpoints=[midpoint.copy() for midpoint in self.color_midpoints],
            opacity_midpoints=[midpoint.copy() for midpoint in self.opacity_midpoints],
            interpolation_curve=self.interpolation_curve,
            color_space=self.color_space,
            smooth_transitions=self.smooth_transitions,
            reverse=self.reverse,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "version": 1,
            "type": self.gradient_type.value,
            "angle": float(self.angle) % 360,
            "reverse": bool(self.reverse),
            # Photoshop permits gradient offsets beyond the layer bounds, so
            # unlike stop positions these coordinates must not be clamped.
            "center_x": float(self.center_x),
            "center_y": float(self.center_y),
            "color_stops": [stop.to_dict() for stop in self.color_stops],
            "opacity_stops": [stop.to_dict() for stop in self.opacity_stops],
            "color_midpoints": [midpoint.to_dict() for midpoint in self.color_midpoints],
            "opacity_midpoints": [midpoint.to_dict() for midpoint in self.opacity_midpoints],
            "interpolation_curve": self.interpolation_curve.value,
            "color_space": self.color_space.value,
            "smooth_transitions": bool(self.smooth_transitions),
        }

    @classmethod
    def default(cls) -> "GradientValue":
        return cls(
            gradient_type=GradientType.LINEAR,
            angle=90.0,
            color_stops=[
                GradientColorStop(0.0, "#36c28f"),
                GradientColorStop(100.0, "#6aa7ff"),
            ],
            opacity_stops=[
                GradientOpacityStop(0.0, 100.0),
                GradientOpacityStop(100.0, 100.0),
            ],
        )

    @classmethod
    def from_dict(cls, payload: object) -> "GradientValue":
        if not isinstance(payload, dict):
            return cls.default()
        try:
            gradient_type = GradientType(str(payload.get("type", GradientType.LINEAR.value)))
        except ValueError:
            gradient_type = GradientType.LINEAR
        try:
            interpolation_curve = GradientInterpolationCurve(
                str(payload.get("interpolation_curve", GradientInterpolationCurve.LINEAR.value))
            )
        except ValueError:
            interpolation_curve = GradientInterpolationCurve.LINEAR
        try:
            color_space = GradientColorSpace(str(payload.get("color_space", GradientColorSpace.SRGB.value)))
        except ValueError:
            color_space = GradientColorSpace.SRGB
        try:
            angle = float(payload.get("angle", 90))
        except (TypeError, ValueError):
            angle = 90
        try:
            center_x = float(payload.get("center_x", 50))
        except (TypeError, ValueError):
            center_x = 50
        try:
            center_y = float(payload.get("center_y", 50))
        except (TypeError, ValueError):
            center_y = 50
        color_stops = [
            stop
            for stop in (GradientColorStop.from_dict(item) for item in payload.get("color_stops", []))
            if stop is not None
        ]
        opacity_stops = [
            stop
            for stop in (GradientOpacityStop.from_dict(item) for item in payload.get("opacity_stops", []))
            if stop is not None
        ]
        legacy_midpoints = [
            midpoint
            for midpoint in (GradientMidpoint.from_dict(item) for item in payload.get("midpoints", []))
            if midpoint is not None
        ]
        color_midpoints = [
            midpoint
            for midpoint in (GradientMidpoint.from_dict(item) for item in payload.get("color_midpoints", []))
            if midpoint is not None
        ] or legacy_midpoints
        opacity_midpoints = [
            midpoint
            for midpoint in (GradientMidpoint.from_dict(item) for item in payload.get("opacity_midpoints", []))
            if midpoint is not None
        ]
        return cls(
            gradient_type=gradient_type,
            angle=angle,
            center_x=center_x,
            center_y=center_y,
            color_stops=color_stops,
            opacity_stops=opacity_stops,
            color_midpoints=color_midpoints,
            opacity_midpoints=opacity_midpoints,
            interpolation_curve=interpolation_curve,
            color_space=color_space,
            smooth_transitions=bool(payload.get("smooth_transitions", False)),
            reverse=bool(payload.get("reverse", False)),
        )


def gradient_from_settings(settings: dict[str, object]) -> GradientValue:
    return GradientValue.from_dict(settings.get("gradient"))


def gradient_to_settings(value: GradientValue) -> dict[str, object]:
    return value.to_dict()


def _normalize_color_stops(stops: list[GradientColorStop]) -> list[GradientColorStop]:
    normalized = [stop.copy() for stop in stops[:MAX_GRADIENT_STOPS]]
    if len(normalized) < 2:
        normalized = [
            GradientColorStop(0.0, "#36c28f"),
            GradientColorStop(100.0, "#6aa7ff"),
        ]
    return sorted(normalized, key=lambda stop: (stop.position, stop.id))


def _normalize_opacity_stops(stops: list[GradientOpacityStop]) -> list[GradientOpacityStop]:
    normalized = [stop.copy() for stop in stops[:MAX_GRADIENT_STOPS]]
    if len(normalized) < 2:
        normalized = [
            GradientOpacityStop(0.0, 100.0),
            GradientOpacityStop(100.0, 100.0),
        ]
    return sorted(normalized, key=lambda stop: (stop.position, stop.id))


def _normalize_midpoints(
    midpoints: list[GradientMidpoint],
    color_stops: list[GradientColorStop],
) -> list[GradientMidpoint]:
    ordered_pairs = [
        (left.id, right.id)
        for left, right in zip(color_stops, color_stops[1:], strict=False)
    ]
    valid_pairs = set(ordered_pairs)
    by_pair = {
        (midpoint.left_stop_id, midpoint.right_stop_id): midpoint.copy()
        for midpoint in midpoints
        if (midpoint.left_stop_id, midpoint.right_stop_id) in valid_pairs
    }
    return [
        by_pair.get((left_id, right_id), GradientMidpoint(left_id, right_id, 50.0))
        for left_id, right_id in ordered_pairs
    ]


def _clamp_percent(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def _valid_color_name(value: str, fallback: str) -> str:
    color = QColor(value)
    return color.name(QColor.NameFormat.HexRgb) if color.isValid() else fallback
