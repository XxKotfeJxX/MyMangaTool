from __future__ import annotations

from pathlib import Path

from ..config.paths import default_save_directory
from ..models.document import DocumentModel
from ..models.save_options import SaveOptions
from ..utils.qt_image import qimage_to_pil
from .document_renderer import DocumentRenderer
from .exceptions import DocumentSaveError
from .psd_exporter import PsdExporter


class DocumentSaver:
    def __init__(self) -> None:
        self._renderer = DocumentRenderer()
        self._psd_exporter = PsdExporter(self._renderer)

    def save_default(self, document: DocumentModel) -> Path:
        directory = default_save_directory()
        source_is_photoshop = (
            document.format_name.upper() in {"PSD", "PSB"}
            or document.psd is not None
        )
        if source_is_photoshop or document.has_multiple_layers():
            suffix = ".psb" if self._requires_psb(document) else ".psd"
        else:
            suffix = ".jpg"
        target = directory / f"{self._safe_stem(document)}{suffix}"
        format_name = "PSB" if suffix == ".psb" else ("PSD" if suffix == ".psd" else "JPEG")
        return self.save_as(document, SaveOptions(target, format_name, 100))

    def save_as(self, document: DocumentModel, options: SaveOptions) -> Path:
        target = self._target_with_suffix(options.path, options.format_name)
        format_name = options.format_name.upper()
        if format_name == "PSD" and self._requires_psb(document):
            target = target.with_suffix(".psb")
            format_name = "PSB"
        target.parent.mkdir(parents=True, exist_ok=True)

        try:
            if format_name in {"JPG", "JPEG"}:
                self._save_jpeg(document, target, options.quality)
            elif format_name == "PNG":
                self._save_png(document, target)
            elif format_name in {"PSD", "PSB"}:
                self._save_psd(document, target)
            else:
                raise DocumentSaveError(
                    f"Непідтримуваний формат збереження: {options.format_name}"
                )
        except DocumentSaveError:
            raise
        except Exception as exc:
            raise DocumentSaveError(f"Не вдалося зберегти документ: {exc}") from exc

        return target

    def _save_jpeg(self, document: DocumentModel, target: Path, quality: int) -> None:
        composite = self._renderer.render_composite(document)
        pil_image = qimage_to_pil(composite).convert("RGB")
        pil_image.save(
            target,
            "JPEG",
            quality=max(1, min(100, quality)),
            optimize=True,
            subsampling=0,
        )

    def _save_png(self, document: DocumentModel, target: Path) -> None:
        composite = self._renderer.render_composite(document)
        composite.save(str(target), "PNG")

    def _save_psd(self, document: DocumentModel, target: Path) -> None:
        self._psd_exporter.save(document, target)

    def _cropped_layer_image(self, pil_image):
        from PIL import Image

        bbox = pil_image.getbbox()
        if bbox is None:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0, 0

        left, top, _right, _bottom = bbox
        return pil_image.crop(bbox), left, top

    def _target_with_suffix(self, path: Path, format_name: str) -> Path:
        suffix_by_format = {
            "JPEG": ".jpg",
            "JPG": ".jpg",
            "PNG": ".png",
            "PSD": ".psd",
            "PSB": ".psb",
        }
        suffix = suffix_by_format.get(format_name.upper())
        if suffix is None:
            return path
        return path.with_suffix(suffix)

    def _safe_stem(self, document: DocumentModel) -> str:
        if document.path is not None and document.path.stem:
            return document.path.stem
        return "bez-nazvy"

    def _requires_psb(self, document: DocumentModel) -> bool:
        return bool(
            document.canvas_width > 30_000
            or document.canvas_height > 30_000
            or (document.psd is not None and document.psd.version == 2)
        )
