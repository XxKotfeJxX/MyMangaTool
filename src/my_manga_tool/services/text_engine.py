from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QTransform,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextLayout,
    QTextOption,
)

from ..models.layer import LayerModel, LayerTransform
from ..models.text import (
    TextAlignment,
    TextAntiAliasMode,
    TextContent,
    TextDirection,
    TextGeometry,
    TextLayerData,
    TextLayoutPreferences,
    OpenTypeFeatures,
    TextStyle,
)
from ..utils.text_font import text_style_font
from .optical_kerning import OpticalGlyph, OpticalKerningEngine


class TextEngine:
    _loaded_font_families: dict[str, str] = {}

    def __init__(self) -> None:
        self._path_cache: dict[tuple[object, ...], QPainterPath] = {}
        self._optical_kerning = OpticalKerningEngine()

    def create_text_layer(
        self,
        text: str,
        box: QRectF,
        style: TextStyle | None = None,
        layout: TextLayoutPreferences | None = None,
        geometry: TextGeometry | None = None,
        name: str = "Текст",
    ) -> LayerModel:
        style = style.copy() if style is not None else TextStyle()
        layout = layout.copy() if layout is not None else TextLayoutPreferences()
        if geometry is None:
            geometry = TextGeometry(QRectF(0, 0, max(1.0, box.width()), max(1.0, box.height())))
        else:
            geometry = geometry.copy()
            geometry.box = QRectF(0, 0, max(1.0, box.width()), max(1.0, box.height()))
        data = TextLayerData(
            content=TextContent(text),
            style=style,
            geometry=geometry,
            layout=layout,
        )
        image = self.render_cache(data, geometry.box.size().toSize())
        data.cache.update(image, self._cache_key(data, image.size()))
        return LayerModel(
            name=name,
            image=image,
            transform=LayerTransform(
                center_x=box.left() + image.width() / 2,
                center_y=box.top() + image.height() / 2,
                width=float(image.width()),
                height=float(image.height()),
            ),
            kind="text",
            text=data,
        )

    def ensure_layer_cache(self, layer: LayerModel) -> QImage:
        if layer.text is None:
            return layer.image

        target_size = QSize(
            max(1, round(abs(layer.transform.width))),
            max(1, round(abs(layer.transform.height))),
        )
        key = self._cache_key(layer.text, target_size)
        if layer.text.cache.is_valid(key):
            layer.image = layer.text.cache.image.copy()
            return layer.image

        image = self.render_cache(layer.text, target_size)
        layer.text.cache.update(image, key)
        layer.image = image.copy()
        return layer.image

    def render_cache(self, text_data: TextLayerData, target_size: QSize) -> QImage:
        width = max(1, target_size.width())
        height = max(1, target_size.height())
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)

        document = self._build_document(text_data, width)
        painter = QPainter(image)
        self._configure_painter(painter, text_data.style.anti_alias)
        if (
            text_data.layout.kerning_mode == "optical"
            or text_data.geometry.paragraph_mode
            in {"justify_center", "justify_right", "justify_all"}
        ):
            painter.fillPath(self.render_path(text_data, QSize(width, height)), text_data.style.color)
        else:
            painter.translate(0.0, -self._effective_baseline_shift(text_data.style))
            painter.scale(1.0, max(0.01, text_data.style.vertical_scale / 100.0))
            document.drawContents(painter, QRectF(0, 0, width, height))
        painter.end()
        return image

    def render_path(self, text_data: TextLayerData, target_size: QSize) -> QPainterPath:
        size = QSize(max(1, target_size.width()), max(1, target_size.height()))
        key = ("path",) + self._cache_key(text_data, size)
        cached = self._path_cache.get(key)
        if cached is not None:
            return QPainterPath(cached)

        width = size.width()
        frame_rect = QRectF(0, 0, width, size.height())
        document = self._build_document(text_data, width)
        path = QPainterPath()
        font = self._font(text_data)
        metrics = QFontMetricsF(font)
        optical_face_key = (
            font.family(),
            font.styleName(),
            int(font.weight()),
            bool(font.italic()),
            int(font.stretch()),
            int(font.capitalization().value),
        )
        optical_em_size = max(1.0, metrics.ascent() + metrics.descent())
        layout = document.documentLayout()
        block = document.begin()
        glyph_flags = (
            QTextLayout.GlyphRunRetrievalFlag.RetrieveGlyphIndexes
            | QTextLayout.GlyphRunRetrievalFlag.RetrieveGlyphPositions
            | QTextLayout.GlyphRunRetrievalFlag.RetrieveStringIndexes
        )

        while block.isValid():
            block_rect = layout.blockBoundingRect(block)
            block_text = block.text()
            text_layout = block.layout()
            for index in range(text_layout.lineCount()):
                line = text_layout.lineAt(index)
                line_rect = line.naturalTextRect().translated(block_rect.topLeft())
                if not line_rect.intersects(frame_rect):
                    continue
                line_start = line.textStart()
                line_length = line.textLength()
                text = block_text[line_start : line_start + line_length]
                if not text.strip():
                    continue
                last_line = index == text_layout.lineCount() - 1
                alignment_delta = self._last_line_alignment_delta(
                    text_data.geometry.paragraph_mode,
                    line,
                    last_line,
                )
                spaces = [
                    line_start + offset
                    for offset, character in enumerate(text)
                    if character.isspace()
                ]
                justify_extra = (
                    max(0.0, line.width() - line.naturalTextWidth())
                    if last_line
                    and text_data.geometry.paragraph_mode == "justify_all"
                    and spaces
                    else 0.0
                )
                glyph_runs = line.glyphRuns(line_start, line_length, glyph_flags)
                glyph_entries: list[OpticalGlyph] = []
                for glyph_run in glyph_runs:
                    raw_font = glyph_run.rawFont()
                    indexes = glyph_run.glyphIndexes()
                    positions = glyph_run.positions()
                    string_indexes = glyph_run.stringIndexes()
                    for glyph_offset, (glyph_index, position) in enumerate(
                        zip(indexes, positions, strict=False)
                    ):
                        string_index = (
                            string_indexes[glyph_offset]
                            if glyph_offset < len(string_indexes)
                            else line_start + min(glyph_offset, max(0, line_length - 1))
                        )
                        glyph_path = raw_font.pathForGlyph(glyph_index)
                        if glyph_path.isEmpty():
                            continue
                        character = (
                            block_text[string_index]
                            if 0 <= string_index < len(block_text)
                            else ""
                        )
                        glyph_entries.append(
                            OpticalGlyph(
                                path=glyph_path,
                                position=QPointF(position),
                                string_index=int(string_index),
                                glyph_index=int(glyph_index),
                                character=character,
                                face_key=optical_face_key,
                                em_size=optical_em_size,
                                tracking=text_data.style.tracking,
                            )
                        )

                optical_offsets = self._optical_glyph_offsets(
                    glyph_entries,
                    block_text,
                    text_data,
                    last_line,
                )
                for entry_index, entry in enumerate(glyph_entries):
                    extra = 0.0
                    if justify_extra:
                        preceding = sum(
                            space < entry.string_index for space in spaces
                        )
                        if text_data.geometry.direction == TextDirection.RIGHT_TO_LEFT:
                            preceding = len(spaces) - preceding
                        extra = justify_extra * preceding / len(spaces)
                    transform = QTransform.fromTranslate(
                        block_rect.left()
                        + entry.position.x()
                        + alignment_delta
                        + extra
                        + optical_offsets.get(entry_index, 0.0),
                        block_rect.top() + entry.position.y(),
                    )
                    path.addPath(transform.map(entry.path))

                first_optical_offset = 0.0
                last_optical_offset = 0.0
                if optical_offsets:
                    visual_order = sorted(
                        optical_offsets,
                        key=lambda entry_index: glyph_entries[
                            entry_index
                        ].position.x(),
                    )
                    first_optical_offset = optical_offsets[visual_order[0]]
                    last_optical_offset = optical_offsets[visual_order[-1]]
                decoration_left = (
                    line_rect.left() + alignment_delta + first_optical_offset
                )
                decoration_width = (
                    line.width()
                    if justify_extra
                    else line_rect.width()
                )
                decoration_width = max(
                    0.0,
                    decoration_width
                    + last_optical_offset
                    - first_optical_offset,
                )
                baseline_y = block_rect.top() + line.position().y() + line.ascent()
                thickness = max(0.75, metrics.lineWidth())
                if text_data.style.underline:
                    path.addRect(
                        decoration_left,
                        baseline_y + metrics.underlinePos(),
                        decoration_width,
                        thickness,
                    )
                if text_data.style.strikeout:
                    path.addRect(
                        decoration_left,
                        baseline_y - metrics.strikeOutPos(),
                        decoration_width,
                        thickness,
                    )
            block = block.next()

        path.setFillRule(Qt.FillRule.WindingFill)
        transform = QTransform()
        transform.translate(0.0, -self._effective_baseline_shift(text_data.style))
        transform.scale(1.0, max(0.01, text_data.style.vertical_scale / 100.0))
        path = transform.map(path)
        self._path_cache[key] = QPainterPath(path)
        if len(self._path_cache) > 32:
            self._path_cache.pop(next(iter(self._path_cache)))
        return path

    def _optical_glyph_offsets(
        self,
        glyph_entries: list[OpticalGlyph],
        block_text: str,
        text_data: TextLayerData,
        last_line: bool,
    ) -> dict[int, float]:
        if text_data.layout.kerning_mode != "optical" or len(glyph_entries) < 2:
            return {}

        offsets = self._optical_kerning.offsets(glyph_entries, block_text)
        if not offsets:
            return {}
        visual_order = sorted(
            offsets,
            key=lambda index: glyph_entries[index].position.x(),
        )
        cumulative = offsets[visual_order[-1]] - offsets[visual_order[0]]
        anchor = 0.0
        if text_data.geometry.alignment == TextAlignment.CENTER:
            anchor = -cumulative / 2.0
        elif text_data.geometry.alignment == TextAlignment.RIGHT:
            anchor = -cumulative
        elif last_line and text_data.geometry.alignment == TextAlignment.JUSTIFY:
            if text_data.geometry.paragraph_mode == "justify_center":
                anchor = -cumulative / 2.0
            elif text_data.geometry.paragraph_mode == "justify_right":
                anchor = -cumulative
        if anchor:
            offsets = {index: value + anchor for index, value in offsets.items()}
        return offsets

    def _last_line_alignment_delta(
        self,
        paragraph_mode: str,
        line,
        last_line: bool,
    ) -> float:
        if not last_line:
            return 0.0
        remaining = max(0.0, line.width() - line.naturalTextWidth())
        if paragraph_mode == "justify_center":
            return remaining / 2.0
        if paragraph_mode == "justify_right":
            return remaining
        return 0.0

    def font_for_text(self, text_data: TextLayerData) -> QFont:
        """Return the exact font used by both raster and vector text rendering."""

        return self._font(text_data)

    def _build_document(self, text_data: TextLayerData, width: int) -> QTextDocument:
        document = QTextDocument()
        document.setUndoRedoEnabled(False)
        document.setUseDesignMetrics(text_data.style.anti_alias == TextAntiAliasMode.SMOOTH)
        document.setDefaultFont(self._font(text_data))
        document.setDefaultTextOption(self._text_option(text_data))
        document.setDocumentMargin(max(0.0, text_data.geometry.padding))
        document.setTextWidth(max(1.0, width - text_data.geometry.padding * 2))
        document.setPlainText(self._display_text(text_data))

        cursor = QTextCursor(document)
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextCharFormat()
        fmt.setForeground(text_data.style.color)
        cursor.mergeCharFormat(fmt)

        block_format = QTextBlockFormat()
        block_format.setLeftMargin(text_data.geometry.indent_left)
        block_format.setRightMargin(text_data.geometry.indent_right)
        block_format.setTextIndent(text_data.geometry.first_line_indent)
        block_format.setTopMargin(text_data.geometry.space_before)
        block_format.setBottomMargin(text_data.geometry.space_after)
        if text_data.style.leading is not None:
            block_format.setLineHeight(
                max(1.0, text_data.style.leading),
                QTextBlockFormat.LineHeightTypes.FixedHeight.value,
            )
        cursor.mergeBlockFormat(block_format)
        return document

    def _font(self, text_data: TextLayerData) -> QFont:
        style = text_data.style
        font = text_style_font(style, self._font_family(style))
        font.setKerning(
            text_data.layout.features.kerning
            and text_data.layout.kerning_mode not in {"none", "optical"}
        )
        if text_data.layout.kerning_mode == "numeric":
            spacing = style.tracking + text_data.layout.kerning_value / 1000.0 * style.font_size
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)

        self._apply_open_type_features(font, text_data.layout.features)
        if style.anti_alias == TextAntiAliasMode.SHARP:
            font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
            font.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
        elif style.anti_alias == TextAntiAliasMode.CRISP:
            font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        elif style.anti_alias == TextAntiAliasMode.STRONG:
            font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
            if int(font.weight()) < int(QFont.Weight.DemiBold):
                font.setWeight(QFont.Weight.DemiBold)
        elif style.anti_alias == TextAntiAliasMode.SMOOTH:
            font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        else:
            font.setHintingPreference(QFont.HintingPreference.PreferDefaultHinting)
        return font

    def _font_family(self, style: TextStyle) -> str:
        if style.font_path is None:
            return style.font_family

        key = str(style.font_path)
        cached = self._loaded_font_families.get(key)
        if cached is not None:
            return cached

        font_id = QFontDatabase.addApplicationFont(key)
        if font_id < 0:
            return style.font_family

        families = QFontDatabase.applicationFontFamilies(font_id)
        if not families:
            return style.font_family

        self._loaded_font_families[key] = families[0]
        return families[0]

    def _apply_open_type_features(self, font: QFont, features: OpenTypeFeatures) -> None:
        for tag_name, enabled in (
            ("liga", features.ligatures),
            ("clig", features.ligatures),
            ("kern", features.kerning),
            ("calt", features.contextual_alternates),
        ):
            tag = QFont.Tag.fromString(tag_name)
            if tag.isValid():
                font.setFeature(tag, 1 if enabled else 0)

    def _text_option(self, text_data: TextLayerData) -> QTextOption:
        option = QTextOption()
        option.setWrapMode(
            QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere
            if text_data.layout.hyphenation
            else QTextOption.WrapMode.WordWrap
        )
        option.setUseDesignMetrics(text_data.style.anti_alias == TextAntiAliasMode.SMOOTH)
        option.setAlignment(self._alignment(text_data.geometry.alignment))
        if text_data.geometry.direction == TextDirection.RIGHT_TO_LEFT:
            option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        elif text_data.geometry.direction == TextDirection.LEFT_TO_RIGHT:
            option.setTextDirection(Qt.LayoutDirection.LeftToRight)
        return option

    def _effective_baseline_shift(self, style: TextStyle) -> float:
        shift = style.baseline_shift
        if style.script == "superscript":
            shift += style.font_size * 0.34
        elif style.script == "subscript":
            shift -= style.font_size * 0.18
        return shift

    def _display_text(self, text_data: TextLayerData) -> str:
        if text_data.geometry.direction != TextDirection.TOP_TO_BOTTOM:
            return text_data.content.text

        lines: list[str] = []
        for paragraph in text_data.content.text.splitlines() or [""]:
            lines.append("\n".join(paragraph))
        return "\n\n".join(lines)

    def _alignment(self, alignment: TextAlignment) -> Qt.AlignmentFlag:
        if alignment == TextAlignment.CENTER:
            return Qt.AlignmentFlag.AlignHCenter
        if alignment == TextAlignment.RIGHT:
            return Qt.AlignmentFlag.AlignRight
        if alignment == TextAlignment.JUSTIFY:
            return Qt.AlignmentFlag.AlignJustify
        return Qt.AlignmentFlag.AlignLeft

    def _configure_painter(self, painter: QPainter, anti_alias: TextAntiAliasMode) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, anti_alias != TextAntiAliasMode.SHARP)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, anti_alias != TextAntiAliasMode.SHARP)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    def _cache_key(self, text_data: TextLayerData, target_size: QSize) -> tuple[object, ...]:
        style = text_data.style
        geometry = text_data.geometry
        layout = text_data.layout
        return (
            text_data.content.revision,
            text_data.content.text,
            target_size.width(),
            target_size.height(),
            style.font_family,
            str(style.font_path) if style.font_path is not None else "",
            style.font_style or "",
            style.font_size,
            style.color.name(QColor.NameFormat.HexArgb),
            style.tracking,
            style.leading,
            style.vertical_scale,
            style.horizontal_scale,
            style.baseline_shift,
            style.bold,
            style.italic,
            style.underline,
            style.strikeout,
            style.capitalization,
            style.script,
            style.anti_alias.value,
            geometry.alignment.value,
            geometry.direction.value,
            geometry.padding,
            geometry.indent_left,
            geometry.indent_right,
            geometry.first_line_indent,
            geometry.space_before,
            geometry.space_after,
            geometry.paragraph_mode,
            layout.engine.value,
            layout.language,
            layout.hyphenation,
            layout.kerning_mode,
            layout.kerning_value,
            layout.features.ligatures,
            layout.features.kerning,
            layout.features.contextual_alternates,
        )
