class ImageLoadError(RuntimeError):
    """Документ не вдалося декодувати у зображення полотна."""


class DocumentSaveError(RuntimeError):
    """Документ не вдалося записати на диск."""
