from __future__ import annotations

from pathlib import Path


def default_save_directory() -> Path:
    return Path.home() / "Downloads" / "MyMangaSaves"
