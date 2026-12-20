"""Ports (Protocol contracts) for the isolated 2D Pixel Art pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from pro_studio.domain.pixel_art import PixelArtConfig


@runtime_checkable
class BackgroundRemovalPort(Protocol):
    """Removes the image background and returns an RGBA cutout."""

    def remove_background(self, image: Any) -> Any:
        ...


@runtime_checkable
class PixelArtCleanerPort(Protocol):
    """Binary alpha, crop, exact grid snapping, palette quantization and outline."""

    def clean(self, image: Any, config: PixelArtConfig) -> Any:
        ...


@runtime_checkable
class ProceduralAnimatorPort(Protocol):
    """Builds procedural `idle`/`walk`/`run` frame lists from the clean base sprite."""

    def generate(self, base_sprite: Any, config: PixelArtConfig) -> dict[str, list[Any]]:
        ...


@runtime_checkable
class SpriteSheetPackerPort(Protocol):
    """Packs `spritesheet.png` + `spritesheet.json` artifacts from base + frames."""

    def pack(
        self,
        *,
        base_sprite: Any,
        frames: dict[str, list[Any]],
        config: PixelArtConfig,
    ) -> Any:
        ...


@runtime_checkable
class PixelArtRepositoryPort(Protocol):
    """UUID-safe persistence of pixel-art PNG/JSON artifacts."""

    def allocate_asset_id(self) -> str:
        ...

    def save_artifacts(
        self,
        asset_id: str,
        *,
        base_image: Any,
        spritesheet_image: Any,
        manifest: dict[str, Any],
    ) -> dict[str, Path]:
        ...

    def public_url(self, asset_id: str, filename: str) -> str:
        ...
