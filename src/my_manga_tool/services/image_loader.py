from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QImageReader

from ..config.settings import PSD_EXTENSIONS, RASTER_EXTENSIONS, SUPPORTED_EXTENSIONS
from ..models.document import DocumentModel
from ..models.layer import LayerModel
from .exceptions import ImageLoadError
from .psd_loader import PsdLoader


class ImageLoader:
    def __init__(self) -> None:
        self._psd_loader = PsdLoader()

    def load(self, file_path: str | Path) -> DocumentModel:
        path = Path(file_path)
        if not path.exists():
            raise ImageLoadError(f"Файл не існує: {path}")

        extension = path.suffix.lower()
        if extension in PSD_EXTENSIONS:
            return self._psd_loader.load(path)

        if extension not in RASTER_EXTENSIONS:
            raise ImageLoadError(f"Непідтримуваний тип файлу: {extension or 'невідомий'}")

        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        reader.setDecideFormatFromContent(True)
        image = reader.read()
        if image.isNull():
            raise ImageLoadError(reader.errorString() or "Qt не зміг прочитати це зображення.")

        layer = LayerModel.from_image(path.stem or "Шар 1", image)

        return DocumentModel(
            path=path,
            canvas_width=image.width(),
            canvas_height=image.height(),
            format_name=bytes(reader.format()).decode(errors="ignore").upper()
            or extension.upper().lstrip("."),
            layers=[layer],
            selected_layer_id=layer.id,
        )

    @staticmethod
    def file_dialog_filter() -> str:
        all_supported = " ".join(f"*{ext}" for ext in SUPPORTED_EXTENSIONS)
        raster = " ".join(f"*{ext}" for ext in sorted(RASTER_EXTENSIONS))
        psd = " ".join(f"*{ext}" for ext in sorted(PSD_EXTENSIONS))
        return (
            f"Підтримувані зображення ({all_supported});;"
            f"Растрові зображення ({raster});;"
            f"Документи Photoshop ({psd});;"
            "Усі файли (*.*)"
        )
