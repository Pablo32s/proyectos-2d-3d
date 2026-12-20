"""Application DTOs for the isolated 2D Pixel Art pipeline (Fase 1: Bloques A + C)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pro_studio.domain.pixel_art import PixelArtConfig


@dataclass(frozen=True)
class ProcessPixelArtCommand:
    """Validated input for one Pixel Art processing job."""

    image: Any
    config: PixelArtConfig
    remove_bg: bool = True
    source_filename: str = "upload"


@dataclass(frozen=True)
class PixelArtResponseDTO:
    """Serialized response contract returned by POST /api/pro/pixel-art/process."""

    id: str
    resolution: int
    category: str
    palette: str
    palette_colors: int
    dithering: str
    outline_enabled: bool
    alpha_threshold: int
    sprite_base_url: str
    spritesheet_url: str
    manifest_url: str
    manifest: dict[str, Any]
    animations: dict[str, Any]
    pivot: dict[str, float]
    seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "resolution": self.resolution,
            "category": self.category,
            "palette": self.palette,
            "palette_colors": self.palette_colors,
            "dithering": self.dithering,
            "outline_enabled": self.outline_enabled,
            "alpha_threshold": self.alpha_threshold,
            "sprite_base_url": self.sprite_base_url,
            "spritesheet_url": self.spritesheet_url,
            "manifest_url": self.manifest_url,
            "manifest": dict(self.manifest),
            "animations": dict(self.animations),
            "pivot": dict(self.pivot),
            "seconds": self.seconds,
        }


__all__ = ["PixelArtResponseDTO", "ProcessPixelArtCommand"]
