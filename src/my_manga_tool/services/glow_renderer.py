from __future__ import annotations

from math import ceil, isfinite, sqrt
from zlib import crc32

import numpy as np
from PIL import Image, ImageFilter
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter

from ..models.glow import effective_glow_size, normalize_glow_settings
from ..models.gradient import GradientValue
from ..models.layer_style import LayerStyle, LayerStyleKind
from .gradient_renderer import GradientRenderer


PRECISE_FIELD_MAX_PIXELS = 1_000_000
GLOW_FIELD_CACHE_LIMIT = 3
GLOW_FIELD_CACHE_BYTES = 64 * 1024 * 1024


class GlowRenderer:
    """Builds Photoshop-like glow pixels from an unmodified source alpha."""

    def __init__(self) -> None:
        self._gradient_renderer = GradientRenderer()
        self._field_cache: list[dict[str, object]] = []

    def render(
        self,
        source_alpha: QImage,
        style: LayerStyle,
        *,
        output_scale: float = 1.0,
        seed: object = 0,
    ) -> QImage:
        if style.kind not in (LayerStyleKind.INNER_GLOW, LayerStyleKind.OUTER_GLOW):
            return self._transparent_image(source_alpha)
        if source_alpha.isNull():
            return QImage()

        settings = normalize_glow_settings(style.kind, style.settings)
        try:
            raster_scale = float(output_scale)
        except (TypeError, ValueError):
            raster_scale = 1.0
        if not isfinite(raster_scale) or raster_scale <= 0.0:
            raster_scale = 1.0
        # source_alpha may be a zoom/DPR rasterization of vector content.
        # Keep Size in document pixels by converting it to mask pixels here.
        size = effective_glow_size(settings) * raster_scale
        opacity = float(settings["opacity"]) / 100.0
        if size <= 0.0 or opacity <= 0.0:
            return self._transparent_image(source_alpha)

        source_alpha_values = self._alpha_array(source_alpha)
        if not np.any(source_alpha_values > 0.0):
            return self._transparent_image(source_alpha)

        top, bottom, left, right = self._working_bounds(
            source_alpha_values,
            style.kind,
            size,
        )
        alpha = source_alpha_values[top:bottom, left:right]
        entry = self._field_entry(source_alpha, alpha, (top, bottom, left, right))
        technique = str(settings["technique"])
        if technique == "softer":
            raw = self._softer_field(alpha, style.kind, settings, size, entry)
        else:
            raw = self._precise_field(alpha, style.kind, settings, size, entry)

        range_value = max(0.01, float(settings["range"]) / 100.0)
        ranged = np.clip(raw / range_value, 0.0, 1.0)
        shaped = self._apply_contour(
            ranged,
            settings["contour"],
            bool(settings["anti_aliased"]),
        )
        support = raw > 1e-7
        # A custom contour is allowed to start above zero. It must not revive
        # pixels outside the geometric support (or the whole work buffer would
        # become a rectangle of glow).
        shaped = np.where(support, shaped, 0.0)

        stable_seed = self._stable_seed(seed, style.id)
        noise = float(settings["noise"]) / 100.0
        if noise > 0.0:
            random_values = self._coordinate_noise(
                shaped.shape,
                stable_seed,
                origin=(left, top),
            )
            shaped = np.where(
                support,
                np.clip(shaped + random_values * noise, 0.0, 1.0),
                0.0,
            )

        if style.kind == LayerStyleKind.INNER_GLOW:
            # Clip after Contour/Noise so even aggressive transfer functions
            # preserve antialiased and semitransparent source coverage.
            shaped *= alpha
        elif technique == "precise":
            # Preserve the strength of mixed opaque/translucent components.
            # Distance supplies geometry; nearest-component coverage carries
            # alpha strength without softening the Precise cutoff itself.
            coverage = entry.get("outside_coverage")
            if isinstance(coverage, np.ndarray):
                shaped *= coverage

        colored = self._colorize(
            shaped,
            settings,
            opacity,
            stable_seed,
            origin=(left, top),
        )
        if (
            top == 0
            and left == 0
            and bottom == source_alpha.height()
            and right == source_alpha.width()
        ):
            return colored

        result = self._transparent_image(source_alpha)
        painter = QPainter(result)
        painter.drawImage(left, top, colored)
        painter.end()
        return result

    def composition_mode(self, settings: dict[str, object]) -> QPainter.CompositionMode:
        return composition_mode_for_blend(str(settings.get("blend_mode", "normal")))

    def _softer_field(
        self,
        alpha: np.ndarray,
        kind: LayerStyleKind,
        settings: dict[str, object],
        size: float,
        entry: dict[str, object],
    ) -> np.ndarray:
        if kind == LayerStyleKind.OUTER_GLOW:
            spread = float(settings["spread"]) / 100.0
            hard_radius = size * spread
            soft_radius = max(0.0, size - hard_radius)
            if hard_radius > 0.0:
                distance = self._outside_distance(entry, alpha)
                coverage = entry.get("outside_coverage")
                propagated = (
                    coverage
                    if isinstance(coverage, np.ndarray)
                    else np.ones_like(alpha, dtype=np.float32)
                )
                matte = np.maximum(
                    alpha,
                    (distance <= hard_radius).astype(np.float32) * propagated,
                )
            else:
                matte = alpha
            blurred = self._gaussian_alpha(matte, soft_radius / 3.0, size)
            return np.clip(blurred * 2.0, 0.0, 1.0)

        source = str(settings.get("source", "edge"))
        if source == "center":
            precise = self._center_inner_field(
                alpha,
                settings,
                size,
                entry,
            )
            return self._gaussian_alpha(precise, max(0.25, size / 8.0), size)

        choke = float(settings["choke"]) / 100.0
        hard_radius = size * choke
        soft_radius = max(0.0, size - hard_radius)
        if hard_radius > 0.0:
            distance = self._inside_distance(entry)
            core = (distance > hard_radius).astype(np.float32)
        else:
            core = alpha
        blurred = self._gaussian_alpha_with_transparent_halo(
            core,
            soft_radius / 3.0,
            size,
        )
        return np.clip((1.0 - blurred) * 2.0, 0.0, 1.0)

    def _precise_field(
        self,
        alpha: np.ndarray,
        kind: LayerStyleKind,
        settings: dict[str, object],
        size: float,
        entry: dict[str, object],
    ) -> np.ndarray:
        if kind == LayerStyleKind.OUTER_GLOW:
            distance = self._outside_distance(entry, alpha)
            density = float(settings["spread"]) / 100.0
            return self._edge_falloff(distance, size, density)

        if str(settings.get("source", "edge")) == "center":
            return self._center_inner_field(alpha, settings, size, entry)

        distance = self._inside_distance(entry)
        density = float(settings["choke"]) / 100.0
        return self._edge_falloff(distance, size, density)

    def _center_inner_field(
        self,
        alpha: np.ndarray,
        settings: dict[str, object],
        size: float,
        entry: dict[str, object],
    ) -> np.ndarray:
        distance = self._inside_distance(entry)
        component_max = entry.get("component_max")
        if not isinstance(component_max, np.ndarray):
            component_max = self._component_max_distance(
                entry["inside"],
                distance,
            )
            entry["component_max"] = component_max
            self._trim_field_cache()

        start = np.maximum(component_max - size, 0.0)
        raw = np.clip((distance - start) / max(size, 1e-6), 0.0, 1.0)
        choke = float(settings.get("choke", 0.0)) / 100.0
        if choke > 0.0:
            raw = np.clip(raw / max(0.05, 1.0 - choke * 0.95), 0.0, 1.0)
        return raw

    def _edge_falloff(self, distance: np.ndarray, size: float, density: float) -> np.ndarray:
        hard_radius = size * max(0.0, min(1.0, density))
        soft_radius = max(0.0, size - hard_radius)
        if soft_radius <= 1e-6:
            return (distance <= size).astype(np.float32)
        return np.where(
            distance <= hard_radius,
            1.0,
            np.clip(1.0 - (distance - hard_radius) / soft_radius, 0.0, 1.0),
        ).astype(np.float32)

    def _gaussian_alpha(self, alpha: np.ndarray, radius: float, support: float) -> np.ndarray:
        if radius <= 0.01:
            return alpha.astype(np.float32, copy=True)

        occupied_rows = np.flatnonzero(np.any(alpha > 0.0, axis=1))
        occupied_columns = np.flatnonzero(np.any(alpha > 0.0, axis=0))
        if occupied_rows.size == 0 or occupied_columns.size == 0:
            return np.zeros_like(alpha, dtype=np.float32)
        margin = max(2, ceil(support) + 2)
        top = max(0, int(occupied_rows[0]) - margin)
        bottom = min(alpha.shape[0], int(occupied_rows[-1]) + margin + 1)
        left = max(0, int(occupied_columns[0]) - margin)
        right = min(alpha.shape[1], int(occupied_columns[-1]) + margin + 1)

        source = np.clip(alpha[top:bottom, left:right] * 255.0, 0, 255).astype(np.uint8)
        blurred = Image.fromarray(source, mode="L").filter(ImageFilter.GaussianBlur(radius=radius))
        result = np.zeros_like(alpha, dtype=np.float32)
        result[top:bottom, left:right] = np.asarray(blurred, dtype=np.float32) / 255.0
        return result

    def _gaussian_alpha_with_transparent_halo(
        self,
        alpha: np.ndarray,
        radius: float,
        support: float,
    ) -> np.ndarray:
        if radius <= 0.01:
            return alpha.astype(np.float32, copy=True)
        halo = max(2, ceil(support) + 2)
        padded = np.pad(alpha, halo, mode="constant", constant_values=0.0)
        blurred = self._gaussian_alpha(padded, radius, support)
        return blurred[halo:-halo, halo:-halo]

    def _apply_contour(
        self,
        values: np.ndarray,
        contour: object,
        anti_aliased: bool,
    ) -> np.ndarray:
        points = []
        if isinstance(contour, dict):
            payload = contour.get("points", [])
            if isinstance(payload, list):
                for point in payload:
                    if not isinstance(point, dict):
                        continue
                    try:
                        points.append((float(point.get("x", 0.0)), float(point.get("y", 0.0))))
                    except (TypeError, ValueError):
                        continue
        if len(points) < 2:
            points = [(0.0, 0.0), (1.0, 1.0)]
        points = sorted(points, key=lambda point: point[0])
        xs = np.asarray([max(0.0, min(1.0, point[0])) for point in points], dtype=np.float32)
        ys = np.asarray([max(0.0, min(1.0, point[1])) for point in points], dtype=np.float32)

        lut_x = np.linspace(0.0, 1.0, 256, dtype=np.float32)
        lut = np.interp(lut_x, xs, ys).astype(np.float32)
        positions = np.clip(values, 0.0, 1.0) * 255.0
        if not anti_aliased:
            return lut[np.rint(positions).astype(np.uint8)]
        lower = np.floor(positions).astype(np.uint8)
        upper = np.minimum(lower.astype(np.uint16) + 1, 255).astype(np.uint8)
        fraction = positions - lower
        return lut[lower] * (1.0 - fraction) + lut[upper] * fraction

    def _colorize(
        self,
        shaped: np.ndarray,
        settings: dict[str, object],
        effect_opacity: float,
        stable_seed: int,
        *,
        origin: tuple[int, int] = (0, 0),
    ) -> QImage:
        height, width = shaped.shape
        position = np.clip(shaped, 0.0, 1.0)
        if str(settings.get("fill_type", "solid")) == "gradient":
            jitter = float(settings.get("jitter", 0.0)) / 100.0
            if jitter > 0.0:
                position = np.clip(
                    position
                    + self._coordinate_noise(
                        shaped.shape,
                        stable_seed ^ 0xA511E9B3,
                        origin=origin,
                    )
                    * jitter,
                    0.0,
                    1.0,
                )
            gradient = GradientValue.from_dict(settings.get("gradient"))
            color_lut = np.empty((256, 4), dtype=np.float32)
            for index in range(256):
                sample = index / 255.0 * 100.0
                color = self._gradient_renderer.sample_color(gradient, sample)
                color_lut[index, 0] = color.red()
                color_lut[index, 1] = color.green()
                color_lut[index, 2] = color.blue()
                color_lut[index, 3] = self._gradient_renderer.sample_opacity(gradient, sample) / 100.0
            indices = np.rint(position * 255.0).astype(np.uint8)
            rgba = color_lut[indices]
            final_alpha = shaped * rgba[:, :, 3] * effect_opacity
        else:
            color = QColor(str(settings.get("color", "#36c28f")))
            if not color.isValid():
                color = QColor("#36c28f")
            rgba = np.empty((height, width, 4), dtype=np.float32)
            rgba[:, :, 0] = color.red()
            rgba[:, :, 1] = color.green()
            rgba[:, :, 2] = color.blue()
            rgba[:, :, 3] = color.alphaF()
            final_alpha = shaped * color.alphaF() * effect_opacity

        output = np.empty((height, width, 4), dtype=np.uint8)
        output[:, :, :3] = np.clip(rgba[:, :, :3], 0, 255).astype(np.uint8)
        output[:, :, 3] = np.clip(final_alpha * 255.0, 0, 255).astype(np.uint8)
        return QImage(
            output.data,
            width,
            height,
            int(output.strides[0]),
            QImage.Format.Format_RGBA8888,
        ).copy()

    def _working_bounds(
        self,
        alpha: np.ndarray,
        kind: LayerStyleKind,
        size: float,
    ) -> tuple[int, int, int, int]:
        occupied_rows = np.flatnonzero(np.any(alpha > 0.0, axis=1))
        occupied_columns = np.flatnonzero(np.any(alpha > 0.0, axis=0))
        if occupied_rows.size == 0 or occupied_columns.size == 0:
            return (0, alpha.shape[0], 0, alpha.shape[1])

        margin = ceil(size) + 2 if kind == LayerStyleKind.OUTER_GLOW else 0
        top = max(0, int(occupied_rows[0]) - margin)
        bottom = min(alpha.shape[0], int(occupied_rows[-1]) + margin + 1)
        left = max(0, int(occupied_columns[0]) - margin)
        right = min(alpha.shape[1], int(occupied_columns[-1]) + margin + 1)
        return top, bottom, left, right

    def _field_entry(
        self,
        source: QImage,
        alpha: np.ndarray,
        bounds: tuple[int, int, int, int],
    ) -> dict[str, object]:
        # Geometry must retain weak components even when the same layer also
        # contains opaque pixels. Original float coverage is applied again to
        # Inner Glow and drives Softer directly, so this non-zero support does
        # not binarize the visible antialiased result.
        inside = alpha > 0.0
        packed = np.packbits(inside, axis=None)
        coverage_bytes = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)
        key = (
            source.width(),
            source.height(),
            bounds,
            int(inside.sum()),
            crc32(packed.tobytes()) & 0xFFFFFFFF,
            crc32(coverage_bytes.tobytes()) & 0xFFFFFFFF,
        )
        for index, entry in enumerate(self._field_cache):
            if entry["key"] == key:
                self._field_cache.append(self._field_cache.pop(index))
                return entry

        entry: dict[str, object] = {
            "key": key,
            "inside": inside,
        }
        self._field_cache.append(entry)
        self._trim_field_cache()
        return entry

    def _outside_distance(
        self,
        entry: dict[str, object],
        alpha: np.ndarray | None = None,
    ) -> np.ndarray:
        distance = entry.get("outside_distance")
        coverage = entry.get("outside_coverage")
        if isinstance(distance, np.ndarray) and (
            alpha is None or isinstance(coverage, np.ndarray)
        ):
            return distance
        inside = entry["inside"]
        if alpha is None:
            distance = self._distance_to_seeds(inside)
        else:
            component_alpha = entry.get("component_alpha")
            if not isinstance(component_alpha, np.ndarray):
                component_alpha = self._component_max_distance(inside, alpha)
                entry["component_alpha"] = component_alpha
            distance, coverage = self._distance_and_coverage_to_seeds(
                inside,
                component_alpha,
            )
            coverage[inside] = alpha[inside]
            entry["outside_coverage"] = coverage
        distance[inside] = 0.0
        entry["outside_distance"] = distance
        self._trim_field_cache()
        return distance

    def _inside_distance(self, entry: dict[str, object]) -> np.ndarray:
        distance = entry.get("inside_distance")
        if isinstance(distance, np.ndarray):
            return distance
        inside = entry["inside"]
        # Pixels beyond the image are transparent too. The one-pixel frame is
        # essential for an opaque raster that touches every buffer edge.
        padded_outside = np.pad(~inside, 1, mode="constant", constant_values=True)
        distance = self._distance_to_seeds(padded_outside)[1:-1, 1:-1]
        distance[~inside] = 0.0
        entry["inside_distance"] = distance
        self._trim_field_cache()
        return distance

    def _distance_to_seeds(self, seeds: np.ndarray) -> np.ndarray:
        if not np.any(seeds):
            return np.full(seeds.shape, np.inf, dtype=np.float32)

        height, width = seeds.shape
        pixel_count = height * width
        if pixel_count > PRECISE_FIELD_MAX_PIXELS:
            scale = sqrt(PRECISE_FIELD_MAX_PIXELS / pixel_count)
            small_width = max(1, round(width * scale))
            small_height = max(1, round(height * scale))
            small = Image.fromarray(seeds.astype(np.uint8) * 255, mode="L").resize(
                (small_width, small_height),
                Image.Resampling.BOX,
            )
            # BOX + >0 behaves like a conservative max reduction at the scale
            # used here, preserving one-pixel text and line seeds.
            small_distance = self._jump_flood(np.asarray(small) > 0) / max(scale, 1e-6)
            restored = Image.fromarray(small_distance.astype(np.float32), mode="F").resize(
                (width, height),
                Image.Resampling.BILINEAR,
            )
            return np.array(restored, dtype=np.float32, copy=True)
        return self._jump_flood(seeds)

    def _distance_and_coverage_to_seeds(
        self,
        seeds: np.ndarray,
        seed_values: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        if not np.any(seeds):
            return (
                np.full(seeds.shape, np.inf, dtype=np.float32),
                np.zeros(seeds.shape, dtype=np.float32),
            )

        height, width = seeds.shape
        pixel_count = height * width
        if pixel_count > PRECISE_FIELD_MAX_PIXELS:
            scale = sqrt(PRECISE_FIELD_MAX_PIXELS / pixel_count)
            small_width = max(1, round(width * scale))
            small_height = max(1, round(height * scale))
            seed_image = Image.fromarray(seeds.astype(np.uint8) * 255, mode="L")
            alpha_image = Image.fromarray(
                np.clip(seed_values * 255.0, 0, 255).astype(np.uint8),
                mode="L",
            )
            small_support = np.asarray(
                seed_image.resize((small_width, small_height), Image.Resampling.BOX),
                dtype=np.float32,
            )
            small_alpha = np.asarray(
                alpha_image.resize((small_width, small_height), Image.Resampling.BOX),
                dtype=np.float32,
            )
            small_seeds = small_support > 0.0
            small_values = np.zeros_like(small_support, dtype=np.float32)
            np.divide(
                small_alpha,
                small_support,
                out=small_values,
                where=small_support > 0.0,
            )
            distance, seed_y, seed_x = self._jump_flood_details(small_seeds)
            valid = seed_x >= 0
            coverage = np.zeros_like(distance, dtype=np.float32)
            coverage[valid] = small_values[seed_y[valid], seed_x[valid]]
            distance /= max(scale, 1e-6)
            distance_image = Image.fromarray(distance.astype(np.float32), mode="F").resize(
                (width, height),
                Image.Resampling.BILINEAR,
            )
            coverage_image = Image.fromarray(coverage.astype(np.float32), mode="F").resize(
                (width, height),
                Image.Resampling.BILINEAR,
            )
            return (
                np.array(distance_image, dtype=np.float32, copy=True),
                np.array(coverage_image, dtype=np.float32, copy=True),
            )

        distance, seed_y, seed_x = self._jump_flood_details(seeds)
        valid = seed_x >= 0
        coverage = np.zeros_like(distance, dtype=np.float32)
        coverage[valid] = seed_values[seed_y[valid], seed_x[valid]]
        return distance, coverage

    def _jump_flood(self, seeds: np.ndarray) -> np.ndarray:
        return self._jump_flood_details(seeds)[0]

    def _jump_flood_details(
        self,
        seeds: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        height, width = seeds.shape
        yy, xx = np.indices((height, width), dtype=np.int32)
        seed_x = np.where(seeds, xx, -1).astype(np.int32)
        seed_y = np.where(seeds, yy, -1).astype(np.int32)
        best = np.where(seeds, 0.0, np.inf).astype(np.float32)

        step = 1 << max(0, (max(height, width) - 1).bit_length() - 1)
        while step >= 1:
            for dy in (-step, 0, step):
                for dx in (-step, 0, step):
                    if dx == 0 and dy == 0:
                        continue
                    candidate_x = self._shift(seed_x, dy, dx)
                    candidate_y = self._shift(seed_y, dy, dx)
                    valid = candidate_x >= 0
                    delta_x = (xx - candidate_x).astype(np.float32)
                    delta_y = (yy - candidate_y).astype(np.float32)
                    distance = delta_x * delta_x + delta_y * delta_y
                    update = valid & (distance < best)
                    best[update] = distance[update]
                    seed_x[update] = candidate_x[update]
                    seed_y[update] = candidate_y[update]
            step //= 2
        np.sqrt(best, out=best)
        return best, seed_y, seed_x

    def _shift(self, values: np.ndarray, dy: int, dx: int) -> np.ndarray:
        height, width = values.shape
        shifted = np.full_like(values, -1)
        if abs(dy) >= height or abs(dx) >= width:
            return shifted
        source_top = max(0, -dy)
        source_bottom = min(height, height - dy)
        target_top = max(0, dy)
        target_bottom = min(height, height + dy)
        source_left = max(0, -dx)
        source_right = min(width, width - dx)
        target_left = max(0, dx)
        target_right = min(width, width + dx)
        shifted[target_top:target_bottom, target_left:target_right] = values[
            source_top:source_bottom,
            source_left:source_right,
        ]
        return shifted

    def _component_max_distance(self, inside: object, distance: np.ndarray) -> np.ndarray:
        mask = np.asarray(inside, dtype=bool)
        height, _width = mask.shape
        parents: list[int] = []
        runs_by_row: list[list[tuple[int, int, int]]] = []
        previous: list[tuple[int, int, int]] = []

        def make_label() -> int:
            label = len(parents)
            parents.append(label)
            return label

        def find(label: int) -> int:
            while parents[label] != label:
                parents[label] = parents[parents[label]]
                label = parents[label]
            return label

        def union(left: int, right: int) -> None:
            left_root = find(left)
            right_root = find(right)
            if left_root != right_root:
                parents[right_root] = left_root

        for y in range(height):
            padded = np.pad(mask[y].astype(np.int8), (1, 1))
            changes = np.diff(padded)
            starts = np.flatnonzero(changes == 1)
            ends = np.flatnonzero(changes == -1) - 1
            current: list[tuple[int, int, int]] = []
            previous_index = 0
            for start, end in zip(starts.tolist(), ends.tolist(), strict=False):
                overlaps: list[int] = []
                while previous_index < len(previous) and previous[previous_index][1] < start:
                    previous_index += 1
                scan = previous_index
                while scan < len(previous) and previous[scan][0] <= end:
                    overlaps.append(previous[scan][2])
                    scan += 1
                label = overlaps[0] if overlaps else make_label()
                for other in overlaps[1:]:
                    union(label, other)
                current.append((start, end, label))
            runs_by_row.append(current)
            previous = current

        maximums: dict[int, float] = {}
        for y, runs in enumerate(runs_by_row):
            for start, end, label in runs:
                root = find(label)
                value = float(distance[y, start : end + 1].max(initial=0.0))
                maximums[root] = max(maximums.get(root, 0.0), value)

        result = np.zeros(distance.shape, dtype=np.float32)
        for y, runs in enumerate(runs_by_row):
            for start, end, label in runs:
                result[y, start : end + 1] = maximums.get(find(label), 0.0)
        return result

    def _coordinate_noise(
        self,
        shape: tuple[int, int],
        seed: int,
        *,
        origin: tuple[int, int] = (0, 0),
    ) -> np.ndarray:
        height, width = shape
        yy, xx = np.indices((height, width), dtype=np.uint32)
        xx += np.uint32(max(0, origin[0]))
        yy += np.uint32(max(0, origin[1]))
        values = xx * np.uint32(0x1F123BB5) + yy * np.uint32(0x5F356495)
        values ^= np.uint32(seed)
        values ^= values >> np.uint32(16)
        values *= np.uint32(0x7FEB352D)
        values ^= values >> np.uint32(15)
        values *= np.uint32(0x846CA68B)
        values ^= values >> np.uint32(16)
        return values.astype(np.float64).astype(np.float32) / np.float32(2**31) - 1.0

    def _stable_seed(self, seed: object, style_id: str) -> int:
        payload = f"{seed}:{style_id}".encode("utf-8", errors="replace")
        return crc32(payload) & 0xFFFFFFFF

    def _alpha_array(self, image: QImage) -> np.ndarray:
        if image.format() in (
            QImage.Format.Format_Grayscale8,
            QImage.Format.Format_Alpha8,
        ):
            height = image.height()
            width = image.width()
            bytes_per_line = image.bytesPerLine()
            buffer = np.frombuffer(
                image.constBits(),
                dtype=np.uint8,
                count=bytes_per_line * height,
            ).reshape(height, bytes_per_line)
            return buffer[:, :width].astype(np.float32) / 255.0

        source = image.convertToFormat(QImage.Format.Format_RGBA8888)
        height = source.height()
        width = source.width()
        bytes_per_line = source.bytesPerLine()
        buffer = np.frombuffer(
            source.constBits(),
            dtype=np.uint8,
            count=bytes_per_line * height,
        ).reshape(height, bytes_per_line)
        rgba = buffer[:, : width * 4].reshape(height, width, 4)
        return rgba[:, :, 3].astype(np.float32) / 255.0

    def _transparent_image(self, source: QImage) -> QImage:
        image = QImage(source.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        return image

    def _trim_field_cache(self) -> None:
        while len(self._field_cache) > GLOW_FIELD_CACHE_LIMIT:
            self._field_cache.pop(0)

        def entry_bytes(entry: dict[str, object]) -> int:
            return sum(
                value.nbytes
                for value in entry.values()
                if isinstance(value, np.ndarray)
            )

        while (
            len(self._field_cache) > 1
            and sum(entry_bytes(entry) for entry in self._field_cache) > GLOW_FIELD_CACHE_BYTES
        ):
            self._field_cache.pop(0)
        if (
            len(self._field_cache) == 1
            and entry_bytes(self._field_cache[0]) > GLOW_FIELD_CACHE_BYTES
        ):
            self._field_cache.clear()


def composition_mode_for_blend(value: str) -> QPainter.CompositionMode:
    modes = {
        "normal": QPainter.CompositionMode.CompositionMode_SourceOver,
        "multiply": QPainter.CompositionMode.CompositionMode_Multiply,
        "screen": QPainter.CompositionMode.CompositionMode_Screen,
        "color_dodge": QPainter.CompositionMode.CompositionMode_ColorDodge,
        "linear_dodge": QPainter.CompositionMode.CompositionMode_Plus,
        "overlay": QPainter.CompositionMode.CompositionMode_Overlay,
        "darken": QPainter.CompositionMode.CompositionMode_Darken,
        "lighten": QPainter.CompositionMode.CompositionMode_Lighten,
        "color_burn": QPainter.CompositionMode.CompositionMode_ColorBurn,
        "soft_light": QPainter.CompositionMode.CompositionMode_SoftLight,
        "hard_light": QPainter.CompositionMode.CompositionMode_HardLight,
        "difference": QPainter.CompositionMode.CompositionMode_Difference,
        "exclusion": QPainter.CompositionMode.CompositionMode_Exclusion,
    }
    return modes.get(value, QPainter.CompositionMode.CompositionMode_SourceOver)
