from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SaveOptions:
    path: Path
    format_name: str
    quality: int = 100
