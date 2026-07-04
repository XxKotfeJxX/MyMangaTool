from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def apply_theme(app: QApplication) -> None:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#141619"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#e7ecef"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#101215"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#1b1f24"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#f6f7f8"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#1b1d21"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#e7ecef"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#20252b"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e7ecef"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#36c28f"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#07120f"))
    app.setPalette(palette)

    style_path = Path(__file__).resolve().parents[1] / "resources" / "styles" / "dark.qss"
    app.setStyleSheet(style_path.read_text(encoding="utf-8"))
