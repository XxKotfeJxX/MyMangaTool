from __future__ import annotations

from pathlib import Path
import unittest
from unittest.mock import patch

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import QApplication, QComboBox

from my_manga_tool.models.document import DocumentModel
from my_manga_tool.models.text import (
    TextAlignment,
    TextContent,
    TextGeometry,
    TextLayerData,
    TextLayoutPreferences,
    TextStyle,
)
from my_manga_tool.services.psd_private_metadata import text_model_digest
from my_manga_tool.services.text_engine import TextEngine
from my_manga_tool.views.canvas_view import CanvasView
from my_manga_tool.views.text_options_bar import TextOptionsBar


_APP = QApplication.instance() or QApplication([])


def _character_format(view: CanvasView):
    editor = view._text_editor_item
    if editor is None:
        raise AssertionError("Expected an active text editor")
    cursor = QTextCursor(editor.document())
    cursor.setPosition(0)
    cursor.movePosition(
        QTextCursor.MoveOperation.NextCharacter,
        QTextCursor.MoveMode.KeepAnchor,
    )
    return cursor.charFormat()


class TextLiveStyleUpdateTests(unittest.TestCase):
    def test_font_style_combo_emits_named_variation_and_traits(self) -> None:
        bar = TextOptionsBar()
        style_combo = bar.findChild(QComboBox, "TextFontStyle")
        self.assertIsNotNone(style_combo)
        assert style_combo is not None
        style_combo.clear()
        style_combo.addItems(["Regular", "Synthetic Bold Italic"])
        emissions: list[tuple[str, bool, bool]] = []
        bar.font_style_changed.connect(
            lambda name, bold, italic: emissions.append((name, bold, italic))
        )

        style_combo.setCurrentText("Synthetic Bold Italic")

        self.assertEqual(
            [("Synthetic Bold Italic", True, True)],
            emissions,
        )

    def test_selected_font_variation_is_part_of_the_toolbar_text_style(self) -> None:
        bar = TextOptionsBar()
        style_combo = bar.findChild(QComboBox, "TextFontStyle")
        self.assertIsNotNone(style_combo)
        assert style_combo is not None

        # Avoid depending on the fonts installed on the test machine.  These
        # are the same variation names returned by QFontDatabase in the UI.
        style_combo.clear()
        style_combo.addItems(["Regular", "Italic", "Bold Italic"])

        style_combo.setCurrentText("Italic")
        italic = bar.text_style()
        self.assertTrue(italic.italic)
        self.assertFalse(italic.bold)

        style_combo.setCurrentText("Bold Italic")
        bold_italic = bar.text_style()
        self.assertTrue(bold_italic.italic)
        self.assertTrue(bold_italic.bold)

    def test_set_text_state_restores_the_exact_named_font_variation(self) -> None:
        with patch(
            "my_manga_tool.views.text_options_bar.QFontDatabase.styles",
            return_value=["Regular", "Italic", "Bold Italic"],
        ):
            bar = TextOptionsBar()
            style = TextStyle(
                font_family="Regression Test Family",
                font_style="Bold Italic",
                bold=True,
                italic=True,
            )

            bar.set_text_state(style, TextAlignment.LEFT)

            style_combo = bar.findChild(QComboBox, "TextFontStyle")
            self.assertIsNotNone(style_combo)
            assert style_combo is not None
            self.assertEqual("Bold Italic", style_combo.currentText())
            self.assertEqual("Bold Italic", bar.text_style().font_style)

    def test_changing_font_family_clears_imported_font_path_override(self) -> None:
        view = CanvasView()
        style = TextStyle(
            font_family="Imported Family",
            font_path=Path("C:/PSD-fonts/imported-face.otf"),
            font_style="Italic",
            italic=True,
        )
        geometry = TextGeometry(QRectF(0, 0, 160, 70))
        layout = TextLayoutPreferences()
        view.set_text_state(style, geometry, layout)

        view.set_text_font_family("User Selected Family")

        self.assertEqual("User Selected Family", view._text_style.font_family)
        self.assertIsNone(view._text_style.font_path)

    def test_named_font_style_survives_copy_and_changes_cache_identity(self) -> None:
        original = TextStyle(font_family="Arial", font_style="Italic", italic=True)
        copied = original.copy()
        self.assertEqual("Italic", copied.font_style)

        regular_text = TextLayerData(
            TextContent("Cache"),
            TextStyle(font_family="Arial", font_style="Regular"),
            TextGeometry(QRectF(0, 0, 120, 50)),
        )
        italic_text = TextLayerData(
            TextContent("Cache"),
            TextStyle(font_family="Arial", font_style="Italic", italic=True),
            TextGeometry(QRectF(0, 0, 120, 50)),
        )
        engine = TextEngine()

        self.assertNotEqual(
            engine._cache_key(regular_text, regular_text.geometry.box.size().toSize()),
            engine._cache_key(italic_text, italic_text.geometry.box.size().toSize()),
        )
        self.assertNotEqual(text_model_digest(regular_text), text_model_digest(italic_text))

    def test_active_editor_reformats_existing_text_when_style_changes(self) -> None:
        initial_style = TextStyle(
            font_family="Arial",
            font_size=24,
            color=QColor("#24364a"),
        )
        layer = TextEngine().create_text_layer(
            "Styled text",
            QRectF(20, 20, 260, 100),
            initial_style,
        )
        document = DocumentModel(
            path=None,
            canvas_width=320,
            canvas_height=160,
            format_name="PNG",
            layers=[layer],
            selected_layer_id=layer.id,
        )
        view = CanvasView()
        view.set_document(document)
        view.set_active_tool("text_horizontal")
        view.set_selected_layer(layer.id)

        updated_style = initial_style.copy()
        updated_style.font_size = 31
        updated_style.color = QColor("#d14b73")
        updated_style.bold = True
        updated_style.italic = True
        updated_style.underline = True
        view.set_text_state(updated_style, layer.text.geometry, layer.text.layout)

        char_format = _character_format(view)
        self.assertEqual(updated_style.color.rgba(), char_format.foreground().color().rgba())
        self.assertTrue(char_format.fontItalic())
        self.assertTrue(char_format.fontUnderline())
        self.assertGreaterEqual(char_format.fontWeight(), 700)
        self.assertAlmostEqual(updated_style.font_size, char_format.fontPointSize())


if __name__ == "__main__":
    unittest.main()
