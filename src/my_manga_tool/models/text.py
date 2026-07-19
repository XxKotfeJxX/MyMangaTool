from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from PySide6.QtCore import QRectF, QSize
from PySide6.QtGui import QColor, QImage


class TextAntiAliasMode(str, Enum):
    SHARP = "sharp"
    CRISP = "crisp"
    STRONG = "strong"
    SMOOTH = "smooth"
    SYSTEM_LCD = "system_lcd"


class TextLayoutEngineKind(str, Enum):
    WORLD_READY = "world_ready"
    LEGACY_REGIONAL = "legacy_regional"


class TextDirection(str, Enum):
    AUTO = "auto"
    LEFT_TO_RIGHT = "ltr"
    RIGHT_TO_LEFT = "rtl"
    TOP_TO_BOTTOM = "ttb"


class TextAlignment(str, Enum):
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"
    JUSTIFY = "justify"


@dataclass
class TextContent:
    text: str
    revision: int = 0

    def replace(self, text: str) -> None:
        if self.text == text:
            return
        self.text = text
        self.revision += 1

    def copy(self) -> "TextContent":
        return TextContent(self.text, self.revision)


@dataclass
class TextStyle:
    font_family: str = "Segoe UI"
    font_path: Path | None = None
    font_style: str | None = None
    font_size: float = 36.0
    color: QColor = field(default_factory=lambda: QColor("#111111"))
    tracking: float = 0.0
    leading: float | None = None
    vertical_scale: float = 100.0
    horizontal_scale: float = 100.0
    baseline_shift: float = 0.0
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikeout: bool = False
    capitalization: str = "normal"
    script: str = "normal"
    anti_alias: TextAntiAliasMode = TextAntiAliasMode.SMOOTH

    def copy(self) -> "TextStyle":
        return TextStyle(
            font_family=self.font_family,
            font_path=self.font_path,
            font_style=self.font_style,
            font_size=self.font_size,
            color=QColor(self.color),
            tracking=self.tracking,
            leading=self.leading,
            vertical_scale=self.vertical_scale,
            horizontal_scale=self.horizontal_scale,
            baseline_shift=self.baseline_shift,
            bold=self.bold,
            italic=self.italic,
            underline=self.underline,
            strikeout=self.strikeout,
            capitalization=self.capitalization,
            script=self.script,
            anti_alias=self.anti_alias,
        )


@dataclass
class TextGeometry:
    box: QRectF
    alignment: TextAlignment = TextAlignment.LEFT
    direction: TextDirection = TextDirection.AUTO
    padding: float = 0.0
    indent_left: float = 0.0
    indent_right: float = 0.0
    first_line_indent: float = 0.0
    space_before: float = 0.0
    space_after: float = 0.0
    paragraph_mode: str = "left"

    def copy(self) -> "TextGeometry":
        return TextGeometry(
            box=QRectF(self.box),
            alignment=self.alignment,
            direction=self.direction,
            padding=self.padding,
            indent_left=self.indent_left,
            indent_right=self.indent_right,
            first_line_indent=self.first_line_indent,
            space_before=self.space_before,
            space_after=self.space_after,
            paragraph_mode=self.paragraph_mode,
        )


@dataclass
class OpenTypeFeatures:
    ligatures: bool = True
    kerning: bool = True
    contextual_alternates: bool = True

    def copy(self) -> "OpenTypeFeatures":
        return OpenTypeFeatures(
            ligatures=self.ligatures,
            kerning=self.kerning,
            contextual_alternates=self.contextual_alternates,
        )


@dataclass
class TextLayoutPreferences:
    engine: TextLayoutEngineKind = TextLayoutEngineKind.WORLD_READY
    language: str = "uk"
    hyphenation: bool = False
    kerning_mode: str = "metrics"
    kerning_value: float = 0.0
    features: OpenTypeFeatures = field(default_factory=OpenTypeFeatures)

    def copy(self) -> "TextLayoutPreferences":
        return TextLayoutPreferences(
            engine=self.engine,
            language=self.language,
            hyphenation=self.hyphenation,
            kerning_mode=self.kerning_mode,
            kerning_value=self.kerning_value,
            features=self.features.copy(),
        )


@dataclass
class TextRasterCache:
    image: QImage = field(default_factory=QImage)
    key: tuple[object, ...] = field(default_factory=tuple)
    size: QSize = field(default_factory=QSize)

    def is_valid(self, key: tuple[object, ...]) -> bool:
        return self.key == key and not self.image.isNull()

    def update(self, image: QImage, key: tuple[object, ...]) -> None:
        self.image = image.copy()
        self.key = key
        self.size = image.size()

    def clear(self) -> None:
        self.image = QImage()
        self.key = ()
        self.size = QSize()


@dataclass
class TextLayerData:
    content: TextContent
    style: TextStyle
    geometry: TextGeometry
    layout: TextLayoutPreferences = field(default_factory=TextLayoutPreferences)
    cache: TextRasterCache = field(default_factory=TextRasterCache)

    def invalidate_cache(self) -> None:
        self.cache.clear()

    def copy(self) -> "TextLayerData":
        return TextLayerData(
            content=self.content.copy(),
            style=self.style.copy(),
            geometry=self.geometry.copy(),
            layout=self.layout.copy(),
            cache=TextRasterCache(),
        )
