from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths


def default_save_directory() -> Path:
    system_downloads = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DownloadLocation
    ).strip()
    if system_downloads:
        base_directory = Path(system_downloads)
    else:
        system_documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        ).strip()
        base_directory = Path(system_documents) if system_documents else Path.home()
    return base_directory / "MyMangaSaves"
