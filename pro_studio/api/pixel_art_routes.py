"""Isolated FastAPI router for the 2D Pixel Art module: /api/pro/pixel-art/*."""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image

from pro_studio.api.pixel_art_schemas import (
    PixelArtResponse,
    RecolorPixelArtRequest,
    RecolorPixelArtResponse,
)
from pro_studio.application.pixel_art_dtos import (
    ProcessPixelArtCommand,
    RecolorPixelArtCommand,
)
from pro_studio.application.use_cases.process_pixel_art import ProcessPixelArtUseCase
from pro_studio.application.use_cases.recolor_pixel_art import RecolorPixelArtUseCase
from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.pixel_art import (
    ALLOWED_PALETTE_COLORS,
    AnimationName,
    AssetCategory,
    DitheringMode,
    PalettePreset,
    PixelArtConfig,
    SpriteResolution,
)
from pro_studio.domain.pixel_art_fx import (
    DEFAULT_NORMAL_STRENGTH,
    MAX_NORMAL_STRENGTH,
    MIN_NORMAL_STRENGTH,
    NormalMapConfig,
    PaletteRecolorSpec,
    skin_preset_catalog,
)
from pro_studio.domain.pixel_art_palettes import PALETTES


def _decode_upload_image(raw: bytes) -> Image.Image:
    if not raw:
        raise ProValidationError("Uploaded image file is empty.")
    try:
        with Image.open(io.BytesIO(raw)) as candidate:
            candidate.load()
            return candidate.convert("RGBA")
    except Exception as exc:
        raise ProValidationError("Uploaded file is not a valid image.") from exc


def create_pixel_art_router(
    *,
    pixel_art_uc: ProcessPixelArtUseCase,
    recolor_uc: Optional[RecolorPixelArtUseCase] = None,
    logger: Optional[logging.Logger] = None,
) -> APIRouter:
    """Build the isolated `/api/pro/pixel-art` router (2D-only, no 3D routes)."""
    router = APIRouter(prefix="/api/pro/pixel-art", tags=["pro-pixel-art"])
    log = logger or logging.getLogger("pro_studio.pixel_art.api")

    @router.get("/options")
    def pixel_art_options():
        return {
            "resolutions": [int(item.value) for item in SpriteResolution],
            "categories": [item.value for item in AssetCategory],
            "palettes": ["adaptive", *PALETTES.keys()],
            "palette_colors": list(ALLOWED_PALETTE_COLORS),
            "dithering_modes": [item.value for item in DitheringMode],
            "animations": [item.value for item in AnimationName],
            "default_resolution": 64,
            "default_palette_colors": 32,
            "default_alpha_threshold": 128,
            "default_animations": [item.value for item in AnimationName],
            "normal_map_defaults": {
                "enabled": False,
                "strength": DEFAULT_NORMAL_STRENGTH,
                "min_strength": MIN_NORMAL_STRENGTH,
                "max_strength": MAX_NORMAL_STRENGTH,
                "invert_y": False,
            },
            "skin_presets": skin_preset_catalog(),
        }

    @router.post("/process", response_model=PixelArtResponse)
    async def process_pixel_art(
        file: UploadFile = File(...),
        resolution: int = Form(64),
        category: str = Form("character_side"),
        palette: str = Form("adaptive"),
        colors: int = Form(32),
        dithering: str = Form("none"),
        outline: bool = Form(False),
        outline_darkest: bool = Form(False),
        alpha_threshold: int = Form(128),
        animations: str = Form("idle,walk,run"),
        static_only: bool = Form(False),
        remove_bg: bool = Form(True),
        generate_normal_map: bool = Form(False),
        normal_strength: float = Form(DEFAULT_NORMAL_STRENGTH),
        normal_invert_y: bool = Form(False),
    ):
        try:
            normal_cfg = NormalMapConfig(
                enabled=bool(generate_normal_map),
                strength=float(normal_strength),
                invert_y=bool(normal_invert_y),
            )
            config = PixelArtConfig(
                resolution=SpriteResolution.parse(resolution),
                category=AssetCategory.parse(category),
                palette=PalettePreset.parse(palette),
                colors=int(colors),
                dithering=DitheringMode.parse(dithering),
                outline_enabled=bool(outline),
                outline_darkest=bool(outline_darkest),
                alpha_threshold=int(alpha_threshold),
                generate_animations=animations,
                static_only=bool(static_only),
                normal_map=normal_cfg,
            )
            raw = await file.read()
            image = _decode_upload_image(raw)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cmd = ProcessPixelArtCommand(
            image=image,
            config=config,
            remove_bg=bool(remove_bg),
            source_filename=file.filename or "upload",
        )
        log.info(
            "pixel_art request source=%s resolution=%s category=%s palette=%s colors=%s dither=%s outline=%s normal=%s",
            cmd.source_filename,
            config.size,
            config.category.value,
            config.palette.value,
            config.palette_colors,
            config.dithering.value,
            config.outline_enabled,
            config.normal_map.enabled,
        )
        try:
            dto = await asyncio.to_thread(pixel_art_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            log.exception("pixel_art processing failed for %s", cmd.source_filename)
            raise HTTPException(
                status_code=500,
                detail="Pixel Art processing failed. Check the Pro log for details.",
            )
        log.info(
            "pixel_art completed %s (%sx%s, %s animations, normal=%s, %ss)",
            dto.id,
            dto.resolution,
            dto.resolution,
            len(dto.animations),
            dto.normal_map_enabled,
            dto.seconds,
        )
        return dto.to_dict()

    @router.post("/recolor", response_model=RecolorPixelArtResponse)
    async def recolor_pixel_art(payload: RecolorPixelArtRequest):
        if recolor_uc is None:
            raise HTTPException(
                status_code=501,
                detail="Pixel Art palette recoloring is not configured.",
            )
        try:
            spec = PaletteRecolorSpec(
                preset=payload.preset,
                color_map=payload.color_map,
                preserve_outline=bool(payload.preserve_outline),
                skin_name=payload.skin_name,
            )
            cmd = RecolorPixelArtCommand(asset_id=payload.asset_id, spec=spec)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        log.info(
            "pixel_art recolor request asset_id=%s preset=%s overrides=%s",
            cmd.asset_id,
            spec.preset,
            len(spec.color_map),
        )
        try:
            dto = await asyncio.to_thread(recolor_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            log.exception("pixel_art recolor failed for %s", cmd.asset_id)
            raise HTTPException(
                status_code=500,
                detail="Pixel Art recolor failed. Check the Pro log for details.",
            )
        log.info(
            "pixel_art recolor completed asset_id=%s skin=%s (%ss)",
            dto.asset_id,
            dto.skin_id,
            dto.seconds,
        )
        return dto.to_dict()

    return router


__all__ = ["create_pixel_art_router"]
