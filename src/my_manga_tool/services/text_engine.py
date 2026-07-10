from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QImage,
    QPainter,
    QPainterPath,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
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


class TextEngine:
    _loaded_font_families: dict[str, str] = {}

    def __init__(self) -> None:
        self._path_cache: dict[tuple[object, ...], QPainterPath] = {}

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
        layout = document.documentLayout()
        block = document.begin()

        while block.isValid():
            block_rect = layout.blockBoundingRect(block)
            block_text = block.text()
            text_layout = block.layout()
            for index in range(text_layout.lineCount()):
                line = text_layout.lineAt(index)
                line_rect = line.naturalTextRect().translated(block_rect.topLeft())
                if not line_rect.intersects(frame_rect):
                    continue
                text = block_text[line.textStart() : line.textStart() + line.textLength()]
                if not text:
                    continue
                baseline = block_rect.topLeft() + line.position() + QPointF(0, line.ascent())
                path.addText(baseline, font, text)
            block = block.next()

        path.setFillRule(Qt.FillRule.WindingFill)
        self._path_cache[key] = QPainterPath(path)
        if len(self._path_cache) > 32:
            self._path_cache.pop(next(iter(self._path_cache)))
        return path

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

        if text_data.style.leading is not None:
            block_format = QTextBlockFormat()
            block_format.setLineHeight(
                max(1.0, text_data.style.leading),
                QTextBlockFormat.LineHeightTypes.FixedHeight.value,
            )
            cursor.mergeBlockFormat(block_format)
        return document

    def _font(self, text_data: TextLayerData) -> QFont:
        style = text_data.style
        font = QFont(self._font_family(style))
        font.setPointSizeF(max(1.0, style.font_size))
        font.setBold(style.bold)
        font.setItalic(style.italic)
        font.setUnderline(style.underline)
        font.setKerning(text_data.layout.features.kerning)
        if style.tracking:
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, style.tracking)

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
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        option.setUseDesignMetrics(text_data.style.anti_alias == TextAntiAliasMode.SMOOTH)
        option.setAlignment(self._alignment(text_data.geometry.alignment))
        if text_data.geometry.direction == TextDirection.RIGHT_TO_LEFT:
            option.setTextDirection(Qt.LayoutDirection.RightToLeft)
        elif text_data.geometry.direction == TextDirection.LEFT_TO_RIGHT:
            option.setTextDirection(Qt.LayoutDirection.LeftToRight)
        return option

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
            style.font_size,
            style.color.name(QColor.NameFormat.HexArgb),
            style.tracking,
            style.leading,
            style.bold,
            style.italic,
            style.underline,
            style.anti_alias.value,
            geometry.alignment.value,
            geometry.direction.value,
            geometry.padding,
            layout.engine.value,
            layout.language,
            layout.hyphenation,
            layout.features.ligatures,
            layout.features.kerning,
            layout.features.contextual_alternates,
        )
