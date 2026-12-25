"""Application DTOs for the isolated 2D Pixel Art pipeline (Fase 1 + Fase 2 2D FX)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from pro_studio.domain.pixel_art import PixelArtConfig
from pro_studio.domain.pixel_art_fx import PaletteRecolorSpec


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
    normal_map_enabled: bool = False
    sprite_base_normal_url: Optional[str] = None
    spritesheet_normal_url: Optional[str] = None
    extracted_palette: tuple[str, ...] = ()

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
            "normal_map_enabled": self.normal_map_enabled,
            "sprite_base_normal_url": self.sprite_base_normal_url,
            "spritesheet_normal_url": self.spritesheet_normal_url,
            "extracted_palette": list(self.extracted_palette),
        }


@dataclass(frozen=True)
class RecolorPixelArtCommand:
    """Validated input for generating a 2D indexed-palette skin variant."""

    asset_id: str
    spec: PaletteRecolorSpec


@dataclass(frozen=True)
class RecolorPixelArtResponseDTO:
    """Serialized response contract returned by POST /api/pro/pixel-art/recolor."""

    asset_id: str
    skin_id: str
    preset: Optional[str]
    preserve_outline: bool
    sprite_base_url: str
    spritesheet_url: str
    manifest_url: str
    source_palette: tuple[str, ...]
    target_palette: tuple[str, ...]
    applied_map: dict[str, str]
    width: int
    height: int
    spritesheet_width: int
    spritesheet_height: int
    seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "skin_id": self.skin_id,
            "preset": self.preset,
            "preserve_outline": self.preserve_outline,
            "sprite_base_url": self.sprite_base_url,
            "spritesheet_url": self.spritesheet_url,
            "manifest_url": self.manifest_url,
            "source_palette": list(self.source_palette),
            "target_palette": list(self.target_palette),
            "applied_map": dict(self.applied_map),
            "width": self.width,
            "height": self.height,
            "spritesheet_width": self.spritesheet_width,
            "spritesheet_height": self.spritesheet_height,
            "seconds": self.seconds,
        }


__all__ = [
    "PixelArtResponseDTO",
    "ProcessPixelArtCommand",
    "RecolorPixelArtCommand",
    "RecolorPixelArtResponseDTO",
]
