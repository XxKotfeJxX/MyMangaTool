from __future__ import annotations

from bisect import bisect_left
from collections import OrderedDict
from dataclasses import dataclass, field
from math import isfinite, sqrt
from statistics import median
from typing import Protocol
from unicodedata import bidirectional, category

from PySide6.QtCore import QPointF
from PySide6.QtGui import QPainterPath


@dataclass(frozen=True)
class OpticalKerningProfile:
    """Calibratable policy separated from the text-layout integration.

    A future Photoshop-like implementation can replace this profile and the
    pair strategy without changing TextEngine, CanvasView, or the PSD model.
    """

    version: str = "outline-v1"
    sample_count: int = 25
    sample_top_em: float = -1.10
    sample_bottom_em: float = 0.30
    normal_gap_em: float = 0.040
    punctuation_gap_em: float = 0.025
    symbol_gap_em: float = 0.032
    tighten_limit_em: float = 0.18
    loosen_limit_em: float = 0.10
    representative_quantile: float = 0.34


@dataclass(frozen=True)
class PhotoshopOpticalKerningProfile(OpticalKerningProfile):
    """Calibrated V2 policy for word-level, outline-aware optical spacing."""

    version: str = "photoshop-like-v2"
    sample_count: int = 61
    sample_top_em: float = -1.22
    sample_bottom_em: float = 0.42
    normal_gap_em: float = 0.032
    punctuation_gap_em: float = 0.018
    symbol_gap_em: float = 0.028
    tighten_limit_em: float = 0.22
    loosen_limit_em: float = 0.12
    representative_quantile: float = 0.30
    collision_quantile: float = 0.08
    collision_floor_em: float = -0.010
    italic_collision_floor_em: float = -0.026
    context_strength: float = 0.20
    max_context_jump_em: float = 0.105
    max_word_compression_ratio: float = 0.105
    max_word_compression_per_pair_em: float = 0.095
    max_word_expansion_per_pair_em: float = 0.060


_DIAGONAL_LETTERS = frozenset(
    "AVWXYK"
    "\u0410\u0414\u0416\u041a\u041b\u041c\u0423\u0425\u0427\u042f"
)
_OVERHANG_LETTERS = frozenset("TFY\u0413\u0422\u0423\u0403\u0490")
_ROUND_LETTERS = frozenset(
    "OCQG"
    "\u0411\u0412\u0417\u041e\u0420\u0421\u0424\u042d\u042e"
)
_VERTICAL_LETTERS = frozenset("HINU\u0418\u041d\u041f\u0426\u0428\u0429")


@dataclass
class OpticalGlyph:
    path: QPainterPath
    position: QPointF
    string_index: int
    glyph_index: int
    character: str
    face_key: tuple[object, ...]
    em_size: float
    tracking: float = 0.0


class OpticalPairStrategy(Protocol):
    def correction(
        self,
        previous: OpticalGlyph,
        previous_position: QPointF,
        current: OpticalGlyph,
        current_position: QPointF,
    ) -> float: ...


@dataclass(frozen=True)
class _PreparedOutline:
    identity: tuple[object, ...]
    left_edges: tuple[float | None, ...]
    right_edges: tuple[float | None, ...]
    bounds_left: float
    bounds_right: float
    coverage: float
    left_slope: float
    right_slope: float
    left_residual: float
    right_residual: float


@dataclass(frozen=True)
class _PairMeasurement:
    correction_em: float
    safe_tighten_em: float
    loosen_limit_em: float
    visual_gap_em: float
    collision_gap_em: float
    desired_gap_em: float
    confidence: float
    reference_em: float
    contextual: bool


@dataclass
class OutlineOpticalPairStrategy:
    profile: OpticalKerningProfile = field(default_factory=OpticalKerningProfile)
    outline_cache_limit: int = 1024
    pair_cache_limit: int = 4096

    def __post_init__(self) -> None:
        self._outline_cache: OrderedDict[
            tuple[object, ...],
            _PreparedOutline,
        ] = OrderedDict()
        self._pair_cache: OrderedDict[tuple[object, ...], float] = OrderedDict()

    @property
    def pair_cache_size(self) -> int:
        return len(self._pair_cache)

    def correction(
        self,
        previous: OpticalGlyph,
        previous_position: QPointF,
        current: OpticalGlyph,
        current_position: QPointF,
    ) -> float:
        if not self._supports_pair(previous.character, current.character):
            return 0.0

        reference_em = max(1.0, previous.em_size, current.em_size)
        previous_outline = self._prepared_outline(previous)
        current_outline = self._prepared_outline(current)
        delta_x_em = (current_position.x() - previous_position.x()) / reference_em
        delta_y_em = (current_position.y() - previous_position.y()) / reference_em
        size_ratio = (
            round(previous.em_size / reference_em, 4),
            round(current.em_size / reference_em, 4),
        )
        pair_key = (
            self.profile.version,
            previous_outline.identity,
            current_outline.identity,
            self._character_class(previous.character),
            self._character_class(current.character),
            previous.character,
            current.character,
            size_ratio,
            round(delta_x_em, 4),
            round(delta_y_em, 4),
            round((previous.tracking + current.tracking) / (2.0 * reference_em), 4),
        )
        cached = self._pair_cache.get(pair_key)
        if cached is not None:
            self._pair_cache.move_to_end(pair_key)
            return cached * reference_em

        correction_em = self._correction_em(
            previous,
            previous_outline,
            previous_position,
            current,
            current_outline,
            current_position,
            reference_em,
        )
        self._pair_cache[pair_key] = correction_em
        self._trim_cache(self._pair_cache, self.pair_cache_limit)
        return correction_em * reference_em

    def _correction_em(
        self,
        previous: OpticalGlyph,
        previous_outline: _PreparedOutline,
        previous_position: QPointF,
        current: OpticalGlyph,
        current_outline: _PreparedOutline,
        current_position: QPointF,
        reference_em: float,
    ) -> float:
        previous_scale = previous.em_size / reference_em
        current_scale = current.em_size / reference_em
        previous_baseline = 0.0
        current_baseline = (
            current_position.y() - previous_position.y()
        ) / reference_em
        previous_x = 0.0
        current_x = (
            current_position.x() - previous_position.x()
        ) / reference_em
        gaps: list[float] = []

        for sample_index in range(self.profile.sample_count):
            sample_y = self._sample_y(sample_index)
            previous_index = self._nearest_sample_index(
                (sample_y - previous_baseline) / max(previous_scale, 1e-9)
            )
            current_index = self._nearest_sample_index(
                (sample_y - current_baseline) / max(current_scale, 1e-9)
            )
            if previous_index is None or current_index is None:
                continue
            previous_right = previous_outline.right_edges[previous_index]
            current_left = current_outline.left_edges[current_index]
            if previous_right is None or current_left is None:
                continue
            gaps.append(
                current_x
                + current_left * current_scale
                - previous_x
                - previous_right * previous_scale
            )

        desired_gap = self._desired_gap(
            previous.character,
            current.character,
        ) + (previous.tracking + current.tracking) / (2.0 * reference_em)
        if gaps:
            gaps.sort()
            quantile_index = min(
                len(gaps) - 1,
                max(0, round((len(gaps) - 1) * self.profile.representative_quantile)),
            )
            representative_gap = gaps[quantile_index]
            correction = desired_gap - representative_gap
        else:
            # Raised/lowered punctuation can have no vertical sample in common
            # with its neighbour. Side bearings remain deterministic and are
            # deliberately softened to avoid an aggressive jump.
            bounds_gap = (
                current_x
                + current_outline.bounds_left * current_scale
                - previous_x
                - previous_outline.bounds_right * previous_scale
            )
            correction = (desired_gap - bounds_gap) * 0.60

        if not isfinite(correction):
            return 0.0
        return max(
            -self.profile.tighten_limit_em,
            min(self.profile.loosen_limit_em, correction),
        )

    def _prepared_outline(self, glyph: OpticalGlyph) -> _PreparedOutline:
        em_size = max(1.0, glyph.em_size)
        bounds = glyph.path.boundingRect()
        shape_signature = (
            round(bounds.left() / em_size, 4),
            round(bounds.top() / em_size, 4),
            round(bounds.right() / em_size, 4),
            round(bounds.bottom() / em_size, 4),
            glyph.path.elementCount(),
        )
        cache_key = (
            glyph.face_key,
            glyph.glyph_index,
            shape_signature,
            self.profile.version,
        )
        cached = self._outline_cache.get(cache_key)
        if cached is not None:
            self._outline_cache.move_to_end(cache_key)
            return cached

        polygons = glyph.path.toFillPolygons()
        left_edges: list[float | None] = []
        right_edges: list[float | None] = []
        for sample_index in range(self.profile.sample_count):
            y = self._sample_y(sample_index) * em_size
            extents = self._horizontal_extents(polygons, y)
            if extents is None:
                left_edges.append(None)
                right_edges.append(None)
            else:
                left_edges.append(extents[0] / em_size)
                right_edges.append(extents[1] / em_size)
        left_slope, left_residual = self._edge_statistics(left_edges)
        right_slope, right_residual = self._edge_statistics(right_edges)
        prepared = _PreparedOutline(
            identity=(glyph.face_key, glyph.glyph_index, shape_signature),
            left_edges=tuple(left_edges),
            right_edges=tuple(right_edges),
            bounds_left=bounds.left() / em_size,
            bounds_right=bounds.right() / em_size,
            coverage=sum(edge is not None for edge in left_edges)
            / max(1, self.profile.sample_count),
            left_slope=left_slope,
            right_slope=right_slope,
            left_residual=left_residual,
            right_residual=right_residual,
        )
        self._outline_cache[cache_key] = prepared
        self._trim_cache(self._outline_cache, self.outline_cache_limit)
        return prepared

    def _sample_y(self, sample_index: int) -> float:
        if self.profile.sample_count <= 1:
            return 0.0
        amount = sample_index / (self.profile.sample_count - 1)
        return (
            self.profile.sample_top_em
            + (self.profile.sample_bottom_em - self.profile.sample_top_em) * amount
        )

    def _nearest_sample_index(self, normalized_y: float) -> int | None:
        span = self.profile.sample_bottom_em - self.profile.sample_top_em
        if span <= 0:
            return None
        amount = (normalized_y - self.profile.sample_top_em) / span
        if amount < -1e-6 or amount > 1.0 + 1e-6:
            return None
        return min(
            self.profile.sample_count - 1,
            max(0, round(amount * (self.profile.sample_count - 1))),
        )

    def _desired_gap(self, left: str, right: str) -> float:
        left_class = self._character_class(left)
        right_class = self._character_class(right)
        if "punctuation" in {left_class, right_class}:
            return self.profile.punctuation_gap_em
        if "symbol" in {left_class, right_class}:
            return self.profile.symbol_gap_em
        return self.profile.normal_gap_em

    def _supports_pair(self, left: str, right: str) -> bool:
        if not left or not right:
            return False
        if left.isspace() or right.isspace():
            return False
        if category(left).startswith("M") or category(right).startswith("M"):
            return False
        # Connected right-to-left scripts rely on shaping positions. Moving
        # their glyphs after shaping can break joins, so production mode keeps
        # the shaper's result until a script-aware calibrated strategy exists.
        return bidirectional(left) not in {"AL", "AN"} and bidirectional(right) not in {
            "AL",
            "AN",
        }

    def _character_class(self, character: str) -> str:
        value = category(character) if character else "Cn"
        if value.startswith("P"):
            return "punctuation"
        if value.startswith("S"):
            return "symbol"
        if value.startswith("N"):
            return "number"
        if value == "Lu":
            return "uppercase"
        if value.startswith("L"):
            return "letter"
        return "other"

    def _horizontal_extents(self, polygons, y: float) -> tuple[float, float] | None:
        intersections: list[float] = []
        for polygon in polygons:
            if len(polygon) < 2:
                continue
            previous = polygon[-1]
            for current in polygon:
                low = min(previous.y(), current.y())
                high = max(previous.y(), current.y())
                if low <= y < high and abs(current.y() - previous.y()) > 1e-9:
                    ratio = (y - previous.y()) / (current.y() - previous.y())
                    intersections.append(
                        previous.x() + (current.x() - previous.x()) * ratio
                    )
                previous = current
        if not intersections:
            return None
        return min(intersections), max(intersections)

    def _edge_statistics(
        self,
        edges: list[float | None],
    ) -> tuple[float, float]:
        samples = [
            (self._sample_y(index), value)
            for index, value in enumerate(edges)
            if value is not None
        ]
        if len(samples) < 3:
            return 0.0, 1.0
        mean_y = sum(sample[0] for sample in samples) / len(samples)
        mean_x = sum(float(sample[1]) for sample in samples) / len(samples)
        variance_y = sum((sample[0] - mean_y) ** 2 for sample in samples)
        slope = (
            sum(
                (sample_y - mean_y) * (float(sample_x) - mean_x)
                for sample_y, sample_x in samples
            )
            / variance_y
            if variance_y > 1e-12
            else 0.0
        )
        intercept = mean_x - slope * mean_y
        residual = sqrt(
            sum(
                (float(sample_x) - (intercept + slope * sample_y)) ** 2
                for sample_y, sample_x in samples
            )
            / len(samples)
        )
        return slope, residual

    def _trim_cache(self, cache: OrderedDict, limit: int) -> None:
        while len(cache) > max(1, limit):
            cache.popitem(last=False)


@dataclass
class PhotoshopLikeOpticalPairStrategy(OutlineOpticalPairStrategy):
    """Photoshop-like V2 spacing with calibrated shapes and word context.

    Qt/HarfBuzz still owns shaping, ligatures, direction, and glyph selection.
    This strategy only adjusts the already-shaped visual gaps. It combines a
    denser multi-zone silhouette measurement with a collision floor and a
    bounded word-level rhythm pass, which is especially important for italic,
    brush, display, and Cyrillic faces.
    """

    profile: PhotoshopOpticalKerningProfile = field(
        default_factory=PhotoshopOpticalKerningProfile
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        self._measurement_cache: OrderedDict[
            tuple[object, ...],
            _PairMeasurement,
        ] = OrderedDict()

    @property
    def pair_cache_size(self) -> int:
        return len(self._measurement_cache)

    def correction(
        self,
        previous: OpticalGlyph,
        previous_position: QPointF,
        current: OpticalGlyph,
        current_position: QPointF,
    ) -> float:
        measurement = self._measurement(
            previous,
            previous_position,
            current,
            current_position,
        )
        return measurement.correction_em * measurement.reference_em

    def corrections(
        self,
        glyphs: list[OpticalGlyph],
        source_text: str,
        visual_order: list[int],
    ) -> dict[int, float]:
        pair_rows: list[tuple[int, _PairMeasurement] | None] = []
        for order_index in range(1, len(visual_order)):
            previous_index = visual_order[order_index - 1]
            current_index = visual_order[order_index]
            previous = glyphs[previous_index]
            current = glyphs[current_index]
            if self._has_space_between(previous, current, source_text):
                pair_rows.append(None)
                continue
            measurement = self._measurement(
                previous,
                previous.position,
                current,
                current.position,
            )
            pair_rows.append((current_index, measurement))

        normalized = [
            row[1].correction_em if row is not None else 0.0
            for row in pair_rows
        ]
        contextual_runs = self._contextual_runs(
            glyphs,
            visual_order,
            pair_rows,
        )
        for run in contextual_runs:
            self._balance_run(normalized, pair_rows, run, glyphs, visual_order)

        corrections: dict[int, float] = {}
        for pair_index, row in enumerate(pair_rows):
            if row is None:
                continue
            current_index, measurement = row
            corrections[current_index] = normalized[pair_index] * measurement.reference_em
        return corrections

    def _measurement(
        self,
        previous: OpticalGlyph,
        previous_position: QPointF,
        current: OpticalGlyph,
        current_position: QPointF,
    ) -> _PairMeasurement:
        reference_em = max(1.0, previous.em_size, current.em_size)
        if not self._supports_pair(previous.character, current.character):
            return _PairMeasurement(
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                reference_em,
                False,
            )

        previous_outline = self._prepared_outline(previous)
        current_outline = self._prepared_outline(current)
        delta_x_em = (current_position.x() - previous_position.x()) / reference_em
        delta_y_em = (current_position.y() - previous_position.y()) / reference_em
        cache_key = (
            self.profile.version,
            previous_outline.identity,
            current_outline.identity,
            self._character_class(previous.character),
            self._character_class(current.character),
            self._script(previous.character),
            self._script(current.character),
            previous.character,
            current.character,
            round(previous.em_size / reference_em, 4),
            round(current.em_size / reference_em, 4),
            round(delta_x_em, 4),
            round(delta_y_em, 4),
            round((previous.tracking + current.tracking) / (2.0 * reference_em), 4),
        )
        cached = self._measurement_cache.get(cache_key)
        if cached is not None:
            self._measurement_cache.move_to_end(cache_key)
            return cached

        measurement = self._measure_pair(
            previous,
            previous_outline,
            previous_position,
            current,
            current_outline,
            current_position,
            reference_em,
        )
        self._measurement_cache[cache_key] = measurement
        self._trim_cache(self._measurement_cache, self.pair_cache_limit)
        return measurement

    def _measure_pair(
        self,
        previous: OpticalGlyph,
        previous_outline: _PreparedOutline,
        previous_position: QPointF,
        current: OpticalGlyph,
        current_outline: _PreparedOutline,
        current_position: QPointF,
        reference_em: float,
    ) -> _PairMeasurement:
        previous_scale = previous.em_size / reference_em
        current_scale = current.em_size / reference_em
        current_baseline = (
            current_position.y() - previous_position.y()
        ) / reference_em
        current_x = (
            current_position.x() - previous_position.x()
        ) / reference_em
        weighted_gaps: list[tuple[float, float]] = []

        for sample_index in range(self.profile.sample_count):
            sample_y = self._sample_y(sample_index)
            previous_index = self._nearest_sample_index(
                sample_y / max(previous_scale, 1e-9)
            )
            current_index = self._nearest_sample_index(
                (sample_y - current_baseline) / max(current_scale, 1e-9)
            )
            if previous_index is None or current_index is None:
                continue
            previous_right = previous_outline.right_edges[previous_index]
            current_left = current_outline.left_edges[current_index]
            if previous_right is None or current_left is None:
                continue
            gap = (
                current_x
                + current_left * current_scale
                - previous_right * previous_scale
            )
            weighted_gaps.append((gap, self._zone_weight(sample_y)))

        left_shape = self._side_shape(previous_outline, "right")
        right_shape = self._side_shape(current_outline, "left")
        italic_pair = self._is_italic_pair(
            previous,
            previous_outline,
            current,
            current_outline,
        )
        desired_gap = self._calibrated_gap(
            previous.character,
            current.character,
            left_shape,
            right_shape,
            italic_pair,
        )
        desired_gap += (previous.tracking + current.tracking) / (2.0 * reference_em)
        if min(previous.em_size, current.em_size) < 24.0:
            desired_gap += 0.006

        if weighted_gaps:
            shape_quantile = self._shape_quantile(left_shape, right_shape)
            visual_gap = self._weighted_quantile(weighted_gaps, shape_quantile)
            collision_gap = self._weighted_quantile(
                weighted_gaps,
                self.profile.collision_quantile,
            )
            common_coverage = sum(weight for _gap, weight in weighted_gaps) / max(
                1.0,
                sum(
                    self._zone_weight(self._sample_y(index))
                    for index in range(self.profile.sample_count)
                ),
            )
            outline_coverage = max(
                0.05,
                min(previous_outline.coverage, current_outline.coverage),
            )
            confidence = max(0.0, min(1.0, common_coverage / outline_coverage))
            correction = (desired_gap - visual_gap) * (0.72 + confidence * 0.28)
        else:
            visual_gap = (
                current_x
                + current_outline.bounds_left * current_scale
                - previous_outline.bounds_right * previous_scale
            )
            collision_gap = visual_gap
            confidence = 0.35
            correction = (desired_gap - visual_gap) * 0.55

        collision_floor = (
            self.profile.italic_collision_floor_em
            if italic_pair
            else self.profile.collision_floor_em
        )
        safe_tighten = collision_floor - collision_gap
        correction = max(safe_tighten, correction)
        correction = max(
            -self.profile.tighten_limit_em,
            min(self.profile.loosen_limit_em, correction),
        )
        if not isfinite(correction):
            correction = 0.0

        contextual = (
            self._character_class(previous.character) in {"uppercase", "letter", "number"}
            and self._character_class(current.character) in {"uppercase", "letter", "number"}
            and self._script(previous.character) == self._script(current.character)
        )
        return _PairMeasurement(
            correction_em=correction,
            safe_tighten_em=max(-self.profile.tighten_limit_em, safe_tighten),
            loosen_limit_em=self.profile.loosen_limit_em,
            visual_gap_em=visual_gap,
            collision_gap_em=collision_gap,
            desired_gap_em=desired_gap,
            confidence=confidence,
            reference_em=reference_em,
            contextual=contextual,
        )

    def _contextual_runs(
        self,
        glyphs: list[OpticalGlyph],
        visual_order: list[int],
        rows: list[tuple[int, _PairMeasurement] | None],
    ) -> list[list[int]]:
        runs: list[list[int]] = []
        current_run: list[int] = []
        for pair_index, row in enumerate(rows):
            previous = glyphs[visual_order[pair_index]]
            current = glyphs[visual_order[pair_index + 1]]
            if row is not None and row[1].contextual and self._same_word_script(previous, current):
                current_run.append(pair_index)
                continue
            if current_run:
                runs.append(current_run)
                current_run = []
        if current_run:
            runs.append(current_run)
        return runs

    def _balance_run(
        self,
        values: list[float],
        rows: list[tuple[int, _PairMeasurement] | None],
        run: list[int],
        glyphs: list[OpticalGlyph],
        visual_order: list[int],
    ) -> None:
        if len(run) >= 2:
            original = list(values)
            for run_index, pair_index in enumerate(run):
                neighbourhood = [
                    original[run[neighbour_index]]
                    for neighbour_index in range(
                        max(0, run_index - 1),
                        min(len(run), run_index + 2),
                    )
                ]
                local_median = median(neighbourhood)
                blended = (
                    original[pair_index] * (1.0 - self.profile.context_strength)
                    + local_median * self.profile.context_strength
                )
                measurement = rows[pair_index][1]  # type: ignore[index]
                values[pair_index] = max(
                    measurement.safe_tighten_em,
                    min(measurement.loosen_limit_em, blended),
                )

            for indexes in (run, list(reversed(run))):
                previous_value: float | None = None
                for pair_index in indexes:
                    if previous_value is not None:
                        low = previous_value - self.profile.max_context_jump_em
                        high = previous_value + self.profile.max_context_jump_em
                        measurement = rows[pair_index][1]  # type: ignore[index]
                        values[pair_index] = max(
                            measurement.safe_tighten_em,
                            min(
                                measurement.loosen_limit_em,
                                max(low, min(high, values[pair_index])),
                            ),
                        )
                    previous_value = values[pair_index]

        first_glyph = glyphs[visual_order[run[0]]]
        last_glyph = glyphs[visual_order[run[-1] + 1]]
        reference_em = max(
            1.0,
            median(
                [
                    rows[pair_index][1].reference_em  # type: ignore[index]
                    for pair_index in run
                ]
            ),
        )
        span_em = max(
            0.5,
            (last_glyph.position.x() - first_glyph.position.x()) / reference_em,
        )
        min_total = -min(
            self.profile.max_word_compression_ratio * span_em,
            self.profile.max_word_compression_per_pair_em * len(run),
        )
        max_total = self.profile.max_word_expansion_per_pair_em * len(run)
        self._apply_run_budget(values, run, min_total, max_total)

    def _apply_run_budget(
        self,
        values: list[float],
        run: list[int],
        min_total: float,
        max_total: float,
    ) -> None:
        negative = sum(min(0.0, values[index]) for index in run)
        positive = sum(max(0.0, values[index]) for index in run)
        total = negative + positive
        if total < min_total and negative < -1e-9:
            target_negative = min(0.0, min_total - positive)
            scale = max(0.0, min(1.0, target_negative / negative))
            for index in run:
                if values[index] < 0:
                    values[index] *= scale
        elif total > max_total and positive > 1e-9:
            target_positive = max(0.0, max_total - negative)
            scale = max(0.0, min(1.0, target_positive / positive))
            for index in run:
                if values[index] > 0:
                    values[index] *= scale

    def _shape_quantile(self, left_shape: str, right_shape: str) -> float:
        shapes = {left_shape, right_shape}
        if shapes == {"flat"}:
            return 0.46
        if "diagonal" in shapes:
            return 0.21
        if shapes <= {"round"}:
            return 0.27
        if "complex" in shapes:
            return 0.31
        return self.profile.representative_quantile

    def _calibrated_gap(
        self,
        left: str,
        right: str,
        left_shape: str,
        right_shape: str,
        italic_pair: bool,
    ) -> float:
        left_class = self._character_class(left)
        right_class = self._character_class(right)
        if "punctuation" in {left_class, right_class}:
            gap = self._punctuation_gap(left, right)
        elif "symbol" in {left_class, right_class}:
            gap = self.profile.symbol_gap_em
        elif "number" in {left_class, right_class}:
            gap = 0.034
        else:
            gap = self.profile.normal_gap_em

        shapes = {left_shape, right_shape}
        if shapes == {"flat"}:
            gap += 0.010
        elif "diagonal" in shapes:
            gap -= 0.011 if left_shape == right_shape else 0.007
        elif shapes == {"round"}:
            gap -= 0.006
        elif "complex" in shapes:
            gap -= 0.004
        if italic_pair:
            gap -= 0.004
        gap += self._pair_group_adjustment(left, right)
        return max(0.008, min(0.060, gap))

    def _pair_group_adjustment(self, left: str, right: str) -> float:
        left_upper = left.upper()
        right_upper = right.upper()
        adjustment = 0.0
        if left_upper in _OVERHANG_LETTERS and right.isalpha():
            adjustment -= 0.006
        if left_upper in _DIAGONAL_LETTERS and right_upper in _DIAGONAL_LETTERS:
            adjustment -= 0.004
        elif left_upper in _ROUND_LETTERS and right_upper in _ROUND_LETTERS:
            adjustment -= 0.002
        elif left_upper in _VERTICAL_LETTERS and right_upper in _VERTICAL_LETTERS:
            adjustment += 0.003
        return adjustment

    def _punctuation_gap(self, left: str, right: str) -> float:
        tight = set(
            "'\"`\u00b4\u2018\u2019\u201a\u201c\u201d"
            "\u00ab\u00bb\u2039\u203a.,:;!?\u00b7"
        )
        brackets = set("()[]{}")
        dashes = set("-\u2010\u2011\u2012\u2013\u2014\u2212")
        if left in tight or right in tight:
            return 0.012
        if left in brackets or right in brackets:
            return 0.018
        if left in dashes or right in dashes:
            return 0.030
        return self.profile.punctuation_gap_em

    def _side_shape(self, outline: _PreparedOutline, side: str) -> str:
        slope = outline.left_slope if side == "left" else outline.right_slope
        residual = (
            outline.left_residual if side == "left" else outline.right_residual
        )
        if residual <= 0.022:
            return "flat" if abs(slope) <= 0.10 else "diagonal"
        if residual <= 0.075:
            return "round"
        return "complex"

    def _is_italic_pair(
        self,
        previous: OpticalGlyph,
        previous_outline: _PreparedOutline,
        current: OpticalGlyph,
        current_outline: _PreparedOutline,
    ) -> bool:
        face = " ".join(str(value).lower() for value in previous.face_key + current.face_key)
        if "italic" in face or "oblique" in face:
            return True
        slopes = (
            previous_outline.left_slope,
            previous_outline.right_slope,
            current_outline.left_slope,
            current_outline.right_slope,
        )
        coherent = sum(slopes) / len(slopes)
        return abs(coherent) >= 0.13

    def _weighted_quantile(
        self,
        values: list[tuple[float, float]],
        quantile: float,
    ) -> float:
        ordered = sorted(values, key=lambda item: item[0])
        total_weight = sum(max(0.0, item[1]) for item in ordered)
        if total_weight <= 1e-9:
            return ordered[len(ordered) // 2][0]
        target = max(0.0, min(1.0, quantile)) * total_weight
        accumulated = 0.0
        for value, weight in ordered:
            accumulated += max(0.0, weight)
            if accumulated >= target:
                return value
        return ordered[-1][0]

    def _zone_weight(self, normalized_y: float) -> float:
        if -0.92 <= normalized_y <= 0.05:
            return 1.0
        if -1.08 <= normalized_y <= 0.20:
            return 0.72
        return 0.40

    def _has_space_between(
        self,
        previous: OpticalGlyph,
        current: OpticalGlyph,
        source_text: str,
    ) -> bool:
        text_start = min(previous.string_index, current.string_index)
        text_end = max(previous.string_index, current.string_index)
        return any(character.isspace() for character in source_text[text_start:text_end])

    def _same_word_script(self, previous: OpticalGlyph, current: OpticalGlyph) -> bool:
        script = self._script(previous.character)
        return script != "other" and script == self._script(current.character)

    def _supports_pair(self, left: str, right: str) -> bool:
        if not super()._supports_pair(left, right):
            return False
        left_script = self._script(left)
        right_script = self._script(right)
        calibrated_scripts = {"latin", "cyrillic", "greek", "number"}
        if left_script in calibrated_scripts and right_script in calibrated_scripts:
            return True
        left_class = self._character_class(left)
        right_class = self._character_class(right)
        return (
            left_script in calibrated_scripts
            and right_class in {"punctuation", "symbol"}
        ) or (
            right_script in calibrated_scripts
            and left_class in {"punctuation", "symbol"}
        )

    def _script(self, character: str) -> str:
        if not character:
            return "other"
        code = ord(character[0])
        if 0x0041 <= code <= 0x024F or 0x1E00 <= code <= 0x1EFF:
            return "latin"
        if 0x0400 <= code <= 0x052F or 0x2DE0 <= code <= 0x2DFF or 0xA640 <= code <= 0xA69F:
            return "cyrillic"
        if 0x0370 <= code <= 0x03FF or 0x1F00 <= code <= 0x1FFF:
            return "greek"
        if character.isdigit():
            return "number"
        return "other"


class OpticalKerningEngine:
    def __init__(self, strategy: OpticalPairStrategy | None = None) -> None:
        self.strategy = strategy or PhotoshopLikeOpticalPairStrategy()

    def offsets(
        self,
        glyphs: list[OpticalGlyph],
        source_text: str,
    ) -> dict[int, float]:
        if len(glyphs) < 2:
            return {}

        visual_order = sorted(
            range(len(glyphs)),
            key=lambda index: glyphs[index].position.x(),
        )
        spacing_order = [
            index
            for index in visual_order
            if not self._is_attached_glyph(glyphs[index])
        ]
        if not spacing_order:
            return {index: 0.0 for index in range(len(glyphs))}
        sequence_corrections = getattr(self.strategy, "corrections", None)
        if callable(sequence_corrections):
            pair_corrections = sequence_corrections(
                glyphs,
                source_text,
                spacing_order,
            )
            offsets: dict[int, float] = {}
            cumulative = 0.0
            for glyph_index in spacing_order:
                cumulative += pair_corrections.get(glyph_index, 0.0)
                offsets[glyph_index] = cumulative
            if spacing_order:
                anchor = offsets[spacing_order[0]]
                if anchor:
                    offsets = {
                        glyph_index: value - anchor
                        for glyph_index, value in offsets.items()
                    }
            return self._attach_cluster_offsets(glyphs, offsets, spacing_order)

        offsets: dict[int, float] = {}
        cumulative = 0.0
        previous_index: int | None = None
        for glyph_index in spacing_order:
            offsets[glyph_index] = cumulative
            if previous_index is None:
                previous_index = glyph_index
                continue

            previous = glyphs[previous_index]
            current = glyphs[glyph_index]
            text_start = min(previous.string_index, current.string_index)
            text_end = max(previous.string_index, current.string_index)
            if any(character.isspace() for character in source_text[text_start:text_end]):
                previous_index = glyph_index
                continue

            correction = self.strategy.correction(
                previous,
                QPointF(
                    previous.position.x() + offsets[previous_index],
                    previous.position.y(),
                ),
                current,
                QPointF(current.position.x() + cumulative, current.position.y()),
            )
            cumulative += correction
            offsets[glyph_index] = cumulative
            previous_index = glyph_index
        return self._attach_cluster_offsets(glyphs, offsets, spacing_order)

    def _is_attached_glyph(self, glyph: OpticalGlyph) -> bool:
        value = category(glyph.character) if glyph.character else "Cn"
        return value.startswith("M") or value == "Cf"

    def _attach_cluster_offsets(
        self,
        glyphs: list[OpticalGlyph],
        offsets: dict[int, float],
        spacing_order: list[int],
    ) -> dict[int, float]:
        logical_order = sorted(
            spacing_order,
            key=lambda index: glyphs[index].string_index,
        )
        logical_indexes = [glyphs[index].string_index for index in logical_order]
        for glyph_index, glyph in enumerate(glyphs):
            if glyph_index in offsets:
                continue
            insertion = bisect_left(logical_indexes, glyph.string_index)
            nearby = logical_order[
                max(0, insertion - 1) : min(len(logical_order), insertion + 2)
            ]
            anchor_index = min(
                nearby or logical_order,
                key=lambda candidate: (
                    abs(glyphs[candidate].string_index - glyph.string_index),
                    abs(glyphs[candidate].position.x() - glyph.position.x()),
                ),
            )
            offsets[glyph_index] = offsets.get(anchor_index, 0.0)
        return offsets
