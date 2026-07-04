from __future__ import annotations

import sys
from collections.abc import Sequence

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from .config.theme import apply_theme
from .controllers.application_controller import ApplicationController
from .views.main_window import MainWindow


def build_app(argv: Sequence[str] | None = None) -> tuple[QApplication, MainWindow]:
    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setStyle("Fusion")

    QCoreApplication.setApplicationName("MyMangaTool")
    QCoreApplication.setApplicationVersion("0.1.0")
    QCoreApplication.setOrganizationName("Student")

    apply_theme(app)

    controller = ApplicationController()
    window = MainWindow(controller)
    return app, window


def main(argv: Sequence[str] | None = None) -> int:
    app, window = build_app(argv)
    window.show()
    return app.exec()
