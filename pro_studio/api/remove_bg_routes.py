"""Isolated FastAPI router for standalone full-resolution background removal."""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image
from pydantic import BaseModel

from pro_studio.application.use_cases.remove_background import (
    RemoveBackgroundCommand,
    RemoveBackgroundUseCase,
)
from pro_studio.domain.errors import ProDomainError, ProValidationError
from pro_studio.domain.pixel_art_ports import (
    DEFAULT_REMBG_MODEL,
    REMBG_MODEL_PROFILES,
)


class RemoveBgResponse(BaseModel):
    asset_id: str
    filename: str
    png_url: str
    width: int
    height: int
    autocropped: bool
    backend_used: str
    model: str
    alpha_matting: bool
    warning: Optional[str] = None


def _decode_upload_image(raw: bytes) -> Image.Image:
    if not raw:
        raise ProValidationError("Uploaded image file is empty.")
    try:
        with Image.open(io.BytesIO(raw)) as candidate:
            candidate.load()
            return candidate.convert("RGBA")
    except Exception as exc:
        raise ProValidationError("Uploaded file is not a valid image.") from exc


def create_remove_bg_router(
    *,
    remove_bg_uc: RemoveBackgroundUseCase,
    logger: Optional[logging.Logger] = None,
) -> APIRouter:
    """Build the isolated ``/api/pro/remove-bg`` router (2D CPU-only)."""
    router = APIRouter(prefix="/api/pro", tags=["pro-remove-bg"])
    log = logger or logging.getLogger("pro_studio.remove_bg.api")

    @router.get("/remove-bg/options")
    def remove_bg_options():
        return {
            "default_model": DEFAULT_REMBG_MODEL,
            "models": list(REMBG_MODEL_PROFILES),
            "preview_backgrounds": ["checker", "black", "white", "green"],
        }

    @router.post("/remove-bg", response_model=RemoveBgResponse)
    async def remove_background(
        image: UploadFile = File(...),
        autocrop: bool = Form(False),
        model: str = Form(DEFAULT_REMBG_MODEL),
        alpha_matting: bool = Form(False),
    ):
        try:
            raw = await image.read()
            pil_image = _decode_upload_image(raw)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cmd = RemoveBackgroundCommand(
            image=pil_image,
            autocrop=bool(autocrop),
            source_filename=image.filename or "upload",
            model=model,
            alpha_matting=bool(alpha_matting),
        )
        log.info(
            "remove_bg request source=%s size=%sx%s model=%s alpha_matting=%s autocrop=%s",
            cmd.source_filename,
            pil_image.width,
            pil_image.height,
            cmd.model,
            cmd.alpha_matting,
            cmd.autocrop,
        )
        try:
            result = await asyncio.to_thread(remove_bg_uc.execute, cmd)
        except ProValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ProDomainError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception:
            log.exception("remove_bg processing failed for %s", cmd.source_filename)
            raise HTTPException(
                status_code=500,
                detail="Background removal failed. Check the Pro log for details.",
            )

        log.info(
            "remove_bg completed %s (%sx%s, autocropped=%s, backend=%s, alpha_matting=%s, warning=%s)",
            result.asset_id,
            result.width,
            result.height,
            result.autocropped,
            result.backend_used,
            result.alpha_matting,
            bool(result.warning),
        )
        return result.to_dict()

    return router


__all__ = ["RemoveBgResponse", "create_remove_bg_router"]
