"""Ports (Protocol contracts) for the isolated 2D Pixel Art pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional, Protocol, runtime_checkable

from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art import PixelArtConfig
from pro_studio.domain.pixel_art_fx import NormalMapConfig, PaletteRecolorSpec

DEFAULT_REMBG_MODEL: str = "birefnet-general"
PIXEL_ART_REMBG_MODEL: str = "isnet-general-use"
SUPPORTED_REMBG_MODELS: tuple[str, ...] = (
    "birefnet-general",
    "isnet-general-use",
    "u2net",
)
REMBG_MODEL_PROFILES: tuple[dict[str, str], ...] = (
    {
        "id": "birefnet-general",
        "label": "BiRefNet General",
        "description": "Photos, hair & low contrast (default)",
    },
    {
        "id": "isnet-general-use",
        "label": "IS-Net General",
        "description": "Illustrations, objects & sprites",
    },
    {
        "id": "u2net",
        "label": "U2Net",
        "description": "Lightweight & fast",
    },
)


def validate_rembg_model(model: Optional[str]) -> str:
    """Normalize and validate a selectable rembg model name."""
    if model is None:
        return DEFAULT_REMBG_MODEL
    if not isinstance(model, str):
        raise ProValidationError("Background removal model must be a string.")
    normalized = model.strip().lower()
    if not normalized:
        return DEFAULT_REMBG_MODEL
    if normalized not in SUPPORTED_REMBG_MODELS:
        allowed = ", ".join(SUPPORTED_REMBG_MODELS)
        raise ProValidationError(
            f"Unsupported background removal model '{model}'. Allowed: {allowed}."
        )
    return normalized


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
class NormalMapGeneratorPort(Protocol):
    """Generates tangent-space 2D normal maps preserving binary alpha and frame boundaries."""

    def generate(
        self,
        image: Any,
        config: NormalMapConfig,
        *,
        frame_width: Optional[int] = None,
        frame_height: Optional[int] = None,
    ) -> Any:
        ...


@runtime_checkable
class PaletteRecolorerPort(Protocol):
    """Extracts indexed palettes and applies exact color swaps (Skins 2D)."""

    def extract_palette(self, image: Any) -> tuple[tuple[int, int, int], ...]:
        ...

    def recolor(
        self,
        *,
        base_image: Any,
        spritesheet_image: Any,
        spec: PaletteRecolorSpec,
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
        base_normal_image: Any = None,
        spritesheet_normal_image: Any = None,
    ) -> dict[str, Path]:
        ...

    def public_url(self, asset_id: str, filename: str) -> str:
        ...


@runtime_checkable
class PixelArtSkinRepositoryPort(Protocol):
    """UUID-safe loading of base artifacts and persistence of recolored 2D skins."""

    def load_artifacts(self, asset_id: str) -> dict[str, Any]:
        ...

    def save_skin_artifacts(
        self,
        asset_id: str,
        skin_slug: str,
        *,
        base_image: Any,
        spritesheet_image: Any,
        manifest: dict[str, Any],
    ) -> dict[str, Path]:
        ...

    def public_url(self, asset_id: str, filename: str) -> str:
        ...
