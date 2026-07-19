from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)


ICON_DIR = Path(__file__).resolve().parents[2] / "resources" / "icons"


def make_tool_icon(tool_id: str, active: bool = False) -> QIcon:
    pixmap = QPixmap(28, 28)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor("#36c28f" if active else "#d8dee7")
    accent = QColor("#6aa7ff" if active else "#8995a5")

    draw_map: dict[str, Callable[[QPainter, QColor, QColor], None]] = {
        "move": _draw_move,
        "rect_select": _draw_rect_select,
        "lasso": _draw_lasso,
        "magnetic_lasso": _draw_lasso,
        "quick_select": _draw_quick_select,
        "crop": _draw_crop,
        "eyedropper": _draw_eyedropper,
        "patch": _draw_patch,
        "healing_brush": _draw_healing_brush,
        "spot_healing": _draw_healing,
        "brush": _draw_brush,
        "clone_stamp": _draw_stamp,
        "history_brush": _draw_history,
        "eraser": _draw_eraser,
        "gradient": _draw_gradient,
        "fill": _draw_fill,
        "blur": _draw_blur,
        "sharpen": _draw_sharpen,
        "pen": _draw_pen,
        "text": _draw_text,
        "text_horizontal": _draw_text,
        "text_vertical": _draw_vertical_text,
        "text_mask_horizontal": _draw_text_mask,
        "text_mask_vertical": _draw_vertical_text_mask,
        "path_select": _draw_path_select,
        "shape": _draw_shape,
        "shape_rect": _draw_shape,
        "shape_ellipse": _draw_shape_ellipse,
        "shape_line": _draw_shape_line,
        "shape_more": _draw_shape_more,
        "hand": _draw_hand,
        "zoom": _draw_zoom,
    }
    draw_map.get(tool_id, _draw_shape)(painter, color, accent)
    painter.end()
    return QIcon(pixmap)


def make_layer_action_icon(action_id: str) -> QIcon:
    if action_id == "effects":
        return QIcon(str(ICON_DIR / "iconoir_fx.svg"))

    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor("#dce3ea")
    accent = QColor("#36c28f")
    draw_map: dict[str, Callable[[QPainter, QColor, QColor], None]] = {
        "mask": _draw_layer_mask,
        "new_layer": _draw_new_layer,
        "trash": _draw_trash,
    }
    draw_map.get(action_id, _draw_new_layer)(painter, color, accent)
    painter.end()
    return QIcon(pixmap)


def make_visibility_icon(visible: bool) -> QIcon:
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor("#d8dee7" if visible else "#707b88")
    accent = QColor("#36c28f" if visible else "#e06c75")

    painter.setPen(_tool_pen(color, 1.7))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(3, 12))
    path.cubicTo(QPointF(7, 6), QPointF(17, 6), QPointF(21, 12))
    path.cubicTo(QPointF(17, 18), QPointF(7, 18), QPointF(3, 12))
    painter.drawPath(path)
    painter.setBrush(color if visible else Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(12, 12), 3.2, 3.2)

    if not visible:
        painter.setPen(_tool_pen(accent, 2.0))
        painter.drawLine(QPointF(5, 20), QPointF(20, 5))

    painter.end()
    return QIcon(pixmap)


def make_typography_icon(icon_id: str) -> QIcon:
    """Compact Photoshop-like glyphs for Character and Paragraph panels."""

    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor("#dce3ea")
    accent = QColor("#36c28f")
    painter.setPen(_tool_pen(color, 1.45))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if icon_id in {"bold", "italic", "all_caps", "small_caps", "superscript", "subscript"}:
        labels = {
            "bold": "B",
            "italic": "I",
            "all_caps": "TT",
            "small_caps": "Tt",
            "superscript": "x²",
            "subscript": "x₂",
        }
        font = QFont("Segoe UI", 10)
        font.setBold(icon_id == "bold")
        font.setItalic(icon_id == "italic")
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(QRectF(1, 1, 22, 22), Qt.AlignmentFlag.AlignCenter, labels[icon_id])
    elif icon_id in {"underline", "strikeout"}:
        font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(QRectF(3, 0, 18, 20), Qt.AlignmentFlag.AlignCenter, "T")
        y = 20 if icon_id == "underline" else 12
        painter.setPen(_tool_pen(accent, 1.6))
        painter.drawLine(QPointF(5, y), QPointF(19, y))
    elif icon_id in {"align_left", "align_center", "align_right", "justify"}:
        widths = (17, 12, 17, 14)
        for index, width in enumerate(widths):
            y = 5 + index * 4.5
            if icon_id == "align_center":
                x = 12 - width / 2
            elif icon_id == "align_right":
                x = 20 - width
            else:
                x = 4
            painter.drawLine(QPointF(x, y), QPointF(x + width, y))
    elif icon_id.startswith("justify_"):
        for index, width in enumerate((17, 17, 17, 11)):
            y = 5 + index * 4.5
            if index == 3 and icon_id == "justify_center":
                x = 12 - width / 2
            elif index == 3 and icon_id == "justify_right":
                x = 20 - width
            else:
                x = 4
            painter.drawLine(QPointF(x, y), QPointF(x + width, y))
    elif icon_id in {"leading", "vertical_scale", "space_before", "space_after"}:
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        painter.drawText(QRectF(2, 3, 12, 17), Qt.AlignmentFlag.AlignCenter, "A")
        painter.setPen(_tool_pen(accent, 1.35))
        painter.drawLine(QPointF(19, 5), QPointF(19, 19))
        painter.drawLine(QPointF(16.5, 7.5), QPointF(19, 5))
        painter.drawLine(QPointF(21.5, 7.5), QPointF(19, 5))
        painter.drawLine(QPointF(16.5, 16.5), QPointF(19, 19))
        painter.drawLine(QPointF(21.5, 16.5), QPointF(19, 19))
    elif icon_id in {"kerning", "tracking", "horizontal_scale"}:
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        painter.setPen(color)
        painter.drawText(QRectF(1, 3, 22, 14), Qt.AlignmentFlag.AlignCenter, "AV")
        painter.setPen(_tool_pen(accent, 1.25))
        painter.drawLine(QPointF(5, 19), QPointF(19, 19))
        painter.drawLine(QPointF(5, 19), QPointF(8, 16.5))
        painter.drawLine(QPointF(19, 19), QPointF(16, 16.5))
    elif icon_id == "baseline":
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        painter.setPen(color)
        painter.drawText(QRectF(2, 1, 13, 18), Qt.AlignmentFlag.AlignCenter, "T")
        painter.drawLine(QPointF(3, 18), QPointF(21, 18))
        painter.setPen(_tool_pen(accent, 1.3))
        painter.drawLine(QPointF(19, 6), QPointF(19, 15))
        painter.drawLine(QPointF(16.5, 8.5), QPointF(19, 6))
    elif icon_id == "language":
        painter.drawEllipse(QPointF(12, 12), 8, 8)
        painter.drawEllipse(QPointF(12, 12), 3.5, 8)
        painter.drawLine(QPointF(4, 12), QPointF(20, 12))
    elif icon_id in {"indent_left", "indent_right", "first_line"}:
        for index in range(4):
            y = 5 + index * 4.5
            start = 7 if (icon_id == "first_line" and index == 0) else 4
            painter.drawLine(QPointF(start, y), QPointF(20, y))
        painter.setPen(_tool_pen(accent, 1.25))
        if icon_id == "indent_right":
            painter.drawLine(QPointF(20, 12), QPointF(15, 12))
        else:
            painter.drawLine(QPointF(4, 12), QPointF(9, 12))
    elif icon_id == "hyphenation":
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        painter.setPen(color)
        painter.drawText(QRectF(1, 1, 22, 22), Qt.AlignmentFlag.AlignCenter, "a-b")
    else:
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        painter.setPen(color)
        painter.drawText(QRectF(1, 1, 22, 22), Qt.AlignmentFlag.AlignCenter, "T")

    painter.end()
    return QIcon(pixmap)


def _tool_pen(color: QColor, width: float = 1.9) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _draw_move(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.drawLine(QPointF(14, 5), QPointF(14, 23))
    p.drawLine(QPointF(5, 14), QPointF(23, 14))
    p.setBrush(color)
    p.drawPolygon(QPolygonF([QPointF(14, 3), QPointF(10, 8), QPointF(18, 8)]))
    p.drawPolygon(QPolygonF([QPointF(25, 14), QPointF(20, 10), QPointF(20, 18)]))


def _draw_rect_select(p: QPainter, color: QColor, accent: QColor) -> None:
    pen = _tool_pen(color, 1.6)
    pen.setStyle(Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(6, 6, 16, 16))


def _draw_lasso(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    path = QPainterPath(QPointF(7, 10))
    path.cubicTo(QPointF(3, 16), QPointF(11, 24), QPointF(19, 19))
    path.cubicTo(QPointF(26, 14), QPointF(21, 5), QPointF(12, 7))
    p.drawPath(path)
    p.setPen(_tool_pen(accent, 1.4))
    p.drawLine(QPointF(19, 19), QPointF(24, 24))
    p.drawEllipse(QPointF(21.8, 22.0), 2.0, 2.0)


def _draw_quick_select(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.drawLine(QPointF(8, 21), QPointF(18, 11))
    p.setBrush(color)
    p.drawEllipse(QPointF(19, 9), 3.0, 3.0)
    pen = _tool_pen(accent, 1.3)
    pen.setStyle(Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(13, 13), 8.0, 7.0)


def _draw_crop(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 2.0))
    p.drawLine(QPointF(9, 4), QPointF(9, 19))
    p.drawLine(QPointF(4, 9), QPointF(19, 9))
    p.drawLine(QPointF(19, 9), QPointF(19, 24))
    p.drawLine(QPointF(9, 19), QPointF(24, 19))


def _draw_eyedropper(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 2.0))
    p.drawLine(QPointF(10, 19), QPointF(20, 9))
    p.drawLine(QPointF(17, 6), QPointF(22, 11))
    p.drawLine(QPointF(8, 21), QPointF(5, 23))
    p.setBrush(accent)
    p.drawEllipse(QPointF(20, 8), 2.4, 2.4)


def _draw_patch(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(6, 8, 16, 12), 4, 4)
    p.setPen(_tool_pen(accent, 1.1))
    p.drawLine(QPointF(10, 8), QPointF(10, 20))
    p.drawLine(QPointF(14, 8), QPointF(14, 20))
    p.drawLine(QPointF(18, 8), QPointF(18, 20))


def _draw_healing_brush(p: QPainter, color: QColor, accent: QColor) -> None:
    _draw_brush(p, color, accent)
    p.setPen(_tool_pen(accent, 1.4))
    p.drawLine(QPointF(18, 17), QPointF(24, 17))
    p.drawLine(QPointF(21, 14), QPointF(21, 20))


def _draw_healing(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(6, 10, 16, 8), 3, 3)
    p.drawLine(QPointF(11, 10), QPointF(11, 18))
    p.drawLine(QPointF(17, 10), QPointF(17, 18))
    p.setBrush(accent)
    p.drawEllipse(QPointF(14, 14), 1.6, 1.6)


def _draw_brush(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 2.0))
    p.drawLine(QPointF(18, 6), QPointF(9, 17))
    p.setBrush(color)
    p.drawEllipse(QPointF(8, 19), 3.2, 2.8)
    p.setPen(_tool_pen(accent, 1.4))
    p.drawLine(QPointF(7, 23), QPointF(16, 23))


def _draw_stamp(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(9, 7, 10, 7), 2, 2)
    p.drawLine(QPointF(14, 14), QPointF(14, 18))
    p.drawRoundedRect(QRectF(6, 18, 16, 4), 1, 1)


def _draw_history(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(accent, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(14, 11), 6.0, 6.0)
    p.drawLine(QPointF(14, 11), QPointF(14, 7))
    p.drawLine(QPointF(14, 11), QPointF(18, 13))
    p.setPen(_tool_pen(color, 1.8))
    p.drawLine(QPointF(8, 23), QPointF(19, 18))


def _draw_eraser(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.7))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(8, 18), QPointF(16, 8), QPointF(22, 14), QPointF(14, 23)]))
    p.setPen(_tool_pen(accent, 1.2))
    p.drawLine(QPointF(12, 13), QPointF(18, 19))


def _draw_gradient(p: QPainter, color: QColor, accent: QColor) -> None:
    gradient = QLinearGradient(QPointF(6, 8), QPointF(22, 20))
    gradient.setColorAt(0, color)
    gradient.setColorAt(1, QColor("#242a31"))
    p.setPen(_tool_pen(color, 1.2))
    p.setBrush(gradient)
    p.drawRect(QRectF(6, 8, 16, 12))


def _draw_fill(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.7))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(8, 10), QPointF(15, 5), QPointF(22, 12), QPointF(14, 20)]))
    p.drawLine(QPointF(11, 17), QPointF(20, 8))
    p.setBrush(accent)
    p.setPen(Qt.PenStyle.NoPen)
    path = QPainterPath(QPointF(18, 18))
    path.cubicTo(QPointF(15, 21), QPointF(16, 24), QPointF(19, 24))
    path.cubicTo(QPointF(22, 24), QPointF(23, 21), QPointF(18, 18))
    p.drawPath(path)


def _draw_blur(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.7))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(14, 5))
    path.cubicTo(QPointF(7, 14), QPointF(8, 23), QPointF(14, 23))
    path.cubicTo(QPointF(20, 23), QPointF(21, 14), QPointF(14, 5))
    p.drawPath(path)
    p.setPen(_tool_pen(accent, 1.2))
    p.drawLine(QPointF(11, 18), QPointF(17, 18))


def _draw_sharpen(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(14, 5), QPointF(22, 22), QPointF(6, 22)]))
    p.setPen(_tool_pen(accent, 1.3))
    p.drawLine(QPointF(14, 9), QPointF(14, 18))


def _draw_pen(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(14, 5), QPointF(21, 17), QPointF(14, 24), QPointF(7, 17)]))
    p.drawLine(QPointF(14, 5), QPointF(14, 16))
    p.setBrush(accent)
    p.drawEllipse(QPointF(14, 17), 2.0, 2.0)


def _draw_text(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(color)
    font = QFont("Segoe UI", 17, QFont.Weight.Bold)
    p.setFont(font)
    p.drawText(QRectF(4, 2, 20, 24), Qt.AlignmentFlag.AlignCenter, "T")


def _draw_vertical_text(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(color)
    font = QFont("Segoe UI", 11, QFont.Weight.Bold)
    p.setFont(font)
    p.drawText(QRectF(6, 2, 16, 12), Qt.AlignmentFlag.AlignCenter, "T")
    p.drawText(QRectF(6, 13, 16, 12), Qt.AlignmentFlag.AlignCenter, "T")
    p.setPen(_tool_pen(accent, 1.2))
    p.drawLine(QPointF(23, 5), QPointF(23, 22))


def _draw_text_mask(p: QPainter, color: QColor, accent: QColor) -> None:
    _draw_text(p, color, accent)
    pen = _tool_pen(accent, 1.2)
    pen.setStyle(Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(5, 5, 18, 18))


def _draw_vertical_text_mask(p: QPainter, color: QColor, accent: QColor) -> None:
    _draw_vertical_text(p, color, accent)
    pen = _tool_pen(accent, 1.2)
    pen.setStyle(Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(5, 5, 18, 18))


def _draw_path_select(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.7))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF([QPointF(8, 5), QPointF(20, 16), QPointF(14, 17), QPointF(11, 24)]))
    p.setPen(_tool_pen(accent, 1.2))
    p.drawLine(QPointF(17, 6), QPointF(22, 6))
    p.drawEllipse(QPointF(23, 6), 1.5, 1.5)


def _draw_shape(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(7, 7, 14, 14), 2, 2)


def _draw_shape_ellipse(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(6, 8, 16, 12))


def _draw_shape_line(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 2.0))
    p.drawLine(QPointF(7, 21), QPointF(21, 7))


def _draw_shape_more(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setBrush(color)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(8, 14), 1.8, 1.8)
    p.drawEllipse(QPointF(14, 14), 1.8, 1.8)
    p.drawEllipse(QPointF(20, 14), 1.8, 1.8)


def _draw_hand(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(8, 15))
    path.lineTo(QPointF(8, 10))
    path.cubicTo(QPointF(8, 7), QPointF(11, 7), QPointF(11, 10))
    path.lineTo(QPointF(11, 8))
    path.cubicTo(QPointF(11, 5), QPointF(14, 5), QPointF(14, 8))
    path.lineTo(QPointF(14, 9))
    path.cubicTo(QPointF(14, 6), QPointF(17, 6), QPointF(17, 9))
    path.lineTo(QPointF(17, 11))
    path.cubicTo(QPointF(18, 9), QPointF(21, 10), QPointF(20, 13))
    path.lineTo(QPointF(18, 21))
    path.cubicTo(QPointF(16, 24), QPointF(10, 23), QPointF(8, 18))
    path.closeSubpath()
    p.drawPath(path)


def _draw_zoom(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.9))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(12, 12), 6.0, 6.0)
    p.drawLine(QPointF(17, 17), QPointF(23, 23))
    p.setPen(_tool_pen(accent, 1.3))
    p.drawLine(QPointF(9, 12), QPointF(15, 12))
    p.drawLine(QPointF(12, 9), QPointF(12, 15))


def _draw_layer_mask(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(4, 6, 16, 12), 2, 2)
    p.setPen(_tool_pen(accent, 1.6))
    p.drawEllipse(QPointF(12, 12), 4.0, 4.0)


def _draw_new_layer(p: QPainter, color: QColor, accent: QColor) -> None:
    p.setPen(_tool_pen(color, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(6, 4, 12, 15), 2, 2)
    p.setPen(_tool_pen(accent, 1.7))
    p.drawLine(QPointF(12, 9), QPointF(12, 15))
    p.drawLine(QPointF(9, 12), QPointF(15, 12))


def _draw_trash(p: QPainter, color: QColor, accent: QColor) -> None:
    del accent
    p.setPen(_tool_pen(color, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(8, 8), QPointF(16, 8))
    p.drawLine(QPointF(10, 6), QPointF(14, 6))
    p.drawRoundedRect(QRectF(7, 9, 10, 11), 2, 2)
    p.drawLine(QPointF(10, 11), QPointF(10, 18))
    p.drawLine(QPointF(14, 11), QPointF(14, 18))
