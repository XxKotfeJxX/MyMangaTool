from __future__ import annotations

from PySide6.QtGui import QFont, QFontDatabase

from ..models.text import TextStyle


_ITALIC_STYLE_TOKENS = ("italic", "oblique", "slanted")
_BOLD_STYLE_TOKENS = ("bold", "black", "heavy", "demi", "semi")


def font_style_traits(family: str, style_name: str, point_size: float) -> tuple[bool, bool]:
    """Return the bold/italic traits represented by a named font variation."""

    requested = style_name.strip()
    if not requested:
        return False, False

    available = {
        candidate.casefold(): candidate for candidate in QFontDatabase.styles(family)
    }
    resolved = available.get(requested.casefold())
    if resolved is not None:
        font = QFontDatabase.font(family, resolved, max(1, round(point_size)))
        return font.bold(), font.italic()

    # A combo can temporarily contain a style that is not present in the
    # database (for example while the editable family is changing).  Keep the
    # common traits functional instead of silently falling back to Regular.
    normalized = requested.casefold()
    return (
        any(token in normalized for token in _BOLD_STYLE_TOKENS),
        any(token in normalized for token in _ITALIC_STYLE_TOKENS),
    )


def text_style_font(style: TextStyle, family: str | None = None) -> QFont:
    """Build a QFont without losing named variations such as Light or Condensed."""

    resolved_family = family or style.font_family
    point_size = max(1.0, style.font_size)
    if style.script in {"superscript", "subscript"}:
        point_size *= 0.65
    if style.font_style:
        font = QFontDatabase.font(
            resolved_family,
            style.font_style,
            max(1, round(point_size)),
        )
    else:
        font = QFont(resolved_family)

    font.setPointSizeF(point_size)
    # bold/italic can also represent faux traits imported from a PSD.  Named
    # variants remain authoritative, while explicit positive traits are still
    # honoured when the font itself does not provide them.
    if not style.font_style:
        font.setBold(style.bold)
        font.setItalic(style.italic)
    else:
        if style.bold and not font.bold():
            font.setBold(True)
        if style.italic and not font.italic():
            font.setItalic(True)
    font.setUnderline(style.underline)
    font.setStrikeOut(style.strikeout)
    font.setStretch(max(1, min(400, round(style.horizontal_scale))))
    if style.capitalization == "all_caps":
        font.setCapitalization(QFont.Capitalization.AllUppercase)
    elif style.capitalization == "small_caps":
        font.setCapitalization(QFont.Capitalization.SmallCaps)
    else:
        font.setCapitalization(QFont.Capitalization.MixedCase)
    if style.tracking:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, style.tracking)
    return font
