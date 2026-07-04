from __future__ import annotations

from pathlib import Path

from ..models.document import DocumentModel
from ..models.layer import LayerModel
from ..utils.qt_image import pil_to_qimage
from .exceptions import ImageLoadError


class PsdLoader:
    _ENCODINGS = ("utf-8", "cp1251", "macroman")

    def load(self, path: Path) -> DocumentModel:
        try:
            from psd_tools import PSDImage
        except ImportError as exc:
            raise ImageLoadError(
                "Для PSD/PSB потрібен psd-tools. Встанови залежності з requirements.txt."
            ) from exc

        try:
            psd = self._open_with_encoding_fallback(PSDImage, path)
            composite = psd.composite()
        except Exception as exc:  # psd-tools raises several format-specific errors.
            raise ImageLoadError(f"Не вдалося прочитати документ Photoshop: {exc}") from exc

        if composite is None:
            raise ImageLoadError("Документ Photoshop не має зображення для показу.")

        layers = self._extract_layers(psd)
        if not layers:
            layers = [LayerModel.from_image("Композиція", pil_to_qimage(composite))]

        return DocumentModel(
            path=path,
            canvas_width=int(getattr(psd, "width", composite.width)),
            canvas_height=int(getattr(psd, "height", composite.height)),
            format_name=path.suffix.upper().lstrip("."),
            layers=layers,
            color_mode=str(getattr(psd, "color_mode", "RGBA")),
            selected_layer_id=layers[0].id if layers else None,
        )

    def _open_with_encoding_fallback(self, psd_image_class, path: Path):
        last_error: Exception | None = None
        for encoding in self._ENCODINGS:
            try:
                return psd_image_class.open(path, encoding=encoding)
            except UnicodeError as exc:
                last_error = exc

        try:
            return psd_image_class.open(path)
        except Exception as exc:
            raise last_error or exc from exc

    def _extract_layers(self, psd) -> list[LayerModel]:
        layers: list[LayerModel] = []

        def walk(items, depth: int = 0) -> None:
            for item in items:
                name = str(getattr(item, "name", "Шар") or "Шар")
                visible_method = getattr(item, "is_visible", None)
                visible = bool(visible_method()) if callable(visible_method) else True
                opacity_raw = getattr(item, "opacity", 255)
                opacity = max(0.0, min(1.0, float(opacity_raw) / 255.0))
                is_group_method = getattr(item, "is_group", None)
                is_group = bool(is_group_method()) if callable(is_group_method) else False
                if is_group:
                    try:
                        walk(item, depth + 1)
                    except TypeError:
                        continue
                    continue

                layer_image = self._layer_image(item)
                if layer_image is None or layer_image.isNull():
                    continue

                left, top = self._layer_offset(item)
                layers.append(
                    LayerModel.from_image(
                        name=name,
                        image=layer_image,
                        left=left,
                        top=top,
                        visible=visible,
                        opacity=opacity,
                        kind="pixel",
                        depth=depth,
                    )
                )

        try:
            walk(psd)
        except TypeError:
            pass

        # psd-tools iterates from bottom to top. The UI keeps Photoshop-like top-first order.
        return list(reversed(layers))

    def _layer_image(self, item):
        try:
            pil_image = item.composite()
        except Exception:
            try:
                pil_image = item.topil()
            except Exception:
                return None

        if pil_image is None:
            return None
        return pil_to_qimage(pil_image)

    def _layer_offset(self, item) -> tuple[int, int]:
        left = getattr(item, "left", None)
        top = getattr(item, "top", None)
        if left is not None and top is not None:
            return int(left), int(top)

        bbox = getattr(item, "bbox", None)
        if bbox is None:
            return 0, 0

        try:
            return int(bbox[0]), int(bbox[1])
        except (TypeError, IndexError):
            return int(getattr(bbox, "x1", 0)), int(getattr(bbox, "y1", 0))
