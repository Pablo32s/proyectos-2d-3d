"""ProcessPixelArtUseCase: background removal -> cleaner -> animator -> packer -> repository.

Strictly 2D CPU-only orchestration through domain ports; never touches 3D pipelines,
Hunyuan3D, Blender, trimesh or VRAM.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Optional

from pro_studio.application.pixel_art_dtos import (
    PixelArtResponseDTO,
    ProcessPixelArtCommand,
)
from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.pixel_art import PixelArtConfig
from pro_studio.domain.pixel_art_fx import rgb_to_hex
from pro_studio.domain.pixel_art_ports import (
    BackgroundRemovalPort,
    NormalMapGeneratorPort,
    PaletteRecolorerPort,
    PixelArtCleanerPort,
    PixelArtRepositoryPort,
    ProceduralAnimatorPort,
    SpriteSheetPackerPort,
)


class ProcessPixelArtUseCase:
    """Orchestrates the Fase 1 Pixel Art pipeline strictly through Pro domain ports."""

    def __init__(
        self,
        *,
        background_remover: BackgroundRemovalPort,
        cleaner: PixelArtCleanerPort,
        animator: ProceduralAnimatorPort,
        packer: SpriteSheetPackerPort,
        repository: PixelArtRepositoryPort,
        normal_map_generator: Optional[NormalMapGeneratorPort] = None,
        recolorer: Optional[PaletteRecolorerPort] = None,
        progress: Optional[Any] = None,
    ) -> None:
        self._background_remover = background_remover
        self._cleaner = cleaner
        self._animator = animator
        self._packer = packer
        self._repository = repository
        self._normal_map_generator = normal_map_generator
        self._recolorer = recolorer
        self._progress = progress

    def _start(self, stage: str, detail: str) -> None:
        if self._progress is not None:
            self._progress.start(stage=stage, detail=detail)

    def _update(self, stage: str, *, percent: float, detail: str) -> None:
        if self._progress is not None:
            self._progress.update(
                stage=stage,
                percent=percent,
                stage_percent=0.0,
                detail=detail,
            )

    def _finish(self, stage: str, detail: str) -> None:
        if self._progress is not None:
            self._progress.finish(stage=stage, detail=detail)

    def execute(self, cmd: ProcessPixelArtCommand) -> PixelArtResponseDTO:
        if not isinstance(cmd, ProcessPixelArtCommand):
            raise ProValidationError("ProcessPixelArtUseCase expects a ProcessPixelArtCommand.")
        cfg = cmd.config
        if not isinstance(cfg, PixelArtConfig):
            raise ProValidationError("PixelArtCommand.config must be a PixelArtConfig.")
        if cmd.image is None:
            raise ProValidationError("PixelArtCommand.image is required.")
        if not isinstance(cmd.remove_bg, bool):
            raise ProValidationError("PixelArtCommand.remove_bg must be a boolean.")

        started = time.perf_counter()
        self._start("Cleaning Pixel Art", "binary alpha, crop, pixel snapping & palette")
        try:
            image = cmd.image
            if cmd.remove_bg:
                self._update(
                    "Removing background",
                    percent=10.0,
                    detail="2D foreground segmentation (CPU)",
                )
                image = self._background_remover.remove_background(image)

            self._update(
                "Pixel snapping & palette",
                percent=35.0,
                detail=(
                    f"{cfg.size}x{cfg.size}, palette={cfg.palette.value}, "
                    f"colors={cfg.palette_colors}, dither={cfg.dithering.value}"
                ),
            )
            base_sprite = self._cleaner.clean(image, cfg)

            if cfg.static_only or not cfg.generate_animations:
                self._update(
                    "Static sprite mode",
                    percent=65.0,
                    detail="skipping procedural animations",
                )
                frames: dict[str, list[Any]] = {}
            else:
                self._update(
                    "Generating procedural animations",
                    percent=65.0,
                    detail=", ".join(name.value for name in cfg.generate_animations),
                )
                frames = self._animator.generate(base_sprite, cfg)

            self._update(
                "Packing spritesheet",
                percent=85.0,
                detail="spritesheet.png + spritesheet.json",
            )
            packed = self._packer.pack(base_sprite=base_sprite, frames=frames, config=cfg)
            if not isinstance(packed.manifest, dict):
                raise ProValidationError("SpriteSheet packer returned an invalid manifest.")

            manifest: dict[str, Any] = packed.manifest
            base_normal_image = None
            spritesheet_normal_image = None
            if cfg.normal_map.enabled:
                if self._normal_map_generator is None:
                    raise ProDomainError("Normal map generator is not configured.")
                self._update(
                    "Generating 2D normal maps",
                    percent=92.0,
                    detail=f"strength={cfg.normal_map.strength}, invert_y={cfg.normal_map.invert_y}",
                )
                base_normal_image = self._normal_map_generator.generate(
                    packed.base_image,
                    cfg.normal_map,
                )
                spritesheet_normal_image = self._normal_map_generator.generate(
                    packed.spritesheet_image,
                    cfg.normal_map,
                    frame_width=cfg.size,
                    frame_height=cfg.size,
                )
                manifest = {
                    **packed.manifest,
                    "meta": {
                        **dict(packed.manifest.get("meta", {})),
                        "normal_map": "spritesheet_normal.png",
                    },
                }

            extracted_palette: tuple[str, ...] = ()
            if self._recolorer is not None:
                extracted_palette = tuple(
                    rgb_to_hex(color)
                    for color in self._recolorer.extract_palette(packed.base_image)
                )

            asset_id = self._repository.allocate_asset_id()
            if cfg.normal_map.enabled:
                paths = self._repository.save_artifacts(
                    asset_id,
                    base_image=packed.base_image,
                    spritesheet_image=packed.spritesheet_image,
                    manifest=manifest,
                    base_normal_image=base_normal_image,
                    spritesheet_normal_image=spritesheet_normal_image,
                )
            else:
                paths = self._repository.save_artifacts(
                    asset_id,
                    base_image=packed.base_image,
                    spritesheet_image=packed.spritesheet_image,
                    manifest=manifest,
                )
            base_path = Path(paths["base"])
            sheet_path = Path(paths["spritesheet"])
            manifest_path = Path(paths["manifest"])
            expected_files = [
                ("sprite_base.png", base_path),
                ("spritesheet.png", sheet_path),
                ("spritesheet.json", manifest_path),
            ]
            base_normal_url: Optional[str] = None
            sheet_normal_url: Optional[str] = None
            if cfg.normal_map.enabled:
                base_normal_path = Path(paths["base_normal"])
                sheet_normal_path = Path(paths["spritesheet_normal"])
                expected_files.extend(
                    [
                        ("sprite_base_normal.png", base_normal_path),
                        ("spritesheet_normal.png", sheet_normal_path),
                    ]
                )
                base_normal_url = self._repository.public_url(asset_id, base_normal_path.name)
                sheet_normal_url = self._repository.public_url(asset_id, sheet_normal_path.name)
            for label, path in expected_files:
                if not path.is_file():
                    raise ProValidationError(f"Pixel Art repository did not persist {label}.")
        except Exception:
            self._finish("Failed", "")
            raise

        elapsed = round(time.perf_counter() - started, 2)
        self._finish("Completed", f"{asset_id}: {cfg.size}x{cfg.size} {cfg.category.value}")
        meta = manifest.get("meta", {})
        return PixelArtResponseDTO(
            id=asset_id,
            resolution=int(cfg.size),
            category=cfg.category.value,
            palette=cfg.palette.value,
            palette_colors=int(meta.get("palette_colors", cfg.palette_colors)),
            dithering=cfg.dithering.value,
            outline_enabled=bool(cfg.outline_enabled),
            alpha_threshold=int(cfg.alpha_threshold),
            sprite_base_url=self._repository.public_url(asset_id, base_path.name),
            spritesheet_url=self._repository.public_url(asset_id, sheet_path.name),
            manifest_url=self._repository.public_url(asset_id, manifest_path.name),
            manifest=manifest,
            animations=dict(manifest.get("animations", {})),
            pivot=dict(meta.get("pivot", cfg.pivot)),
            seconds=elapsed,
            normal_map_enabled=bool(cfg.normal_map.enabled),
            sprite_base_normal_url=base_normal_url,
            spritesheet_normal_url=sheet_normal_url,
            extracted_palette=extracted_palette,
        )


__all__ = ["ProcessPixelArtUseCase"]
