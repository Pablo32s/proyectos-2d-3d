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
from pro_studio.domain.errors import ProValidationError
from pro_studio.domain.pixel_art import PixelArtConfig
from pro_studio.domain.pixel_art_ports import (
    BackgroundRemovalPort,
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
        progress: Optional[Any] = None,
    ) -> None:
        self._background_remover = background_remover
        self._cleaner = cleaner
        self._animator = animator
        self._packer = packer
        self._repository = repository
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

            asset_id = self._repository.allocate_asset_id()
            paths = self._repository.save_artifacts(
                asset_id,
                base_image=packed.base_image,
                spritesheet_image=packed.spritesheet_image,
                manifest=packed.manifest,
            )
            base_path = Path(paths["base"])
            sheet_path = Path(paths["spritesheet"])
            manifest_path = Path(paths["manifest"])
            for label, path in (("sprite_base.png", base_path), ("spritesheet.png", sheet_path), ("spritesheet.json", manifest_path)):
                if not path.is_file():
                    raise ProValidationError(f"Pixel Art repository did not persist {label}.")
        except Exception:
            self._finish("Failed", "")
            raise

        elapsed = round(time.perf_counter() - started, 2)
        self._finish("Completed", f"{asset_id}: {cfg.size}x{cfg.size} {cfg.category.value}")
        manifest = packed.manifest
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
        )


__all__ = ["ProcessPixelArtUseCase"]
