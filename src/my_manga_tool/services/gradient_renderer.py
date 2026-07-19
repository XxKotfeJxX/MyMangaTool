from __future__ import annotations

from math import copysign, cos, radians, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QImage, QLinearGradient, QPainter, QRadialGradient

from ..models.gradient import GradientColorSpace, GradientInterpolationCurve, GradientMidpoint, GradientType, GradientValue


GRADIENT_SEGMENT_SAMPLES = 16


class GradientRenderer:
    def render_preview(self, value: GradientValue, width: int, height: int) -> QImage:
        image = QImage(
            max(1, width),
            max(1, height),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.fillRect(image.rect(), self.brush_for_rect(value, QRectF(image.rect())))
        painter.end()
        return image

    def brush_for_rect(self, value: GradientValue, rect: QRectF):
        gradient = self._gradient_for_rect(value, rect)
        for position, color in self._combined_stops(value):
            gradient.setColorAt(position, color)
        return gradient

    def sample_color(self, value: GradientValue, position: float) -> QColor:
        stops = sorted(value.color_stops, key=lambda stop: stop.position)
        if not stops:
            return QColor("#ffffff")
        position = max(0.0, min(100.0, position))
        if position <= stops[0].position:
            return QColor(stops[0].color)
        if position >= stops[-1].position:
            return QColor(stops[-1].color)

        for left, right in zip(stops, stops[1:], strict=False):
            if left.position <= position <= right.position:
                span = max(0.0001, right.position - left.position)
                t = (position - left.position) / span
                t = self._interpolated_t(
                    t,
                    self._midpoint_for(value.color_midpoints, left.id, right.id),
                    value,
                )
                return self._interpolate_color(QColor(left.color), QColor(right.color), t, value.color_space)
        return QColor(stops[-1].color)

    def sample_opacity(self, value: GradientValue, position: float) -> float:
        stops = sorted(value.opacity_stops, key=lambda stop: stop.position)
        if not stops:
            return 100.0
        position = max(0.0, min(100.0, position))
        if position <= stops[0].position:
            return stops[0].opacity
        if position >= stops[-1].position:
            return stops[-1].opacity
        for left, right in zip(stops, stops[1:], strict=False):
            if left.position <= position <= right.position:
                span = max(0.0001, right.position - left.position)
                t = (position - left.position) / span
                t = self._interpolated_t(
                    t,
                    self._midpoint_for(value.opacity_midpoints, left.id, right.id),
                    value,
                )
                return left.opacity + (right.opacity - left.opacity) * t
        return stops[-1].opacity

    def _gradient_for_rect(self, value: GradientValue, rect: QRectF):
        center = QPointF(
            rect.left() + rect.width() * value.center_x / 100.0,
            rect.top() + rect.height() * value.center_y / 100.0,
        )
        if value.gradient_type == GradientType.RADIAL:
            radius = max(rect.width(), rect.height()) / 2
            return QRadialGradient(center, radius)

        if value.gradient_type in {GradientType.CONIC, GradientType.ANGULAR}:
            return QConicalGradient(center, -float(value.angle))

        angle = radians(float(value.angle) % 360)
        direction = QPointF(sin(angle), -cos(angle))
        extent = abs(direction.x()) * rect.width() / 2 + abs(direction.y()) * rect.height() / 2
        start = center - direction * extent
        end = center + direction * extent
        return QLinearGradient(start, end)

    def _combined_stops(self, value: GradientValue) -> list[tuple[float, QColor]]:
        positions = {0.0, 100.0}
        positions.update(self._transition_sample_positions(value.color_stops, value.color_midpoints))
        positions.update(self._transition_sample_positions(value.opacity_stops, value.opacity_midpoints))

        stops: list[tuple[float, QColor]] = []
        for position in sorted(positions):
            color = self.sample_color(value, position)
            opacity = self.sample_opacity(value, position)
            color.setAlphaF(max(0.0, min(1.0, opacity / 100.0)))
            stops.append((max(0.0, min(1.0, position / 100.0)), color))

        return stops

    def _transition_sample_positions(self, stops: list, midpoints: list[GradientMidpoint]) -> set[float]:
        ordered = sorted(stops, key=lambda stop: stop.position)
        positions = {float(stop.position) for stop in ordered}
        midpoint_by_pair = {
            (midpoint.left_stop_id, midpoint.right_stop_id): midpoint
            for midpoint in midpoints
        }

        for left, right in zip(ordered, ordered[1:], strict=False):
            span = float(right.position) - float(left.position)
            if span <= 0:
                continue
            midpoint = midpoint_by_pair.get((left.id, right.id))
            if midpoint is not None:
                positions.add(float(left.position) + span * max(0.0, min(100.0, midpoint.position)) / 100.0)
            for index in range(1, GRADIENT_SEGMENT_SAMPLES):
                positions.add(float(left.position) + span * index / GRADIENT_SEGMENT_SAMPLES)
        return {max(0.0, min(100.0, position)) for position in positions}

    def _midpoint_for(
        self,
        midpoints: list[GradientMidpoint],
        left_id: str,
        right_id: str,
    ) -> GradientMidpoint | None:
        return next(
            (
                midpoint
                for midpoint in midpoints
                if midpoint.left_stop_id == left_id and midpoint.right_stop_id == right_id
            ),
            None,
        )

    def _interpolated_t(
        self,
        t: float,
        midpoint: GradientMidpoint | None,
        value: GradientValue,
    ) -> float:
        t = max(0.0, min(1.0, t))
        if midpoint is not None:
            middle = max(0.01, min(0.99, midpoint.position / 100.0))
            if t <= middle:
                t = 0.5 * t / middle
            else:
                t = 0.5 + 0.5 * (t - middle) / (1.0 - middle)

        curve = value.interpolation_curve
        if value.smooth_transitions or curve == GradientInterpolationCurve.SMOOTH:
            return t * t * (3.0 - 2.0 * t)
        if curve == GradientInterpolationCurve.EASE_IN:
            return t * t
        if curve == GradientInterpolationCurve.EASE_OUT:
            return 1.0 - (1.0 - t) * (1.0 - t)
        return t

    def _interpolate_color(
        self,
        left: QColor,
        right: QColor,
        t: float,
        color_space: GradientColorSpace,
    ) -> QColor:
        if color_space == GradientColorSpace.LINEAR_RGB:
            return self._interpolate_linear_rgb(left, right, t)
        if color_space == GradientColorSpace.OKLAB:
            return self._interpolate_oklab(left, right, t)
        return QColor(
            self._mix_int(left.red(), right.red(), t),
            self._mix_int(left.green(), right.green(), t),
            self._mix_int(left.blue(), right.blue(), t),
        )

    def _interpolate_linear_rgb(self, left: QColor, right: QColor, t: float) -> QColor:
        left_rgb = [self._srgb_to_linear(channel / 255.0) for channel in (left.red(), left.green(), left.blue())]
        right_rgb = [self._srgb_to_linear(channel / 255.0) for channel in (right.red(), right.green(), right.blue())]
        mixed = [
            self._linear_to_srgb(left_value + (right_value - left_value) * t)
            for left_value, right_value in zip(left_rgb, right_rgb, strict=False)
        ]
        return QColor(*(self._float_to_channel(value) for value in mixed))

    def _interpolate_oklab(self, left: QColor, right: QColor, t: float) -> QColor:
        left_lab = self._srgb_to_oklab(left)
        right_lab = self._srgb_to_oklab(right)
        lab = tuple(
            left_value + (right_value - left_value) * t
            for left_value, right_value in zip(left_lab, right_lab, strict=False)
        )
        return self._oklab_to_srgb(lab)

    def _srgb_to_oklab(self, color: QColor) -> tuple[float, float, float]:
        r = self._srgb_to_linear(color.red() / 255.0)
        g = self._srgb_to_linear(color.green() / 255.0)
        b = self._srgb_to_linear(color.blue() / 255.0)

        l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
        m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
        s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b

        l_ = self._cube_root(l)
        m_ = self._cube_root(m)
        s_ = self._cube_root(s)

        return (
            0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
        )

    def _oklab_to_srgb(self, lab: tuple[float, float, float]) -> QColor:
        l, a, b = lab
        l_ = l + 0.3963377774 * a + 0.2158037573 * b
        m_ = l - 0.1055613458 * a - 0.0638541728 * b
        s_ = l - 0.0894841775 * a - 1.2914855480 * b

        l3 = l_ * l_ * l_
        m3 = m_ * m_ * m_
        s3 = s_ * s_ * s_

        r = +4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3
        g = -1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3
        b = -0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3
        return QColor(
            self._float_to_channel(self._linear_to_srgb(r)),
            self._float_to_channel(self._linear_to_srgb(g)),
            self._float_to_channel(self._linear_to_srgb(b)),
        )

    def _mix_int(self, left: int, right: int, t: float) -> int:
        return max(0, min(255, round(left + (right - left) * t)))

    def _srgb_to_linear(self, value: float) -> float:
        value = max(0.0, min(1.0, value))
        if value <= 0.04045:
            return value / 12.92
        return ((value + 0.055) / 1.055) ** 2.4

    def _linear_to_srgb(self, value: float) -> float:
        value = max(0.0, min(1.0, value))
        if value <= 0.0031308:
            return value * 12.92
        return 1.055 * (value ** (1.0 / 2.4)) - 0.055

    def _float_to_channel(self, value: float) -> int:
        return max(0, min(255, round(value * 255)))

    def _cube_root(self, value: float) -> float:
        if value == 0:
            return 0.0
        return copysign(abs(value) ** (1.0 / 3.0), value)
