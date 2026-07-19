from __future__ import annotations

import unittest
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QPainterPath, QTextLayout
from PySide6.QtWidgets import QApplication

from my_manga_tool.models.text import (
    TextContent,
    TextDirection,
    TextGeometry,
    TextLayerData,
    TextLayoutPreferences,
    TextStyle,
)
from my_manga_tool.services.optical_kerning import (
    OpticalGlyph,
    OpticalKerningEngine,
    OutlineOpticalPairStrategy,
    PhotoshopLikeOpticalPairStrategy,
)
from my_manga_tool.services.text_engine import TextEngine


_APP = QApplication.instance() or QApplication([])


def _rect_glyph(
    character: str,
    string_index: int,
    x: float,
    *,
    em_size: float = 100.0,
    glyph_index: int = 1,
    italic_slant: float = 0.0,
) -> OpticalGlyph:
    path = QPainterPath()
    path.moveTo(italic_slant, -0.8 * em_size)
    path.lineTo(0.4 * em_size + italic_slant, -0.8 * em_size)
    path.lineTo(0.4 * em_size, 0.0)
    path.lineTo(0.0, 0.0)
    path.closeSubpath()
    return OpticalGlyph(
        path=path,
        position=QPointF(x, 0.0),
        string_index=string_index,
        glyph_index=glyph_index,
        character=character,
        face_key=("Production Test", "Italic" if italic_slant else "Regular"),
        em_size=em_size,
    )


def _shaped_glyphs(
    engine: TextEngine,
    data: TextLayerData,
    width: int,
) -> tuple[list[OpticalGlyph], float]:
    document = engine._build_document(data, width)
    document.size()
    font = engine.font_for_text(data)
    metrics = QFontMetricsF(font)
    em_size = max(1.0, metrics.ascent() + metrics.descent())
    flags = (
        QTextLayout.GlyphRunRetrievalFlag.RetrieveGlyphIndexes
        | QTextLayout.GlyphRunRetrievalFlag.RetrieveGlyphPositions
        | QTextLayout.GlyphRunRetrievalFlag.RetrieveStringIndexes
    )
    glyphs: list[OpticalGlyph] = []
    block = document.begin()
    while block.isValid():
        text_layout = block.layout()
        block_text = block.text()
        for line_index in range(text_layout.lineCount()):
            line = text_layout.lineAt(line_index)
            for run in line.glyphRuns(line.textStart(), line.textLength(), flags):
                string_indexes = run.stringIndexes()
                for index, (glyph_index, position) in enumerate(
                    zip(run.glyphIndexes(), run.positions(), strict=False)
                ):
                    if index >= len(string_indexes):
                        continue
                    string_index = int(string_indexes[index])
                    path = run.rawFont().pathForGlyph(glyph_index)
                    if path.isEmpty():
                        continue
                    glyphs.append(
                        OpticalGlyph(
                            path=path,
                            position=QPointF(position),
                            string_index=string_index,
                            glyph_index=int(glyph_index),
                            character=block_text[string_index],
                            face_key=(
                                font.family(),
                                font.styleName(),
                                int(font.weight()),
                                bool(font.italic()),
                            ),
                            em_size=em_size,
                        )
                    )
        block = block.next()
    return glyphs, em_size


class OpticalKerningProductionTests(unittest.TestCase):
    def test_default_engine_uses_photoshop_like_v2_strategy(self) -> None:
        engine = OpticalKerningEngine()

        self.assertIsInstance(engine.strategy, PhotoshopLikeOpticalPairStrategy)
        self.assertEqual("photoshop-like-v2", engine.strategy.profile.version)

    def test_outline_pair_is_deterministic_cached_and_handles_italic(self) -> None:
        strategy = OutlineOpticalPairStrategy()
        left = _rect_glyph("A", 0, 0.0, italic_slant=16.0)
        right = _rect_glyph("V", 1, 62.0, glyph_index=2, italic_slant=-10.0)

        first = strategy.correction(left, left.position, right, right.position)
        second = strategy.correction(left, left.position, right, right.position)

        self.assertLess(first, 0.0)
        self.assertAlmostEqual(first, second)
        self.assertEqual(1, strategy.pair_cache_size)

    def test_normalized_result_is_consistent_across_font_sizes(self) -> None:
        strategy = OutlineOpticalPairStrategy()
        small_left = _rect_glyph("T", 0, 0.0, em_size=50.0)
        small_right = _rect_glyph("o", 1, 31.0, em_size=50.0, glyph_index=2)
        large_left = _rect_glyph("T", 0, 0.0, em_size=100.0)
        large_right = _rect_glyph("o", 1, 62.0, em_size=100.0, glyph_index=2)

        small = strategy.correction(
            small_left,
            small_left.position,
            small_right,
            small_right.position,
        )
        large = strategy.correction(
            large_left,
            large_left.position,
            large_right,
            large_right.position,
        )

        self.assertAlmostEqual(small / 50.0, large / 100.0, places=4)

    def test_punctuation_uses_outline_or_safe_side_bearing_fallback(self) -> None:
        strategy = OutlineOpticalPairStrategy()
        letter = _rect_glyph("A", 0, 0.0)
        comma = _rect_glyph(",", 1, 58.0, glyph_index=3)
        # Move the comma contour below the baseline so it shares no scan band
        # with the capital and exercises the production fallback.
        comma.path.translate(0.0, 40.0)

        correction = strategy.correction(
            letter,
            letter.position,
            comma,
            comma.position,
        )

        self.assertTrue(-18.0 <= correction <= 10.0)
        self.assertNotEqual(0.0, correction)

    def test_spaces_and_connected_arabic_are_not_post_shaped(self) -> None:
        engine = OpticalKerningEngine()
        spaced = engine.offsets(
            [_rect_glyph("A", 0, 0.0), _rect_glyph("V", 2, 90.0, glyph_index=2)],
            "A V",
        )
        arabic = engine.offsets(
            [_rect_glyph("ا", 0, 0.0), _rect_glyph("ب", 1, 62.0, glyph_index=2)],
            "اب",
        )

        self.assertEqual(0.0, spaced[1])
        self.assertEqual(0.0, arabic[1])

    def test_v2_keeps_combining_mark_attached_while_kerning_next_base(self) -> None:
        engine = OpticalKerningEngine()
        base = _rect_glyph("A", 0, 0.0)
        mark = _rect_glyph("\u0301", 1, 16.0, glyph_index=2)
        next_base = _rect_glyph("V", 2, 62.0, glyph_index=3, italic_slant=-8.0)

        offsets = engine.offsets([base, mark, next_base], "A\u0301V")

        self.assertEqual(offsets[0], offsets[1])
        self.assertNotEqual(offsets[0], offsets[2])

    def test_v2_leaves_uncalibrated_complex_scripts_to_harfbuzz(self) -> None:
        engine = OpticalKerningEngine()
        offsets = engine.offsets(
            [
                _rect_glyph("\u0915", 0, 0.0),
                _rect_glyph("\u0937", 1, 62.0, glyph_index=2),
            ],
            "\u0915\u0937",
        )

        self.assertEqual(0.0, offsets[0])
        self.assertEqual(0.0, offsets[1])

    def test_strategy_is_replaceable_without_text_engine_changes(self) -> None:
        class CalibratedStrategy:
            def correction(self, previous, previous_position, current, current_position):
                del previous, previous_position, current, current_position
                return -7.5

        engine = OpticalKerningEngine(CalibratedStrategy())
        offsets = engine.offsets(
            [_rect_glyph("A", 0, 0.0), _rect_glyph("V", 1, 62.0, glyph_index=2)],
            "AV",
        )

        self.assertAlmostEqual(-7.5, offsets[1])

    def test_pair_and_outline_caches_are_strictly_bounded(self) -> None:
        strategy = OutlineOpticalPairStrategy(
            outline_cache_limit=6,
            pair_cache_limit=4,
        )
        for index in range(12):
            left = _rect_glyph(
                chr(ord("A") + index % 20),
                0,
                0.0,
                glyph_index=index * 2 + 1,
            )
            right = _rect_glyph(
                chr(ord("a") + index % 20),
                1,
                60.0 + index,
                glyph_index=index * 2 + 2,
            )
            strategy.correction(left, left.position, right, right.position)

        self.assertLessEqual(strategy.pair_cache_size, 4)
        self.assertLessEqual(len(strategy._outline_cache), 6)

    def test_v2_cyrillic_word_has_bounded_compression_and_stable_rhythm(self) -> None:
        strategy = PhotoshopLikeOpticalPairStrategy()
        engine = OpticalKerningEngine(strategy)
        text = "\u041f\u0420\u041e\u0418\u0417\u041e\u0428\u041b\u041e"
        glyphs = [
            _rect_glyph(
                character,
                index,
                index * 64.0,
                glyph_index=index + 10,
                italic_slant=14.0 if index % 2 == 0 else 8.0,
            )
            for index, character in enumerate(text)
        ]

        offsets = engine.offsets(glyphs, text)
        corrections = [
            (offsets[index] - offsets[index - 1]) / 100.0
            for index in range(1, len(glyphs))
        ]
        span_em = (glyphs[-1].position.x() - glyphs[0].position.x()) / 100.0
        budget = min(
            strategy.profile.max_word_compression_ratio * span_em,
            strategy.profile.max_word_compression_per_pair_em * len(corrections),
        )

        self.assertGreaterEqual(sum(corrections), -budget - 1e-6)
        self.assertLessEqual(
            max(abs(right - left) for left, right in zip(corrections, corrections[1:])),
            strategy.profile.max_context_jump_em + 1e-6,
        )
        self.assertGreater(strategy.pair_cache_size, 1)

    def test_v2_collision_guard_separates_overlapping_italic_ink(self) -> None:
        strategy = PhotoshopLikeOpticalPairStrategy()
        left = _rect_glyph("\u041b", 0, 0.0, italic_slant=18.0)
        right = _rect_glyph("\u0423", 1, 32.0, glyph_index=2, italic_slant=14.0)

        measurement = strategy._measurement(
            left,
            left.position,
            right,
            right.position,
        )
        correction = strategy.correction(
            left,
            left.position,
            right,
            right.position,
        ) / 100.0

        self.assertGreater(correction, 0.0)
        self.assertGreaterEqual(
            measurement.collision_gap_em + correction,
            strategy.profile.italic_collision_floor_em - 1e-6,
        )

    def test_v2_uses_different_calibration_for_flat_and_diagonal_sides(self) -> None:
        strategy = PhotoshopLikeOpticalPairStrategy()
        flat_left = _rect_glyph("\u041f", 0, 0.0)
        flat_right = _rect_glyph("\u041d", 1, 64.0, glyph_index=2)
        diagonal_left = _rect_glyph("\u0410", 0, 0.0, glyph_index=3, italic_slant=18.0)
        diagonal_right = _rect_glyph(
            "\u0423",
            1,
            64.0,
            glyph_index=4,
            italic_slant=-12.0,
        )

        flat = strategy._measurement(
            flat_left,
            flat_left.position,
            flat_right,
            flat_right.position,
        )
        diagonal = strategy._measurement(
            diagonal_left,
            diagonal_left.position,
            diagonal_right,
            diagonal_right.position,
        )

        self.assertNotEqual(flat.desired_gap_em, diagonal.desired_gap_em)
        self.assertLess(diagonal.desired_gap_em, flat.desired_gap_em)

    def test_v2_has_script_pair_calibration_beyond_outline_class(self) -> None:
        strategy = PhotoshopLikeOpticalPairStrategy()
        overhang = strategy._measurement(
            _rect_glyph("\u0422", 0, 0.0, glyph_index=1),
            QPointF(0, 0),
            _rect_glyph("\u041e", 1, 64.0, glyph_index=2),
            QPointF(64, 0),
        )
        neutral = strategy._measurement(
            _rect_glyph("\u041d", 0, 0.0, glyph_index=3),
            QPointF(0, 0),
            _rect_glyph("\u041e", 1, 64.0, glyph_index=2),
            QPointF(64, 0),
        )

        self.assertLess(overhang.desired_gap_em, neutral.desired_gap_em)

    def test_v2_preserves_tracking_instead_of_optically_cancelling_it(self) -> None:
        strategy = PhotoshopLikeOpticalPairStrategy()
        base_left = _rect_glyph("A", 0, 0.0, italic_slant=12.0)
        base_right = _rect_glyph("V", 1, 62.0, glyph_index=2, italic_slant=-8.0)
        tracked_left = _rect_glyph("A", 0, 0.0, italic_slant=12.0)
        tracked_right = _rect_glyph("V", 1, 82.0, glyph_index=2, italic_slant=-8.0)
        tracked_left.tracking = 20.0
        tracked_right.tracking = 20.0

        base_correction = strategy.correction(
            base_left,
            base_left.position,
            base_right,
            base_right.position,
        )
        tracked_correction = strategy.correction(
            tracked_left,
            tracked_left.position,
            tracked_right,
            tracked_right.position,
        )

        self.assertAlmostEqual(base_correction, tracked_correction, places=4)

    def test_v2_measurement_cache_is_strictly_bounded(self) -> None:
        strategy = PhotoshopLikeOpticalPairStrategy(
            outline_cache_limit=8,
            pair_cache_limit=5,
        )
        for index in range(16):
            left = _rect_glyph(
                chr(0x0410 + index % 20),
                0,
                0.0,
                glyph_index=index * 2 + 1,
            )
            right = _rect_glyph(
                chr(0x0430 + index % 20),
                1,
                58.0 + index,
                glyph_index=index * 2 + 2,
            )
            strategy.correction(left, left.position, right, right.position)

        self.assertLessEqual(strategy.pair_cache_size, 5)
        self.assertLessEqual(len(strategy._outline_cache), 8)

    def test_v2_real_cyrillic_italic_and_handwritten_fonts_stay_calibrated(self) -> None:
        font_cases = [
            (Path("C:/Windows/Fonts/ariali.ttf"), True),
            (Path("C:/Windows/Fonts/comici.ttf"), True),
            (Path("C:/Windows/Fonts/segoepr.ttf"), False),
        ]
        available = [case for case in font_cases if case[0].exists()]
        if not available:
            self.skipTest("Windows Cyrillic font fixtures are unavailable")

        text = "\u041f\u0420\u041e\u0418\u0417\u041e\u0428\u041b\u041e"
        for font_path, italic in available:
            with self.subTest(font=font_path.name):
                engine = TextEngine()
                data = TextLayerData(
                    TextContent(text),
                    TextStyle(
                        font_family="Fixture",
                        font_path=font_path,
                        font_size=64,
                        italic=italic,
                    ),
                    TextGeometry(QRectF(0, 0, 1600, 160)),
                    TextLayoutPreferences(kerning_mode="optical"),
                )
                glyphs, em_size = _shaped_glyphs(engine, data, 1600)
                offsets = engine._optical_kerning.offsets(glyphs, text)
                order = sorted(
                    range(len(glyphs)),
                    key=lambda index: glyphs[index].position.x(),
                )
                corrections = [
                    (offsets[right] - offsets[left]) / em_size
                    for left, right in zip(order, order[1:])
                ]
                strategy = engine._optical_kerning.strategy
                span_em = (
                    glyphs[order[-1]].position.x()
                    - glyphs[order[0]].position.x()
                ) / em_size
                budget = min(
                    strategy.profile.max_word_compression_ratio * span_em,
                    strategy.profile.max_word_compression_per_pair_em
                    * len(corrections),
                )

                self.assertEqual(len(text), len(glyphs))
                self.assertGreater(len({glyph.glyph_index for glyph in glyphs}), 5)
                self.assertGreaterEqual(sum(corrections), -budget - 1e-6)
                self.assertLessEqual(
                    max(
                        abs(right - left)
                        for left, right in zip(corrections, corrections[1:])
                    ),
                    strategy.profile.max_context_jump_em + 1e-6,
                )
                self.assertTrue(
                    all(
                        -strategy.profile.tighten_limit_em <= correction
                        <= strategy.profile.loosen_limit_em
                        for correction in corrections
                    )
                )

    def test_qt_shaping_glyph_runs_feed_optical_renderer(self) -> None:
        arial_path = Path("C:/Windows/Fonts/arial.ttf")
        data = TextLayerData(
            TextContent("office, AV -- \u041b\u0423\u041d\u0410"),
            TextStyle(
                font_family="Arial",
                font_path=arial_path if arial_path.exists() else None,
                font_size=28,
            ),
            TextGeometry(QRectF(0, 0, 500, 100), direction=TextDirection.AUTO),
            TextLayoutPreferences(kerning_mode="optical"),
        )
        engine = TextEngine()
        document = engine._build_document(data, 500)
        document.size()
        line = document.begin().layout().lineAt(0)
        flags = (
            QTextLayout.GlyphRunRetrievalFlag.RetrieveGlyphIndexes
            | QTextLayout.GlyphRunRetrievalFlag.RetrieveGlyphPositions
            | QTextLayout.GlyphRunRetrievalFlag.RetrieveStringIndexes
        )
        shaped_runs = line.glyphRuns(line.textStart(), line.textLength(), flags)

        self.assertTrue(shaped_runs)
        self.assertTrue(all(run.glyphIndexes() for run in shaped_runs))
        self.assertTrue(all(run.positions() for run in shaped_runs))
        if arial_path.exists():
            self.assertGreater(
                len(
                    {
                        glyph_index
                        for run in shaped_runs
                        for glyph_index in run.glyphIndexes()
                    }
                ),
                5,
            )
        self.assertFalse(engine.font_for_text(data).kerning())
        self.assertFalse(engine.render_path(data, QSize(500, 100)).isEmpty())
        self.assertGreater(engine._optical_kerning.strategy.pair_cache_size, 0)

    def test_optical_raster_render_uses_the_shaped_vector_result(self) -> None:
        data = TextLayerData(
            TextContent("AVATAR, To."),
            TextStyle(font_family="Arial", font_size=32),
            TextGeometry(QRectF(0, 0, 360, 90)),
            TextLayoutPreferences(kerning_mode="optical"),
        )
        engine = TextEngine()

        image = engine.render_cache(data, QSize(360, 90))

        self.assertIsInstance(image, QImage)
        self.assertFalse(image.isNull())
        self.assertGreater(
            sum(
                image.pixelColor(x, y).alpha() > 0
                for y in range(image.height())
                for x in range(image.width())
            ),
            0,
        )


if __name__ == "__main__":
    unittest.main()
