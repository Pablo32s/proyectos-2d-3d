"""UUID-safe filesystem persistence for Pixel Art Fase 1 artifacts under outputs/pro/pixel-art/."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from pro_studio.domain.errors import ProDomainError, ProValidationError

PIXEL_ART_FILENAMES: tuple[str, ...] = (
    "sprite_base.png",
    "spritesheet.png",
    "spritesheet.json",
)


class FilesystemPixelArtRepository:
    """Implements Pro's ``PixelArtRepositoryPort`` with strict UUID and path validation."""

    def __init__(self, output_dir: Path) -> None:
        self._output_dir = Path(output_dir).resolve()
        self._pixel_art_dir = (self._output_dir / "pixel-art").resolve()
        self._pixel_art_dir.mkdir(parents=True, exist_ok=True)

    @property
    def output_dir(self) -> Path:
        return self._pixel_art_dir

    @staticmethod
    def _validate_uuid(asset_id: str) -> str:
        if (
            not isinstance(asset_id, str)
            or not asset_id
            or "/" in asset_id
            or "\\" in asset_id
            or ".." in asset_id
        ):
            raise ProValidationError("Invalid pixel-art asset ID.")
        try:
            parsed = uuid.UUID(asset_id)
        except ValueError as exc:
            raise ProValidationError("Pixel-art asset ID must be a valid UUID.") from exc
        return str(parsed)

    def allocate_asset_id(self) -> str:
        return str(uuid.uuid4())

    def prepare_asset_dir(self, asset_id: str) -> Path:
        uid = self._validate_uuid(asset_id)
        target = (self._pixel_art_dir / uid).resolve()
        if target.parent != self._pixel_art_dir:
            raise ProValidationError("Invalid pixel-art asset directory.")
        target.mkdir(parents=True, exist_ok=True)
        return target

    def save_artifacts(
        self,
        asset_id: str,
        *,
        base_image: Any,
        spritesheet_image: Any,
        manifest: dict[str, Any],
    ) -> dict[str, Path]:
        uid = self._validate_uuid(asset_id)
        if not isinstance(base_image, Image.Image) or not isinstance(spritesheet_image, Image.Image):
            raise ProValidationError("Pixel-art artifacts require PIL Images.")
        if not isinstance(manifest, dict):
            raise ProValidationError("Pixel-art manifest must be a dict.")
        asset_dir = self.prepare_asset_dir(uid)
        paths = {
            "base": asset_dir / "sprite_base.png",
            "spritesheet": asset_dir / "spritesheet.png",
            "manifest": asset_dir / "spritesheet.json",
        }
        try:
            base_image.convert("RGBA").save(paths["base"], format="PNG")
            spritesheet_image.convert("RGBA").save(paths["spritesheet"], format="PNG")
            paths["manifest"].write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            for path in paths.values():
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise ProDomainError(f"Failed to persist pixel-art artifacts: {type(exc).__name__}") from exc
        return paths

    def public_url(self, asset_id: str, filename: str) -> str:
        uid = self._validate_uuid(asset_id)
        if (
            not isinstance(filename, str)
            or filename not in PIXEL_ART_FILENAMES
            or "/" in filename
            or "\\" in filename
            or ".." in filename
        ):
            raise ProValidationError("Invalid pixel-art artifact filename.")
        return f"/pro-outputs/pixel-art/{uid}/{filename}"


__all__ = ["FilesystemPixelArtRepository", "PIXEL_ART_FILENAMES"]
