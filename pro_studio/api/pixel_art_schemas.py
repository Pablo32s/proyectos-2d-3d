"""Typed Pydantic contracts for the isolated Pixel Art HTTP boundary."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class PixelArtResponse(BaseModel):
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
    extracted_palette: list[str] = Field(default_factory=list)


class RecolorPixelArtRequest(BaseModel):
    asset_id: str
    preset: Optional[str] = None
    color_map: dict[str, str] = Field(default_factory=dict)
    preserve_outline: bool = True
    skin_name: Optional[str] = None


class RecolorPixelArtResponse(BaseModel):
    asset_id: str
    skin_id: str
    preset: Optional[str] = None
    preserve_outline: bool
    sprite_base_url: str
    spritesheet_url: str
    manifest_url: str
    source_palette: list[str]
    target_palette: list[str]
    applied_map: dict[str, str]
    width: int
    height: int
    spritesheet_width: int
    spritesheet_height: int
    seconds: float


__all__ = [
    "PixelArtResponse",
    "RecolorPixelArtRequest",
    "RecolorPixelArtResponse",
]
