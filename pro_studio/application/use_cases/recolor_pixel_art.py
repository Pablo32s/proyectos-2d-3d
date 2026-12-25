"""RecolorPixelArtUseCase: indexed-palette skin variant generation (Skins 2D).

Strictly 2D CPU-only orchestration through domain ports; never touches 3D pipelines,
Hunyuan3D, Blender, trimesh or VRAM.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from pro_studio.application.pixel_art_dtos import (
    RecolorPixelArtCommand,
    RecolorPixelArtResponseDTO,
)
from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art_fx import PaletteRecolorSpec, validate_skin_slug
from pro_studio.domain.pixel_art_ports import (
    PaletteRecolorerPort,
    PixelArtSkinRepositoryPort,
)


def _derive_skin_slug(spec: PaletteRecolorSpec, applied_map: dict[str, str]) -> str:
    """Derive a deterministic, filesystem-safe slug <= 32 chars for a skin variant."""
    if spec.skin_name:
        return validate_skin_slug(spec.skin_name)
    if spec.preset and not spec.color_map:
        suffix = "" if spec.preserve_outline else "_full"
        return validate_skin_slug(f"{spec.preset}{suffix}")
    payload = json.dumps(sorted(applied_map.items()), separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:8]
    prefix = spec.preset if spec.preset else "custom"
    return validate_skin_slug(f"{prefix[:20]}_{digest}")


class RecolorPixelArtUseCase:
    """Generates and persists 2D indexed-palette skins for an existing Pixel Art asset."""

    def __init__(
        self,
        *,
        recolorer: PaletteRecolorerPort,
        repository: PixelArtSkinRepositoryPort,
    ) -> None:
        self._recolorer = recolorer
        self._repository = repository

    def execute(self, cmd: RecolorPixelArtCommand) -> RecolorPixelArtResponseDTO:
        if not isinstance(cmd, RecolorPixelArtCommand):
            raise ProValidationError("RecolorPixelArtUseCase expects a RecolorPixelArtCommand.")
        if not isinstance(cmd.asset_id, str) or not cmd.asset_id.strip():
            raise ProValidationError("asset_id is required.")
        if not isinstance(cmd.spec, PaletteRecolorSpec):
            raise ProValidationError("RecolorPixelArtCommand.spec must be a PaletteRecolorSpec.")

        started = time.perf_counter()
        artifacts = self._repository.load_artifacts(cmd.asset_id)
        base_image = artifacts["base_image"]
        spritesheet_image = artifacts["spritesheet_image"]
        base_manifest = artifacts["manifest"]

        recolored = self._recolorer.recolor(
            base_image=base_image,
            spritesheet_image=spritesheet_image,
            spec=cmd.spec,
        )
        skin_slug = _derive_skin_slug(cmd.spec, recolored.applied_map)

        skin_manifest = {
            "meta": {
                **dict(base_manifest.get("meta", {})),
                "image": f"spritesheet_skin_{skin_slug}.png",
                "palette_colors": len(recolored.target_palette),
            },
            "animations": dict(base_manifest.get("animations", {})),
        }

        paths = self._repository.save_skin_artifacts(
            cmd.asset_id,
            skin_slug,
            base_image=recolored.base_image,
            spritesheet_image=recolored.spritesheet_image,
            manifest=skin_manifest,
        )
        base_path = Path(paths["base"])
        sheet_path = Path(paths["spritesheet"])
        manifest_path = Path(paths["manifest"])
        for label, path in (
            (base_path.name, base_path),
            (sheet_path.name, sheet_path),
            (manifest_path.name, manifest_path),
        ):
            if not path.is_file():
                raise ProValidationError(f"Pixel Art repository did not persist skin artifact {label}.")

        elapsed = round(time.perf_counter() - started, 3)
        base_w, base_h = recolored.base_image.size
        sheet_w, sheet_h = recolored.spritesheet_image.size
        return RecolorPixelArtResponseDTO(
            asset_id=cmd.asset_id,
            skin_id=skin_slug,
            preset=cmd.spec.preset,
            preserve_outline=bool(cmd.spec.preserve_outline),
            sprite_base_url=self._repository.public_url(cmd.asset_id, base_path.name),
            spritesheet_url=self._repository.public_url(cmd.asset_id, sheet_path.name),
            manifest_url=self._repository.public_url(cmd.asset_id, manifest_path.name),
            source_palette=recolored.source_palette,
            target_palette=recolored.target_palette,
            applied_map=dict(recolored.applied_map),
            width=int(base_w),
            height=int(base_h),
            spritesheet_width=int(sheet_w),
            spritesheet_height=int(sheet_h),
            seconds=elapsed,
        )


__all__ = ["RecolorPixelArtUseCase"]
