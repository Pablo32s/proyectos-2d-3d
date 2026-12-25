"""UUID-safe filesystem persistence for Pixel Art Fase 1 artifacts under outputs/pro/pixel-art/."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.pixel_art_fx import validate_skin_slug

PIXEL_ART_FILENAMES: tuple[str, ...] = (
    "sprite_base.png",
    "spritesheet.png",
    "spritesheet.json",
    "sprite_base_normal.png",
    "spritesheet_normal.png",
)
_SKIN_ARTIFACT_RE = re.compile(
    r"^(?:sprite_base_skin_[a-z0-9][a-z0-9_-]{0,31}\.png|"
    r"spritesheet_skin_[a-z0-9][a-z0-9_-]{0,31}\.(?:png|json))$"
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
        base_normal_image: Any = None,
        spritesheet_normal_image: Any = None,
    ) -> dict[str, Path]:
        uid = self._validate_uuid(asset_id)
        if not isinstance(base_image, Image.Image) or not isinstance(spritesheet_image, Image.Image):
            raise ProValidationError("Pixel-art artifacts require PIL Images.")
        if not isinstance(manifest, dict):
            raise ProValidationError("Pixel-art manifest must be a dict.")
        has_base_normal = base_normal_image is not None
        has_sheet_normal = spritesheet_normal_image is not None
        if has_base_normal != has_sheet_normal:
            raise ProValidationError(
                "Both base_normal_image and spritesheet_normal_image must be provided together."
            )
        if has_base_normal and (
            not isinstance(base_normal_image, Image.Image)
            or not isinstance(spritesheet_normal_image, Image.Image)
        ):
            raise ProValidationError("Normal map artifacts require PIL Images.")

        asset_dir = self.prepare_asset_dir(uid)
        paths: dict[str, Path] = {
            "base": asset_dir / "sprite_base.png",
            "spritesheet": asset_dir / "spritesheet.png",
            "manifest": asset_dir / "spritesheet.json",
        }
        if has_base_normal:
            paths["base_normal"] = asset_dir / "sprite_base_normal.png"
            paths["spritesheet_normal"] = asset_dir / "spritesheet_normal.png"
        try:
            base_image.convert("RGBA").save(paths["base"], format="PNG")
            spritesheet_image.convert("RGBA").save(paths["spritesheet"], format="PNG")
            if has_base_normal:
                base_normal_image.convert("RGBA").save(paths["base_normal"], format="PNG")
                spritesheet_normal_image.convert("RGBA").save(
                    paths["spritesheet_normal"], format="PNG"
                )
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

    def load_artifacts(self, asset_id: str) -> dict[str, Any]:
        uid = self._validate_uuid(asset_id)
        asset_dir = (self._pixel_art_dir / uid).resolve()
        if asset_dir.parent != self._pixel_art_dir or not asset_dir.is_dir():
            raise ProValidationError(f"Pixel-art asset '{uid}' not found.")

        base_path = asset_dir / "sprite_base.png"
        sheet_path = asset_dir / "spritesheet.png"
        manifest_path = asset_dir / "spritesheet.json"
        if not (base_path.is_file() and sheet_path.is_file() and manifest_path.is_file()):
            raise ProValidationError(f"Pixel-art asset '{uid}' is missing required artifacts.")

        try:
            with Image.open(base_path) as base_src:
                base_src.load()
                base_image = base_src.convert("RGBA").copy()
            with Image.open(sheet_path) as sheet_src:
                sheet_src.load()
                spritesheet_image = sheet_src.convert("RGBA").copy()
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ProDomainError(f"Failed to load pixel-art artifacts: {type(exc).__name__}") from exc

        if not isinstance(manifest, dict):
            raise ProDomainError("Persisted pixel-art manifest is invalid.")
        return {
            "base_image": base_image,
            "spritesheet_image": spritesheet_image,
            "manifest": manifest,
        }

    def save_skin_artifacts(
        self,
        asset_id: str,
        skin_slug: str,
        *,
        base_image: Any,
        spritesheet_image: Any,
        manifest: dict[str, Any],
    ) -> dict[str, Path]:
        uid = self._validate_uuid(asset_id)
        slug = validate_skin_slug(skin_slug)
        if not isinstance(base_image, Image.Image) or not isinstance(spritesheet_image, Image.Image):
            raise ProValidationError("Skin artifacts require PIL Images.")
        if not isinstance(manifest, dict):
            raise ProValidationError("Skin manifest must be a dict.")

        asset_dir = (self._pixel_art_dir / uid).resolve()
        if asset_dir.parent != self._pixel_art_dir or not asset_dir.is_dir():
            raise ProValidationError(f"Pixel-art asset '{uid}' not found.")

        paths = {
            "base": asset_dir / f"sprite_base_skin_{slug}.png",
            "spritesheet": asset_dir / f"spritesheet_skin_{slug}.png",
            "manifest": asset_dir / f"spritesheet_skin_{slug}.json",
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
            raise ProDomainError(f"Failed to persist skin artifacts: {type(exc).__name__}") from exc
        return paths

    def public_url(self, asset_id: str, filename: str) -> str:
        uid = self._validate_uuid(asset_id)
        is_allowed = isinstance(filename, str) and (
            filename in PIXEL_ART_FILENAMES or bool(_SKIN_ARTIFACT_RE.match(filename))
        )
        if (
            not is_allowed
            or "/" in filename
            or "\\" in filename
            or ".." in filename
        ):
            raise ProValidationError("Invalid pixel-art artifact filename.")
        return f"/pro-outputs/pixel-art/{uid}/{filename}"


__all__ = ["FilesystemPixelArtRepository", "PIXEL_ART_FILENAMES"]
