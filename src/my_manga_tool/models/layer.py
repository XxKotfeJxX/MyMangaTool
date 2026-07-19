from __future__ import annotations

from dataclasses import dataclass, field
from math import cos, radians, sin
from uuid import uuid4

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainterPath

from .layer_style import LayerStyleCollection
from .psd import PsdGroup, PsdLayerMask, PsdLayerMetadata
from .text import TextLayerData


@dataclass
class LayerTransform:
    center_x: float
    center_y: float
    width: float
    height: float
    rotation_degrees: float = 0.0

    def copy(self) -> "LayerTransform":
        return LayerTransform(
            center_x=self.center_x,
            center_y=self.center_y,
            width=self.width,
            height=self.height,
            rotation_degrees=self.rotation_degrees,
        )

    def moved(self, dx: float, dy: float) -> "LayerTransform":
        transform = self.copy()
        transform.center_x += dx
        transform.center_y += dy
        return transform


@dataclass
class LayerModel:
    name: str
    image: QImage
    transform: LayerTransform
    visible: bool = True
    opacity: float = 1.0
    kind: str = "pixel"
    depth: int = 0
    text: TextLayerData | None = None
    styles: LayerStyleCollection = field(default_factory=LayerStyleCollection)
    clip_path: QPainterPath | None = None
    blend_mode: str = "normal"
    fill_opacity: float = 1.0
    clipping: bool = False
    mask: PsdLayerMask | None = None
    group_path: tuple[PsdGroup, ...] = field(default_factory=tuple)
    psd: PsdLayerMetadata = field(default_factory=PsdLayerMetadata)
    id: str = field(default_factory=lambda: uuid4().hex)

    @classmethod
    def from_image(
        cls,
        name: str,
        image: QImage,
        left: float = 0.0,
        top: float = 0.0,
        visible: bool = True,
        opacity: float = 1.0,
        kind: str = "pixel",
        depth: int = 0,
        clip_path: QPainterPath | None = None,
        blend_mode: str = "normal",
        fill_opacity: float = 1.0,
        clipping: bool = False,
        mask: PsdLayerMask | None = None,
        group_path: tuple[PsdGroup, ...] = (),
        psd: PsdLayerMetadata | None = None,
    ) -> "LayerModel":
        return cls(
            name=name,
            image=image,
            transform=LayerTransform(
                center_x=left + image.width() / 2,
                center_y=top + image.height() / 2,
                width=float(image.width()),
                height=float(image.height()),
            ),
            visible=visible,
            opacity=opacity,
            kind=kind,
            depth=depth,
            clip_path=QPainterPath(clip_path) if clip_path is not None else None,
            blend_mode=blend_mode,
            fill_opacity=fill_opacity,
            clipping=clipping,
            mask=mask,
            group_path=tuple(group_path),
            psd=psd or PsdLayerMetadata(),
        )

    @property
    def bounds(self) -> QRectF:
        corners = self.transformed_corners()
        min_x = min(point.x() for point in corners)
        max_x = max(point.x() for point in corners)
        min_y = min(point.y() for point in corners)
        max_y = max(point.y() for point in corners)
        return QRectF(QPointF(min_x, min_y), QPointF(max_x, max_y)).normalized()

    @property
    def effective_visible(self) -> bool:
        return self.visible and all(group.visible for group in self.group_path)

    @property
    def ancestor_opacity(self) -> float:
        opacity = 1.0
        for group in self.group_path:
            opacity *= max(0.0, min(1.0, float(group.opacity)))
        return opacity

    def transformed_corners(self) -> tuple[QPointF, QPointF, QPointF, QPointF]:
        half_width = self.transform.width / 2
        half_height = self.transform.height / 2
        local_corners = (
            QPointF(-half_width, -half_height),
            QPointF(half_width, -half_height),
            QPointF(half_width, half_height),
            QPointF(-half_width, half_height),
        )
        angle = radians(self.transform.rotation_degrees)
        angle_cos = cos(angle)
        angle_sin = sin(angle)
        center_x = self.transform.center_x
        center_y = self.transform.center_y

        return tuple(
            QPointF(
                center_x + point.x() * angle_cos - point.y() * angle_sin,
                center_y + point.x() * angle_sin + point.y() * angle_cos,
            )
            for point in local_corners
        )
