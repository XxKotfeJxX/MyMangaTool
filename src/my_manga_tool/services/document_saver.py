from __future__ import annotations

from pathlib import Path

from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer

from ..config.paths import default_save_directory
from ..models.document import DocumentModel
from ..models.save_options import SaveOptions
from ..utils.qt_image import qimage_to_pil
from .document_renderer import DocumentRenderer
from .exceptions import DocumentSaveError


class DocumentSaver:
    def __init__(self) -> None:
        self._renderer = DocumentRenderer()

    def save_default(self, document: DocumentModel) -> Path:
        directory = default_save_directory()
        suffix = ".psd" if document.has_multiple_layers() else ".jpg"
        target = directory / f"{self._safe_stem(document)}{suffix}"
        format_name = "PSD" if suffix == ".psd" else "JPEG"
        return self.save_as(document, SaveOptions(target, format_name, 100))

    def save_as(self, document: DocumentModel, options: SaveOptions) -> Path:
        target = self._target_with_suffix(options.path, options.format_name)
        target.parent.mkdir(parents=True, exist_ok=True)
        format_name = options.format_name.upper()

        try:
            if format_name in {"JPG", "JPEG"}:
                self._save_jpeg(document, target, options.quality)
            elif format_name == "PNG":
                self._save_png(document, target)
            elif format_name == "PSD":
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
        psd = PSDImage.new(
            "RGBA",
            (document.canvas_width, document.canvas_height),
            (255, 255, 255, 255),
        )

        for layer in reversed(document.layers):
            layer_canvas = self._renderer.render_layer_canvas(document, layer)
            pil_layer, left, top = self._cropped_layer_image(qimage_to_pil(layer_canvas))
            psd_layer = PixelLayer.frompil(
                pil_layer,
                psd,
                name=layer.name,
                top=top,
                left=left,
            )
            psd_layer.visible = layer.visible
            psd.append(psd_layer)

        psd.save(target, encoding="utf-8")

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
        }
        suffix = suffix_by_format.get(format_name.upper())
        if suffix is None:
            return path
        return path.with_suffix(suffix)

    def _safe_stem(self, document: DocumentModel) -> str:
        if document.path is not None and document.path.stem:
            return document.path.stem
        return "bez-nazvy"
