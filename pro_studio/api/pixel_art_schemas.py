"""Typed Pydantic contracts for the isolated Pixel Art HTTP boundary."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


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


__all__ = ["PixelArtResponse"]
