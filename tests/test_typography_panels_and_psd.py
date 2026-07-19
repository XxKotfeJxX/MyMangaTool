from __future__ import annotations

from types import SimpleNamespace
import unittest

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QTextBlockFormat, QTextOption
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QLabel, QToolButton

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.text import (
    TextAlignment,
    TextGeometry,
    TextLayoutPreferences,
    TextStyle,
)
from my_manga_tool.services.psd_metadata_codec import decode_text_layer
from my_manga_tool.services.text_engine import TextEngine
from my_manga_tool.views.canvas_view import CanvasView
from my_manga_tool.views.text_editor_item import TextEditorItem
from my_manga_tool.views.workspace_panel import WorkspacePanel, _ResponsiveFieldGrid


_APP = QApplication.instance() or QApplication([])


class TypographyPanelTests(unittest.TestCase):
    def setUp(self) -> None:
        style = TextStyle(
            font_size=24.0,
            tracking=2.75,
            vertical_scale=91.5,
            horizontal_scale=108.25,
            baseline_shift=-2.5,
            strikeout=True,
            capitalization="small_caps",
        )
        geometry = TextGeometry(
            QRectF(0, 0, 240, 110),
            alignment=TextAlignment.JUSTIFY,
            indent_left=8.5,
            indent_right=3.25,
            first_line_indent=11.75,
            space_before=4.5,
            space_after=6.25,
            paragraph_mode="justify_center",
        )
        layout = TextLayoutPreferences(
            language="psd:17",
            hyphenation=True,
            kerning_mode="numeric",
            kerning_value=42.5,
        )
        self.layer = TextEngine().create_text_layer(
            "Typography panel",
            QRectF(10, 10, 240, 110),
            style=style,
            geometry=geometry,
            layout=layout,
        )
        self.document = DocumentModel(
            None,
            320,
            180,
            "PSD",
            [self.layer],
            selected_layer_id=self.layer.id,
        )

    def test_panels_use_compact_icons_tooltips_and_two_modifier_rows(self) -> None:
        panel = WorkspacePanel()
        panel.set_document(self.document)
        panel.resize(320, 700)
        panel.show()
        _APP.processEvents()

        self.assertGreaterEqual(panel.minimumWidth(), 286)
        self.assertFalse(panel._character_tab.findChildren(QLabel))
        self.assertFalse(panel._paragraph_tab.findChildren(QLabel))

        modifiers = panel._character_modifier_buttons
        self.assertEqual(8, len(modifiers))
        modifier_layout = next(iter(modifiers.values())).parentWidget().layout()
        self.assertTrue(all(button.toolTip() for button in modifiers.values()))
        self.assertTrue(all(not button.icon().isNull() for button in modifiers.values()))
        self.assertTrue(all(modifier_layout.indexOf(button) >= 0 for button in modifiers.values()))
        self.assertEqual(4, sum(modifier_layout.itemAtPosition(0, column) is not None for column in range(4)))
        self.assertEqual(4, sum(modifier_layout.itemAtPosition(1, column) is not None for column in range(4)))

        icon_buttons = [
            button
            for button in panel._character_tab.findChildren(QToolButton)
            + panel._paragraph_tab.findChildren(QToolButton)
            if button.objectName() in {
                "TypographyFieldIcon",
                "CharacterModifierButton",
                "ParagraphAlignmentButton",
                "ParagraphOptionButton",
            }
        ]
        self.assertTrue(icon_buttons)
        self.assertTrue(all(button.toolTip() for button in icon_buttons))
        self.assertTrue(all(not button.icon().isNull() for button in icon_buttons))

        fields = panel._character_tab.findChildren(QComboBox)
        fields += panel._character_tab.findChildren(QDoubleSpinBox)
        fields += panel._paragraph_tab.findChildren(QDoubleSpinBox)
        self.assertTrue(fields)
        self.assertTrue(all(field.maximumWidth() <= 108 for field in fields))

        panel.close()

    def test_field_grid_reflows_between_two_and_one_columns(self) -> None:
        panel = WorkspacePanel()
        grid = panel._character_tab.findChild(_ResponsiveFieldGrid)
        self.assertIsNotNone(grid)
        assert grid is not None

        grid.resize(260, 300)
        _APP.processEvents()
        second = grid.layout().itemAtPosition(0, 1)
        self.assertIsNotNone(second)

        grid.resize(230, 300)
        _APP.processEvents()
        second = grid.layout().itemAtPosition(1, 0)
        self.assertIsNotNone(second)

    def test_fractional_values_sync_and_controls_emit_complete_settings(self) -> None:
        panel = WorkspacePanel()
        panel.set_document(self.document)

        self.assertAlmostEqual(2.75, panel._tracking_control.value())
        self.assertAlmostEqual(91.5, panel._vertical_scale_control.value())
        self.assertEqual("42.5", panel._kerning_control.currentText())
        self.assertEqual("psd:17", panel._language_control.currentData())
        self.assertAlmostEqual(11.75, panel._first_line_control.value())

        character_emissions: list[dict[str, object]] = []
        paragraph_emissions: list[dict[str, object]] = []
        panel.text_character_settings_changed.connect(character_emissions.append)
        panel.text_paragraph_settings_changed.connect(paragraph_emissions.append)

        panel._tracking_control.setValue(13.25)
        panel._space_after_control.setValue(9.75)

        self.assertAlmostEqual(13.25, float(character_emissions[-1]["tracking"]))
        self.assertEqual("numeric", character_emissions[-1]["kerning_mode"])
        self.assertAlmostEqual(42.5, float(character_emissions[-1]["kerning_value"]))
        self.assertAlmostEqual(9.75, float(paragraph_emissions[-1]["space_after"]))
        self.assertEqual("justify_center", paragraph_emissions[-1]["paragraph_mode"])

    def test_canvas_applies_character_and_paragraph_settings_to_selected_text(self) -> None:
        assert self.layer.text is not None
        view = CanvasView()
        view.set_document(self.document)
        view.set_text_state(
            self.layer.text.style,
            self.layer.text.geometry,
            self.layer.text.layout,
        )
        emissions: list[tuple[object, ...]] = []
        view.text_layer_style_requested.connect(lambda *args: emissions.append(args))

        view.set_text_character_settings(
            {
                "leading": 31.5,
                "kerning_mode": "numeric",
                "kerning_value": 55.0,
                "tracking": 7.25,
                "vertical_scale": 84.0,
                "horizontal_scale": 117.0,
                "baseline_shift": 4.5,
                "language": "uk",
                "bold": True,
                "italic": True,
                "underline": True,
                "strikeout": True,
                "capitalization": "all_caps",
                "script": "superscript",
            }
        )
        self.assertTrue(emissions)
        _, style, layout, _ = emissions[-1]
        self.assertAlmostEqual(117.0, style.horizontal_scale)
        self.assertAlmostEqual(84.0, style.vertical_scale)
        self.assertTrue(style.strikeout)
        self.assertEqual("all_caps", style.capitalization)
        self.assertEqual("superscript", style.script)
        self.assertEqual("numeric", layout.kerning_mode)
        self.assertAlmostEqual(55.0, layout.kerning_value)

        view.set_text_paragraph_settings(
            {
                "alignment": TextAlignment.JUSTIFY,
                "paragraph_mode": "justify_right",
                "indent_left": 12.5,
                "indent_right": 5.25,
                "first_line_indent": 8.75,
                "space_before": 4.0,
                "space_after": 10.5,
                "hyphenation": False,
            }
        )
        _, _, layout, geometry = emissions[-1]
        self.assertEqual("justify_right", geometry.paragraph_mode)
        self.assertAlmostEqual(12.5, geometry.indent_left)
        self.assertAlmostEqual(8.75, geometry.first_line_indent)
        self.assertAlmostEqual(10.5, geometry.space_after)
        self.assertFalse(layout.hyphenation)

    def test_text_engine_consumes_character_and_paragraph_values(self) -> None:
        assert self.layer.text is not None
        data = self.layer.text.copy()
        data.style.leading = 33.5
        data.style.horizontal_scale = 123.0
        data.style.strikeout = True
        data.style.capitalization = "small_caps"
        data.style.script = "superscript"
        data.layout.hyphenation = True
        engine = TextEngine()

        font = engine.font_for_text(data)
        self.assertEqual(123, font.stretch())
        self.assertTrue(font.strikeOut())
        self.assertEqual(QFont.Capitalization.SmallCaps, font.capitalization())
        self.assertAlmostEqual(data.style.font_size * 0.65, font.pointSizeF())

        document = engine._build_document(data, 240)
        block_format = document.begin().blockFormat()
        self.assertAlmostEqual(data.geometry.indent_left, block_format.leftMargin())
        self.assertAlmostEqual(data.geometry.indent_right, block_format.rightMargin())
        self.assertAlmostEqual(data.geometry.first_line_indent, block_format.textIndent())
        self.assertAlmostEqual(data.geometry.space_before, block_format.topMargin())
        self.assertAlmostEqual(data.geometry.space_after, block_format.bottomMargin())
        self.assertAlmostEqual(33.5, block_format.lineHeight())
        self.assertEqual(
            QTextBlockFormat.LineHeightTypes.FixedHeight.value,
            block_format.lineHeightType(),
        )
        self.assertEqual(
            QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere,
            document.defaultTextOption().wrapMode(),
        )

    def test_justified_last_line_modes_produce_distinct_layouts(self) -> None:
        assert self.layer.text is not None
        engine = TextEngine()
        positions: dict[str, tuple[int, int]] = {}
        for mode in ("justify_left", "justify_center", "justify_right"):
            data = self.layer.text.copy()
            data.content.replace("short line")
            data.geometry.alignment = TextAlignment.JUSTIFY
            data.geometry.paragraph_mode = mode
            data.geometry.indent_left = 0.0
            data.geometry.indent_right = 0.0
            data.geometry.first_line_indent = 0.0
            image = engine.render_cache(data, QSize(500, 70))
            opaque_x = [
                x
                for y in range(image.height())
                for x in range(image.width())
                if image.pixelColor(x, y).alpha() > 20
            ]
            self.assertTrue(opaque_x)
            positions[mode] = (min(opaque_x), max(opaque_x))

        self.assertLess(positions["justify_left"][0], positions["justify_center"][0])
        self.assertLess(positions["justify_center"][0], positions["justify_right"][0])

    def test_external_vector_path_without_layer_styles_still_paints_text(self) -> None:
        editor = TextEditorItem()
        editor.set_frame_rect(QRectF(0, 0, 100, 60))
        path = QPainterPath()
        path.addRect(QRectF(20, 15, 35, 22))
        fill = QColor("#ec3aa7")
        editor.set_vector_style_effects([], self.layer.text.style.anti_alias, fill, path)
        image = QImage(100, 60, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        editor._paint_vector_style_effects(painter)
        painter.end()

        matching = sum(
            1
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).red() > 180
            and image.pixelColor(x, y).blue() > 100
            and image.pixelColor(x, y).alpha() > 100
        )
        self.assertGreater(matching, 500)


class NativePsdTypographyDecodeTests(unittest.TestCase):
    def test_native_character_and_paragraph_fields_are_decoded(self) -> None:
        source_style = SimpleNamespace(
            font=SimpleNamespace(
                family="Fixture Sans",
                postscript_name="FixtureSans",
                style="Bold Italic",
            ),
            faux_bold=True,
            faux_italic=True,
            font_size=30.0,
            tracking=125,
            auto_leading=False,
            leading=39.0,
            underline=True,
            strikethrough=True,
            horizontal_scale=1.12,
            vertical_scale=0.88,
            baseline_shift=-2.5,
            font_caps=SimpleNamespace(name="SMALL_CAPS"),
            font_baseline=SimpleNamespace(name="SUBSCRIPT"),
            auto_kerning=False,
            kerning=45,
            language=17,
            fill_color=(0.75, 0.1, 0.2, 0.3),
        )
        paragraph_style = SimpleNamespace(
            justification=SimpleNamespace(name="JUSTIFY_LAST_RIGHT"),
            start_indent=12.5,
            end_indent=7.25,
            first_line_indent=4.75,
            space_before=3.5,
            space_after=8.25,
            auto_hyphenate=True,
        )
        item = SimpleNamespace(
            text="PSD\rTypography",
            typesetting=SimpleNamespace(
                runs=[SimpleNamespace(style=source_style)],
                paragraphs=[SimpleNamespace(style=paragraph_style)],
                writing_direction=SimpleNamespace(name="VERTICAL_RL"),
            ),
        )

        decoded = decode_text_layer(item, QImage(280, 140, QImage.Format.Format_ARGB32))

        self.assertIsNotNone(decoded)
        assert decoded is not None
        self.assertEqual("PSD\nTypography", decoded.content.text)
        self.assertAlmostEqual(112.0, decoded.style.horizontal_scale)
        self.assertAlmostEqual(88.0, decoded.style.vertical_scale)
        self.assertAlmostEqual(-2.5, decoded.style.baseline_shift)
        self.assertTrue(decoded.style.strikeout)
        self.assertEqual("small_caps", decoded.style.capitalization)
        self.assertEqual("subscript", decoded.style.script)
        self.assertEqual("justify_right", decoded.geometry.paragraph_mode)
        self.assertAlmostEqual(12.5, decoded.geometry.indent_left)
        self.assertAlmostEqual(8.25, decoded.geometry.space_after)
        self.assertEqual("numeric", decoded.layout.kerning_mode)
        self.assertAlmostEqual(45.0, decoded.layout.kerning_value)
        self.assertEqual("psd:17", decoded.layout.language)
        self.assertTrue(decoded.layout.hyphenation)


if __name__ == "__main__":
    unittest.main()
