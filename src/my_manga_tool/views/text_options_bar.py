from __future__ import annotations

import ast
import unicodedata

from PySide6.QtCore import QPoint, QPointF, QSize, Qt, Signal
from PySide6.QtCore import QStringListModel
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QWidget,
)

from ..models.text import (
    TextAlignment,
    TextAntiAliasMode,
    TextDirection,
    TextLayoutPreferences,
    TextStyle,
)
from ..utils.text_font import font_style_traits


TEXT_TOOL_IDS = {
    "text_horizontal",
    "text_vertical",
    "text_mask_horizontal",
    "text_mask_vertical",
}

LEGACY_DIRECTWRITE_UNSAFE_FONTS = frozenset(
    {
        "Fixedsys",
        "Modern",
        "MS Sans Serif",
        "MS Serif",
        "Roman",
        "Script",
        "Small Fonts",
        "System",
        "Terminal",
    }
)


class ScrubbyLabel(QLabel):
    scrubbed = Signal(float)

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("ScrubbyLabel")
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self._pressed = False
        self._last_pos = QPoint()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._last_pos = event.globalPosition().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._pressed:
            pos = event.globalPosition().toPoint()
            delta = pos.x() - self._last_pos.x()
            self._last_pos = pos
            if delta:
                self.scrubbed.emit(delta * 0.35)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._pressed = False
        super().mouseReleaseEvent(event)


class TextOptionsBar(QFrame):
    orientation_toggled = Signal()
    font_family_changed = Signal(str)
    font_style_changed = Signal(str, bool, bool)
    font_size_changed = Signal(float)
    anti_alias_changed = Signal(object)
    alignment_changed = Signal(object)
    color_requested = Signal()
    warp_requested = Signal()
    commit_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TextOptionsBar")
        self._color = QColor("#111111")
        self._font_size_value = 36.0
        self._font_families: list[str] = []
        self._font_sample_text = ""
        self._font_writing_system_cache: dict[str, set[QFontDatabase.WritingSystem]] = {}
        self._font_suggestion_model = QStringListModel(self)
        self._font_completer = QCompleter(self._font_suggestion_model, self)
        self._font_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._font_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._font_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)

        self._orientation_button = QToolButton(self)
        self._orientation_button.setObjectName("TextOptionButton")
        self._orientation_button.setText("T↕")
        self._orientation_button.setCheckable(True)
        self._orientation_button.setToolTip("Перемкнути орієнтацію тексту")
        self._orientation_button.clicked.connect(lambda _checked=False: self.orientation_toggled.emit())

        self._font_family = QComboBox(self)
        self._font_family.setObjectName("TextFontFamily")
        self._font_family.setEditable(True)
        self._font_family.setMinimumWidth(168)
        self._font_family.setCompleter(self._font_completer)
        if self._font_family.lineEdit() is not None:
            self._font_family.lineEdit().setPlaceholderText("Пошук шрифту")
        self._populate_fonts()
        self._font_family.currentTextChanged.connect(self._on_font_family_changed)

        self._font_style = QComboBox(self)
        self._font_style.setObjectName("TextFontStyle")
        self._font_style.setMinimumWidth(94)
        self._refresh_font_styles(self._font_family.currentText())
        self._font_style.currentTextChanged.connect(self._on_font_style_changed)

        self._size_label = ScrubbyLabel("T", self)
        self._size_label.setToolTip("Потягни вліво/вправо, щоб змінити розмір")
        self._size_label.scrubbed.connect(self._scrub_font_size)

        self._font_size = QComboBox(self)
        self._font_size.setObjectName("TextFontSize")
        self._font_size.setEditable(True)
        self._font_size.setFixedWidth(88)
        self._font_size.addItems(["6", "8", "10", "12", "14", "18", "24", "36", "48", "72"])
        self._sync_font_size_text()
        self._font_size.activated.connect(lambda _index=0: self._apply_font_size_text())
        if self._font_size.lineEdit() is not None:
            self._font_size.lineEdit().editingFinished.connect(self._apply_font_size_text)

        self._anti_alias = QComboBox(self)
        self._anti_alias.setObjectName("TextAntiAlias")
        for label, mode in (
            ("None", TextAntiAliasMode.SHARP),
            ("Sharp", TextAntiAliasMode.SHARP),
            ("Crisp", TextAntiAliasMode.CRISP),
            ("Strong", TextAntiAliasMode.STRONG),
            ("Smooth", TextAntiAliasMode.SMOOTH),
        ):
            self._anti_alias.addItem(label, mode)
        self._anti_alias.setCurrentIndex(4)
        self._anti_alias.currentIndexChanged.connect(self._on_anti_alias_changed)

        self._alignment_group = QButtonGroup(self)
        self._alignment_group.setExclusive(True)
        self._align_buttons: dict[TextAlignment, QToolButton] = {}
        for tooltip, alignment in (
            ("По лівому краю", TextAlignment.LEFT),
            ("По центру", TextAlignment.CENTER),
            ("По правому краю", TextAlignment.RIGHT),
        ):
            button = QToolButton(self)
            button.setObjectName("TextAlignButton")
            button.setIcon(self._alignment_icon(alignment))
            button.setIconSize(QSize(22, 22))
            button.setToolTip(tooltip)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, value=alignment: self.alignment_changed.emit(value))
            self._alignment_group.addButton(button)
            self._align_buttons[alignment] = button
        self._align_buttons[TextAlignment.LEFT].setChecked(True)

        self._color_button = QPushButton(self)
        self._color_button.setObjectName("TextColorButton")
        self._color_button.setFixedWidth(36)
        self._color_button.clicked.connect(lambda _checked=False: self.color_requested.emit())
        self._sync_color_button()

        self._warp_button = QToolButton(self)
        self._warp_button.setObjectName("TextOptionButton")
        self._warp_button.setText("T⌒")
        self._warp_button.setToolTip("Деформація тексту")
        self._warp_button.clicked.connect(lambda _checked=False: self.warp_requested.emit())

        self._cancel_button = QToolButton(self)
        self._cancel_button.setObjectName("TextCancelButton")
        self._cancel_button.setText("✕")
        self._cancel_button.setToolTip("Скасувати редагування тексту")
        self._cancel_button.clicked.connect(lambda _checked=False: self.cancel_requested.emit())

        self._commit_button = QToolButton(self)
        self._commit_button.setObjectName("TextCommitButton")
        self._commit_button.setText("✓")
        self._commit_button.setToolTip("Підтвердити текст")
        self._commit_button.clicked.connect(lambda _checked=False: self.commit_requested.emit())

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)
        layout.addWidget(self._orientation_button)
        layout.addWidget(self._font_family)
        layout.addWidget(self._font_style)
        layout.addWidget(self._size_label)
        layout.addWidget(self._font_size)
        layout.addWidget(self._anti_alias)
        for alignment in (TextAlignment.LEFT, TextAlignment.CENTER, TextAlignment.RIGHT):
            layout.addWidget(self._align_buttons[alignment])
        layout.addWidget(self._color_button)
        layout.addWidget(self._warp_button)
        layout.addStretch(1)
        layout.addWidget(self._cancel_button)
        layout.addWidget(self._commit_button)

        self.setVisible(False)

    def set_active_tool(self, tool_id: str) -> None:
        active = tool_id in TEXT_TOOL_IDS
        self.setVisible(active)
        self._orientation_button.setChecked(tool_id in {"text_vertical", "text_mask_vertical"})

    def text_style(self) -> TextStyle:
        font_style = self._font_style.currentText().strip()
        bold, italic = font_style_traits(
            self._font_family.currentText(),
            font_style,
            self._font_size_value,
        )
        return TextStyle(
            font_family=self._font_family.currentText() or "Segoe UI",
            font_style=font_style or None,
            font_size=self._font_size_value,
            color=QColor(self._color),
            bold=bold,
            italic=italic,
            anti_alias=self._anti_alias.currentData(),
        )

    def layout_preferences(self, direction: TextDirection = TextDirection.AUTO) -> TextLayoutPreferences:
        del direction
        return TextLayoutPreferences()

    def alignment(self) -> TextAlignment:
        for alignment, button in self._align_buttons.items():
            if button.isChecked():
                return alignment
        return TextAlignment.LEFT

    def set_color(self, color: QColor) -> None:
        if not color.isValid():
            return
        self._color = QColor(color)
        self._sync_color_button()

    def color(self) -> QColor:
        return QColor(self._color)

    def set_text_state(
        self,
        style: TextStyle,
        alignment: TextAlignment,
        direction: TextDirection = TextDirection.AUTO,
    ) -> None:
        self._font_family.blockSignals(True)
        self._font_size.blockSignals(True)
        self._anti_alias.blockSignals(True)
        self._font_family.setCurrentText(style.font_family)
        self._font_size_value = max(1.0, min(500.0, style.font_size))
        self._sync_font_size_text()
        self._color = QColor(style.color)
        for index in range(self._anti_alias.count()):
            if self._anti_alias.itemData(index) == style.anti_alias:
                self._anti_alias.setCurrentIndex(index)
                break
        if alignment in self._align_buttons:
            self._align_buttons[alignment].setChecked(True)
        self._orientation_button.setChecked(direction == TextDirection.TOP_TO_BOTTOM)
        self._font_family.blockSignals(False)
        self._font_size.blockSignals(False)
        self._anti_alias.blockSignals(False)
        self._refresh_font_styles(style.font_family, self._font_style_for_text_style(style))
        self._sync_color_button()
        self.set_font_sample_text("")

    def set_font_sample_text(self, text: str) -> None:
        if self._font_sample_text == text:
            return
        self._font_sample_text = text
        self._refresh_font_suggestions()

    def _populate_fonts(self) -> None:
        families = sorted(
            (
                family
                for family in QFontDatabase.families()
                if self._is_usable_font_family(family)
            ),
            key=str.casefold,
        )
        if not families:
            families = ["Segoe UI", "Arial", "Times New Roman", "Courier New"]
        self._font_families = families
        self._font_family.addItems(self._font_families)
        self._refresh_font_suggestions()
        if "Segoe UI" in self._font_families:
            self._font_family.setCurrentText("Segoe UI")
        for index in range(self._font_family.count()):
            family = self._font_family.itemText(index)
            if self._is_font_preview_safe(family):
                self._font_family.setItemData(index, QFont(family), Qt.ItemDataRole.FontRole)

    def _refresh_font_styles(self, family: str, preferred: str | None = None) -> None:
        current = preferred or self._font_style.currentText()
        self._font_style.blockSignals(True)
        self._font_style.clear()
        styles = QFontDatabase.styles(family) if family else []
        self._font_style.addItems(styles or ["Regular"])
        self._font_style.setEnabled(len(styles) > 1)
        if current:
            self._font_style.setCurrentText(current)
        self._font_style.blockSignals(False)

    def _on_font_family_changed(self, family: str) -> None:
        self._refresh_font_styles(family)
        self.font_family_changed.emit(family)
        self._on_font_style_changed(self._font_style.currentText())

    def _on_font_style_changed(self, style_name: str) -> None:
        bold, italic = font_style_traits(
            self._font_family.currentText(),
            style_name,
            self._font_size_value,
        )
        self.font_style_changed.emit(style_name, bold, italic)

    def _font_style_for_text_style(self, style: TextStyle) -> str | None:
        if style.font_style:
            return style.font_style

        candidates = QFontDatabase.styles(style.font_family)
        canonical_names: tuple[str, ...]
        if style.bold and style.italic:
            canonical_names = ("Bold Italic", "Bold Oblique")
        elif style.italic:
            canonical_names = ("Italic", "Oblique")
        elif style.bold:
            canonical_names = ("Bold",)
        else:
            canonical_names = ("Regular", "Normal", "Book", "Roman")

        by_name = {candidate.casefold(): candidate for candidate in candidates}
        for canonical in canonical_names:
            match = by_name.get(canonical.casefold())
            if match is not None:
                return match

        for candidate in candidates:
            bold, italic = font_style_traits(style.font_family, candidate, style.font_size)
            if bold == style.bold and italic == style.italic:
                return candidate
        return None

    def _scrub_font_size(self, delta: float) -> None:
        self._set_font_size_value(self._font_size_value + delta)

    def _apply_font_size_text(self) -> None:
        value = self._parse_font_size_expression(self._font_size.currentText())
        if value is None:
            self._sync_font_size_text()
            return
        self._set_font_size_value(value)

    def _set_font_size_value(self, value: float, emit: bool = True) -> None:
        value = max(1.0, min(500.0, value))
        if abs(self._font_size_value - value) < 0.01:
            self._sync_font_size_text()
            return
        self._font_size_value = value
        self._sync_font_size_text()
        if emit:
            self.font_size_changed.emit(value)

    def _sync_font_size_text(self) -> None:
        if not hasattr(self, "_font_size"):
            return
        self._font_size.blockSignals(True)
        self._font_size.setCurrentText(self._format_font_size(self._font_size_value))
        self._font_size.blockSignals(False)

    def _format_font_size(self, value: float) -> str:
        return f"{value:.1f}".replace(".", ",") + " pt"

    def _parse_font_size_expression(self, text: str) -> float | None:
        expression = text.lower().replace("pt", "").replace(",", ".").strip()
        if not expression:
            return None
        try:
            node = ast.parse(expression, mode="eval")
            value = self._eval_math_node(node.body)
        except (SyntaxError, ValueError, TypeError, ZeroDivisionError):
            return None
        return value

    def _eval_math_node(self, node: ast.AST) -> float:
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            return float(node.value)
        if isinstance(node, ast.UnaryOp):
            value = self._eval_math_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return value
            if isinstance(node.op, ast.USub):
                return -value
        if isinstance(node, ast.BinOp):
            left = self._eval_math_node(node.left)
            right = self._eval_math_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
        raise ValueError("Unsupported font size expression.")

    def _on_anti_alias_changed(self) -> None:
        self.anti_alias_changed.emit(self._anti_alias.currentData())

    def _sync_color_button(self) -> None:
        self._color_button.setStyleSheet(
            f"QPushButton#TextColorButton {{ background: {self._color.name()}; }}"
        )

    def _alignment_icon(self, alignment: TextAlignment) -> QIcon:
        pixmap = QPixmap(24, 24)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#dce3ea"), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)

        widths = (16.0, 12.0, 16.0)
        y_values = (7.0, 12.0, 17.0)
        for width, y in zip(widths, y_values, strict=True):
            if alignment == TextAlignment.CENTER:
                left = (24.0 - width) / 2
            elif alignment == TextAlignment.RIGHT:
                left = 20.0 - width
            else:
                left = 4.0
            painter.drawLine(QPointF(left, y), QPointF(left + width, y))
        painter.end()
        return QIcon(pixmap)

    def _refresh_font_suggestions(self) -> None:
        requirements = self._writing_system_requirements(self._font_sample_text)
        if requirements:
            matching = [
                family
                for family in self._font_families
                if self._font_satisfies_requirements(family, requirements)
            ]
        else:
            matching = list(self._font_families)

        if not matching:
            matching = list(self._font_families)

        self._font_suggestion_model.setStringList(matching)
        self._font_family.setToolTip(
            f"Підказки шрифтів: {len(matching)} з {len(self._font_families)} "
            "підходять для поточного тексту."
        )

    def _is_usable_font_family(self, family: str) -> bool:
        if family in LEGACY_DIRECTWRITE_UNSAFE_FONTS:
            return False
        if family.startswith("@"):
            return False
        return True

    def _is_font_preview_safe(self, family: str) -> bool:
        if family in LEGACY_DIRECTWRITE_UNSAFE_FONTS:
            return False
        try:
            return QFontDatabase.isSmoothlyScalable(family) or QFontDatabase.isScalable(family)
        except RuntimeError:
            return False

    def _font_satisfies_requirements(
        self,
        family: str,
        requirements: tuple[frozenset[QFontDatabase.WritingSystem], ...],
    ) -> bool:
        systems = self._font_writing_system_cache.get(family)
        if systems is None:
            systems = set(QFontDatabase.writingSystems(family))
            self._font_writing_system_cache[family] = systems

        if not systems:
            return True

        return all(bool(systems.intersection(requirement)) for requirement in requirements)

    def _writing_system_requirements(
        self,
        text: str,
    ) -> tuple[frozenset[QFontDatabase.WritingSystem], ...]:
        requirements: list[frozenset[QFontDatabase.WritingSystem]] = []
        seen: set[frozenset[QFontDatabase.WritingSystem]] = set()

        for char in text:
            if not char.strip() or not unicodedata.category(char).startswith("L"):
                continue
            options = self._writing_system_options(char)
            if options and options not in seen:
                requirements.append(options)
                seen.add(options)

        return tuple(requirements)

    def _writing_system_options(self, char: str) -> frozenset[QFontDatabase.WritingSystem]:
        name = unicodedata.name(char, "")
        system = QFontDatabase.WritingSystem
        mapping: tuple[tuple[str, frozenset[QFontDatabase.WritingSystem]], ...] = (
            ("CYRILLIC", frozenset({system.Cyrillic})),
            ("LATIN", frozenset({system.Latin, system.Vietnamese})),
            ("GREEK", frozenset({system.Greek})),
            ("ARABIC", frozenset({system.Arabic})),
            ("HEBREW", frozenset({system.Hebrew})),
            ("ARMENIAN", frozenset({system.Armenian})),
            ("GEORGIAN", frozenset({system.Georgian})),
            ("DEVANAGARI", frozenset({system.Devanagari})),
            ("BENGALI", frozenset({system.Bengali})),
            ("GURMUKHI", frozenset({system.Gurmukhi})),
            ("GUJARATI", frozenset({system.Gujarati})),
            ("ORIYA", frozenset({system.Oriya})),
            ("TAMIL", frozenset({system.Tamil})),
            ("TELUGU", frozenset({system.Telugu})),
            ("KANNADA", frozenset({system.Kannada})),
            ("MALAYALAM", frozenset({system.Malayalam})),
            ("SINHALA", frozenset({system.Sinhala})),
            ("THAI", frozenset({system.Thai})),
            ("LAO", frozenset({system.Lao})),
            ("TIBETAN", frozenset({system.Tibetan})),
            ("MYANMAR", frozenset({system.Myanmar})),
            ("KHMER", frozenset({system.Khmer})),
            ("HIRAGANA", frozenset({system.Japanese})),
            ("KATAKANA", frozenset({system.Japanese})),
            ("HANGUL", frozenset({system.Korean})),
            (
                "CJK",
                frozenset({system.Japanese, system.SimplifiedChinese, system.TraditionalChinese}),
            ),
            ("BOPOMOFO", frozenset({system.TraditionalChinese})),
        )
        for marker, options in mapping:
            if marker in name:
                return options
        return frozenset()
